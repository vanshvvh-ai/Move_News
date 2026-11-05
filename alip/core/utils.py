"""
utils.py
--------
Small shared helpers used across files. Kept separate from models.py
(the data shape) and config.py (settings) since this is genuinely
general-purpose logic, not either of those things.
"""

import re

# Common legal-entity suffixes that cause the same company to look like two
# different ones in dedup checks (e.g. "XYZ Corp" vs "XYZ Corporation").
_COMPANY_SUFFIXES = re.compile(
    r"\b(inc\.?|incorporated|corp\.?|corporation|ltd\.?|limited|llc|plc|pvt\.?|co\.?)\b",
    re.IGNORECASE,
)


def normalize_company(name: str) -> str:
    """
    Normalize a company name for comparison purposes: lowercase, strip
    whitespace, and remove common legal suffixes so "XYZ Corp" and
    "XYZ Corporation" are recognized as the same entity.
    """
    cleaned = _COMPANY_SUFFIXES.sub("", name.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def normalize_name(name: str) -> str:
    """Normalize a person's name for comparison purposes."""
    return re.sub(r"\s+", " ", name.strip().lower())
