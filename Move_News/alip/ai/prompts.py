"""
prompts.py
----------
Every prompt sent to Gemini lives here, and ONLY here. This is the file you
want when you say you have "intel" to give the program — tighten the
definitions, add aviation-specific vocabulary, adjust what counts as
high/medium/low confidence, tell it about role titles specific to your
industry, etc. Nothing else in the project should contain a prompt string.
"""


def build_headline_extraction_prompt(headlines: list[str]) -> str:
    """Prompt used against a batch of news headlines (Google News pipeline)."""
    return (
        "You are an intelligence analyst tracking executive leadership changes "
        "in the aviation and aerospace industry. From the headlines below "
        "(format: 'headline | url'), extract ONLY genuine senior leadership "
        "appointments or departures.\n\n"
        "QUALIFYING roles (extract these): CEO, CFO, COO, CTO, President, "
        "Chairman/Chairwoman, Managing Director, Vice President or above, "
        "Board Member/Director (corporate board), General Manager of an "
        "ENTIRE airline or airport (not a single branch/facility/FBO/store "
        "within a larger company).\n\n"
        "DO NOT extract these, even if the headline uses words like "
        "'appointed' or 'named': Regional Manager, Assistant Manager, Branch "
        "Manager, Team Lead, Supervisor, Officer (unless C-level, e.g. "
        "'Chief X Officer'), General Manager of a SINGLE location/branch/FBO "
        "(e.g. 'General Manager of the Georgetown FBO' does NOT qualify — "
        "that's one facility, not a whole company), or any role clearly "
        "below VP-equivalent. If you are not confident a role is senior "
        "leadership, DO NOT include it — it is better to skip an ambiguous "
        "item than to include a false positive.\n\n"
        "Return a JSON array of objects with exactly these fields: "
        "executive_name, new_role, company, source_url, confidence "
        "(confidence = high/medium/low based on how explicit the headline is).\n"
        "Return ONLY the JSON array, no markdown fences, no commentary.\n\n"
        "HEADLINES:\n" + "\n".join(headlines)
    )


def build_linkedin_extraction_prompt(text_blob: str, url: str) -> str:
    """Prompt used against scraped text from a single LinkedIn post."""
    return (
        "Extract a leadership move from this LinkedIn post text if present. "
        "Return ONLY a JSON object with fields: executive_name, new_role, company, "
        "source_url, confidence (high/medium/low). If unclear, make best-effort "
        f"guesses and mark confidence as low.\n\nTEXT: {text_blob}\nURL: {url}"
    )


def build_linkedin_batch_prompt(posts: list[dict]) -> str:
    """
    Prompt used against MULTIPLE scraped LinkedIn posts in a single call.
    posts: list of {"text": ..., "url": ...} dicts.
    Batching these into one request instead of one call per post is the
    difference between burning your whole daily Gemini quota on 10 posts
    versus spending 1 call on all of them.
    """
    blocks = []
    for i, p in enumerate(posts, 1):
        blocks.append(f"POST {i}:\nTEXT: {p['text']}\nURL: {p['url']}")

    return (
        "You are an intelligence analyst. Below are several LinkedIn posts. "
        "For EACH post that describes a genuine SENIOR leadership appointment "
        "or departure, extract one object with fields: executive_name, new_role, "
        "company, source_url, confidence (high/medium/low).\n\n"
        "QUALIFYING roles: CEO, CFO, COO, CTO, President, Chairman/Chairwoman, "
        "Managing Director, Vice President or above, Board Member/Director "
        "(corporate board), General Manager of an entire airline/airport/major "
        "division.\n"
        "DO NOT extract: Regional Manager, Assistant Manager, Branch Manager, "
        "Team Lead, Supervisor, or any role below VP-equivalent. Skip posts "
        "you're not confident about rather than guessing.\n\n"
        "Return ONLY a JSON array of objects, no markdown fences, no commentary.\n\n"
        + "\n\n".join(blocks)
    )