"""
ai_client.py
------------
Owns the connection to the AI model and turns raw text into structured
AviationLeadershipMove objects. This is the ONLY file that should ever call
client.models.generate_content(...) — if you later swap Gemini for
LangChain or another provider, this is the only file you touch. Nothing in
sources/ or exporters/ needs to change.
"""

import re
import json
import random
import time

from google import genai

from alip import config
from .models import AviationLeadershipMove
from .prompts import (
    build_headline_extraction_prompt,
    build_linkedin_extraction_prompt,
    build_linkedin_batch_prompt,
)


class GeminiExtractionError(Exception):
    """
    Raised when a Gemini call/parse genuinely fails (after retries), as
    opposed to succeeding and correctly finding 0 qualifying moves. This
    distinction matters: main.py should NOT mark headlines as "already
    processed" when this is raised, since they were never actually
    evaluated — marking them anyway would silently and permanently lose
    that content (it happened once already, from an unhandled 503).
    """
    pass


# Passing the key explicitly (rather than relying on the client
# auto-detecting an env var) sidesteps Windows env-var scoping issues.
client = genai.Client(api_key=config.GEMINI_API_KEY)

# How many times to retry a Gemini call if it fails with a TRANSIENT error
# (503 "model overloaded", connection hiccups) — NOT for things like a bad
# API key or a malformed prompt, which will just fail the same way every
# time. Google's own guidance for 503s is "usually temporary" — a short
# wait and retry genuinely resolves most of these.
_MAX_RETRIES = 5
_RETRY_BASE_DELAY_SECONDS = 5
_MAX_RETRY_DELAY_SECONDS = 60


def _is_transient_gemini_error(error: Exception) -> bool:
    """Recognize retryable Gemini HTTP statuses and transport failures."""
    for candidate in (
        getattr(error, "code", None),
        getattr(error, "status_code", None),
        getattr(getattr(error, "response", None), "status_code", None),
    ):
        try:
            status = int(candidate)
        except (TypeError, ValueError):
            continue
        if status == 429 or 500 <= status <= 599:
            return True

    error_name = type(error).__name__.lower()
    if any(token in error_name for token in ("timeout", "connection", "network")):
        return True

    message = str(error).upper()
    return bool(
        re.search(r"\b(?:429|5\d\d)\b", message)
        or any(token in message for token in (
            "RESOURCE_EXHAUSTED", "UNAVAILABLE", "DEADLINE_EXCEEDED",
            "TIMED OUT", "TIMEOUT", "CONNECTION", "NETWORK",
        ))
    )


def _call_gemini_with_retry(prompt: str):
    """
    Retry transient Gemini failures up to five times with capped exponential
    full jitter. Raises the final exception when retries are exhausted.
    """
    last_error = None
    for attempt in range(1, _MAX_RETRIES + 2):
        try:
            return client.models.generate_content(model=config.GEMINI_MODEL, contents=prompt)
        except Exception as e:
            last_error = e
            error_text = str(e)
            if _is_transient_gemini_error(e) and attempt <= _MAX_RETRIES:
                delay_cap = min(
                    _MAX_RETRY_DELAY_SECONDS,
                    _RETRY_BASE_DELAY_SECONDS * (2 ** (attempt - 1)),
                )
                delay = random.uniform(0, delay_cap)
                print(f"    [retry] Gemini call failed (attempt {attempt}/{_MAX_RETRIES}), "
                      f"retrying in {delay:.1f}s: {error_text[:150]}")
                time.sleep(delay)
            else:
                if _is_transient_gemini_error(e):
                    print(
                        f"    [error] Gemini call failed after {_MAX_RETRIES} retries "
                        f"({_MAX_RETRIES + 1} attempts): {error_text[:200]}"
                    )
                raise
    raise last_error


def _clean_json_response(raw_text: str) -> str:
    """Strip markdown code fences Gemini sometimes wraps JSON in."""
    return re.sub(r"^```json|```$", "", raw_text.strip(), flags=re.MULTILINE).strip()


def extract_moves_from_headlines(headlines: list[str]) -> list[AviationLeadershipMove]:
    """Send a batch of news headlines to Gemini, get back structured moves."""
    if not headlines:
        return []

    prompt = build_headline_extraction_prompt(headlines)

    try:
        response = _call_gemini_with_retry(prompt)
        
        data = json.loads(_clean_json_response(response.text))

        moves = []
        skipped = 0
        for item in data:
            executive_name = item.get("executive_name")
            company = item.get("company")
            new_role = item.get("new_role")
            source_url = item.get("source_url")

            # A move without a confidently-extracted name or company isn't
            # useful intel anyway, and worse — saving it as "Unknown"
            # breaks the (executive_name, company) duplicate check for
            # every future article about the SAME event, since "Unknown"
            # never matches anything. Drop these instead of saving them.
            if not (executive_name and company and source_url):
                skipped += 1
                continue

            cleaned = {
                "executive_name": executive_name,
                "new_role": new_role or "Unknown role",
                "company": company,
                "source_url": source_url,
                "confidence": item.get("confidence") or "low",
            }
            try:
                moves.append(AviationLeadershipMove(**cleaned))
            except Exception:
                skipped += 1

        if skipped:
            print(f"    (skipped {skipped} item(s) missing name/company/url from this batch)")
        return moves
    except GeminiExtractionError:
        raise
    except Exception as e:
        print(f"  [warn] Gemini extraction failed: {e}")
        raise GeminiExtractionError(str(e)) from e


def extract_move_from_linkedin_text(text_blob: str, url: str) -> AviationLeadershipMove | None:
    """Send scraped LinkedIn post text to Gemini, get back one structured move.
    Returns None if extraction fails or the name/company can't be confidently
    determined — a placeholder move would break future duplicate detection.
    Kept for single-post use, but prefer extract_moves_from_linkedin_batch()
    when processing multiple posts — it uses 1 API call instead of N."""
    prompt = build_linkedin_extraction_prompt(text_blob, url)
    try:
        response = _call_gemini_with_retry(prompt)
        data = json.loads(_clean_json_response(response.text))
        if not (data.get("executive_name") and data.get("company")):
            return None
        data["source_url"] = url
        return AviationLeadershipMove(**data)
    except Exception:
        return None


def extract_moves_from_linkedin_batch(posts: list[dict]) -> list[AviationLeadershipMove]:
    """
    posts: list of {"text": ..., "url": ...} dicts.
    Processes ALL scraped LinkedIn posts in a single Gemini call instead of
    one call per post — this is what keeps you under the free-tier daily
    request quota when several posts are discovered in one run.
    """
    if not posts:
        return []

    prompt = build_linkedin_batch_prompt(posts)
    try:
        response = _call_gemini_with_retry(prompt)
        data = json.loads(_clean_json_response(response.text))

        moves = []
        skipped = 0
        for item in data:
            executive_name = item.get("executive_name")
            company = item.get("company")
            new_role = item.get("new_role")
            source_url = item.get("source_url")

            if not (executive_name and company and source_url):
                skipped += 1
                continue

            cleaned = {
                "executive_name": executive_name,
                "new_role": new_role or "Unknown role",
                "company": company,
                "source_url": source_url,
                "confidence": item.get("confidence") or "low",
            }
            try:
                moves.append(AviationLeadershipMove(**cleaned))
            except Exception:
                skipped += 1

        if skipped:
            print(f"    (skipped {skipped} item(s) missing name/company/url from LinkedIn batch)")
        return moves
    except GeminiExtractionError:
        raise
    except Exception as e:
        print(f"  [warn] Gemini LinkedIn batch extraction failed: {e}")
        raise GeminiExtractionError(str(e)) from e