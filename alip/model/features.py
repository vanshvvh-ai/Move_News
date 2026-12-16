"""Text preprocessing and domain signals used by the leadership pre-filter."""

import re
from typing import Iterable

import numpy as np
from scipy.sparse import csr_matrix


_PUBLISHER_URL_SUFFIX = re.compile(r"\s+-\s+https?://\S+\s*$", re.IGNORECASE)
_PUBLISHER_NAME_SUFFIX = re.compile(
    r"\s+-\s+([A-Z][A-Za-z0-9&'.]+"
    r"(?:(?:\s+(?:[A-Z][A-Za-z0-9&'.]+|of|the|and|for|in|on|at)){0,5}))\s*$"
)
AVIATION_DOMAIN_RE = re.compile(
    r"(?:\b(?:air|airline|airlines|airways|airport|airports|aviation|aerospace|"
    r"aircraft|airliner|boeing|airbus|embraer|bombardier|jet|jets|flight|"
    r"flights|cargo|mro|evtol|helicopter|helicopters|hangar|runway|cockpit|"
    r"pilot|pilots|avionic|avionics|turboprop|jetblue|westjet|indigo|spicejet|"
    r"delta|united|american airlines|ryanair|lufthansa|qatar|etihad|emirates|"
    r"safran|rolls-royce|honeywell|draganfly|lunr|spirit|frontier|southwest|"
    r"alaska|qantas|cathay|singapore airlines|turkish|klm|iberia|sas|finnair|"
    r"tap|avianca|latam|copa|gol|azul|volaris|viva|allegiant|sun country|"
    r"breeze|avelo|porter|air transat|flair|lynx|dnata|pia|oman air|air astana|"
    r"egyptair|ethiopian airlines|capital a|airasia|ge aerospace|vertical "
    r"aerospace|ascendance|alliance aviation|alliance airlines|nbaa|icao|iata|"
    r"faa|dgca|easa|azorra)\b|\baero[a-z]*\b)",
    re.IGNORECASE,
)
CXO_BOARD_ROLE_RE = re.compile(
    r"\b(?:ceo|cfo|coo|cto|chro|cmo|cio|cco|cxo|chief executive|"
    r"chief financial|chief operating|chief technology|chief human|"
    r"chief commercial|chief officer|president|chairman|chairwoman|"
    r"chairperson|chair|managing director|executive director|"
    r"board of directors|board member|supervisory board|independent director|"
    r"non-executive director|deputy ceo|interim ceo)\b",
    re.IGNORECASE,
)
LEADERSHIP_ACTION_RE = re.compile(
    r"\b(?:appoint|appoints|appointed|appointment|name|names|named|naming|"
    r"step down|steps down|stepping down|resign|resigns|resigned|resignation|"
    r"retire|retires|retired|retirement|succeed|succeeds|succeeded|succession|"
    r"elect|elected|elevate|elevated|promote|promoted|take over|takes over|"
    r"taking over|assume|assumes|assumed|step aside|exit|exits|exiting|leave|"
    r"leaves|leaving|depart|departs|departure|replace|replaces|replaced|"
    r"interim|acting|designate)\b",
    re.IGNORECASE,
)


def strip_publisher_suffix(text: str) -> str:
    """Remove a trailing RSS publisher URL or title-cased publisher name."""
    value = str(text or "").strip()
    value = _PUBLISHER_URL_SUFFIX.sub("", value)
    publisher_match = _PUBLISHER_NAME_SUFFIX.search(value)
    if publisher_match:
        value = value[: publisher_match.start()]
    return value.strip()


def preprocess_texts(texts: Iterable[object]) -> list[str]:
    """Normalize text values for use by a scikit-learn FunctionTransformer."""
    return [strip_publisher_suffix(str(text or "")) for text in texts]


def extract_domain_features(texts: Iterable[object]) -> csr_matrix:
    """Return weighted aviation, executive-role, and transition signals."""
    normalized_texts = preprocess_texts(texts)
    features = np.zeros((len(normalized_texts), 6), dtype=float)

    for index, text in enumerate(normalized_texts):
        has_av = float(bool(AVIATION_DOMAIN_RE.search(text)))
        has_role = float(bool(CXO_BOARD_ROLE_RE.search(text)))
        has_act = float(bool(LEADERSHIP_ACTION_RE.search(text)))
        features[index] = (
            has_av * 2.0,
            has_role * 1.5,
            has_act,
            has_av * has_role * 3.0,
            has_av * has_role * has_act * 3.0,
            float(has_role == 1.0 and has_av == 0.0) * 3.0,
        )

    return csr_matrix(features)
