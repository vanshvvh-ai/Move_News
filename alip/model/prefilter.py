"""Production inference API for the trained Scikit-learn pre-filter."""

from pathlib import Path
from typing import Any, Optional

import joblib


ARTIFACT_PATH = Path(__file__).resolve().parent / "artifacts" / "prefilter.joblib"
_MODEL: Any = None


def load_model() -> Any:
    """Load and cache the production classifier artifact."""
    global _MODEL
    if _MODEL is None:
        if not ARTIFACT_PATH.is_file():
            raise FileNotFoundError(
                f"Pre-filter artifact not found: {ARTIFACT_PATH}. "
                "Package the trained model before running the pipeline."
            )
        _MODEL = joblib.load(ARTIFACT_PATH)
    return _MODEL


def _combine_text(headline: str, snippet: Optional[str]) -> str:
    headline_text = str(headline or "").strip()
    snippet_text = str(snippet or "").strip()
    if snippet_text:
        return f"{headline_text}. {snippet_text}".strip()
    return headline_text


def classify_headline(
    headline: str,
    snippet: str = "",
    threshold: float = 0.35,
    model: Any = None,
) -> tuple[str, float]:
    """Classify a headline and optional snippet with the cached model."""
    text = _combine_text(headline, snippet)
    classifier = model if model is not None else load_model()
    probability = float(classifier.predict_proba([text])[:, 1][0])
    label = "LEADERSHIP_CHANGE" if probability >= threshold else "GENERAL_NEWS"
    return label, probability


def classify_batch(
    items: list[dict],
    threshold: float = 0.35,
    model: Any = None,
) -> list[dict]:
    """Classify headline dictionaries and include label and probability."""
    if not items:
        return []

    texts = [
        _combine_text(item.get("headline", ""), item.get("snippet", ""))
        for item in items
    ]
    classifier = model if model is not None else load_model()
    probabilities = classifier.predict_proba(texts)[:, 1]
    return [
        {
            **item,
            "classification": (
                "LEADERSHIP_CHANGE" if score >= threshold else "GENERAL_NEWS"
            ),
            "probability": float(score),
        }
        for item, score in zip(items, probabilities)
    ]
