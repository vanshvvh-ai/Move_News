"""
dedupe_keys.py
--------------
Turns names and companies into comparison "keys" so that harmless spelling
differences don't create duplicate database rows.

    "Rahul Sharma"  and "Sharma Rahul"      -> same name_key
    "Air India Ltd" and "AirIndia"          -> same company_key
    "CAA" is treated as the acronym of "Cargo Airline Association"

These keys are ONLY used for matching. The name and company you display are
stored exactly as extracted. No dependencies, so it is safe to import anywhere.
"""

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_PERSON_TITLES = {"mr", "mrs", "ms", "dr", "prof", "sir", "capt", "col"}

# Legal-form words that don't identify a company. "group" and "holdings" are
# deliberately NOT here: "Lufthansa Group" and "Lufthansa" are different
# employers, so we keep them apart rather than risk a wrong merge.
_COMPANY_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "ltd", "limited", "plc",
    "llc", "pvt", "private", "co", "company", "sa", "ag", "gmbh", "the",
}
_ACRONYM_SKIP = {"of", "and", "the", "for", "de", "du"}

# Different names for the same company. Keys are company_key() output.
# Start small and grow it whenever the duplicates report finds a new pair.
COMPANY_ALIASES = {
    "interglobeaviation": "indigo",
    "interglobe": "indigo",
}


def _ascii_lower(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return text.encode("ascii", "ignore").decode().lower()


def name_words(name: str) -> list[str]:
    """Lowercase alphabetic words of a name, without titles like Dr/Mr."""
    return [w for w in re.findall(r"[a-z]+", _ascii_lower(name))
            if w not in _PERSON_TITLES]


def name_key(name: str) -> str:
    """Order-independent key: 'Sharma Rahul' and 'Rahul Sharma' match."""
    return " ".join(sorted(name_words(name)))


def company_words(company: str) -> list[str]:
    s = _ascii_lower(company).replace("&", " and ")
    return [w for w in re.findall(r"[a-z0-9]+", s) if w not in _COMPANY_SUFFIXES]


def company_key(company: str) -> str:
    """Spaces, punctuation, case and legal suffixes removed, aliases applied."""
    key = "".join(company_words(company))
    return COMPANY_ALIASES.get(key, key)


def _acronym(company: str) -> str:
    words = [w for w in company_words(company) if w not in _ACRONYM_SKIP]
    return "".join(w[0] for w in words)


def same_company(a: str, b: str) -> tuple[bool, bool]:
    """
    Returns (is_same, matched_by_acronym).
    Deliberately NO 'one name contains the other' rule: that would merge
    'Air India' with 'Air India Express', which are different employers.
    """
    ka, kb = company_key(a), company_key(b)
    if ka and ka == kb:
        return True, False
    for short, long_ in ((a, b), (b, a)):
        ks = company_key(short)
        if len(ks) >= 3 and ks == _acronym(long_):
            return True, True
    return False, False


def names_overlap(key_a: str, key_b: str) -> bool:
    """True if one name's words are all contained in the other ('dover' in 'dover josh')."""
    wa, wb = set(key_a.split()), set(key_b.split())
    return bool(wa) and bool(wb) and (wa <= wb or wb <= wa)


_STOP = {"the", "a", "an", "of", "to", "in", "on", "at", "for", "and", "as",
         "is", "by", "with", "its", "after", "new", "says", "set"}


def title_words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", _ascii_lower(title))
            if w not in _STOP and len(w) > 2}


def same_story(title_a: str, title_b: str,
               min_shared: int = 3, min_overlap: float = 0.5) -> bool:
    """
    Rough 'same story' test for news titles: they share at least `min_shared`
    meaningful words AND that is at least `min_overlap` of the shorter title.
    A heuristic, tune the two numbers after looking at real results.
    """
    wa, wb = title_words(title_a), title_words(title_b)
    if not wa or not wb:
        return False
    shared = len(wa & wb)
    return shared >= min_shared and shared / min(len(wa), len(wb)) >= min_overlap



# ---------------------------------------------------------------------- links
_TRACKING_PREFIXES = ("utm_", "mc_", "pk_")
_TRACKING_KEYS = {"fbclid", "gclid", "dclid", "msclkid", "igshid", "ref", "ref_src", "ref_url",
                  "cid", "cmpid", "ncid", "userab", "outputtype", "output", "amp", "amp_js_v"}


def canonical_url(url: str) -> str:
    """
    One address per article: removes tracking parameters, the #fragment and a trailing
    /amp. Parameters that may identify the article (like ?id=5) are kept.
    Never raises; returns the input unchanged if it is not a normal link.
    """
    text = (url or "").strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    if not parts.scheme or not parts.netloc:
        return text
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in _TRACKING_KEYS and not k.lower().startswith(_TRACKING_PREFIXES)]
    path = re.sub(r"/amp/?$", "", parts.path, flags=re.IGNORECASE) or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))