"""
models.py
---------
The shared data schema every other file passes around. This has zero
dependencies on the rest of the project on purpose: it should always be
safe to import from anywhere without risking circular imports.

New fields are all Optional, so existing code that builds
AviationLeadershipMove(executive_name=..., new_role=..., company=...,
source_url=..., confidence=...) keeps working unchanged.
"""

from typing import Literal, Optional

from pydantic import BaseModel

TextQuality = Literal["good", "thin", "wrong_page", "missing"]


class AviationLeadershipMove(BaseModel):
    executive_name: str
    new_role: str
    company: str
    source_url: str
    confidence: str  # "high" / "medium" / "low"

    # Filled when we have read the article (Pass 2)
    change_type: Optional[str] = None       # appointment / departure / promotion / retirement / board_appointment
    previous_role: Optional[str] = None
    previous_company: Optional[str] = None
    predecessor: Optional[str] = None   
    effective_date: Optional[str] = None    # ISO yyyy-mm-dd, or None if unclear
    summary: Optional[str] = None
    source_name: Optional[str] = None
    published_at: Optional[str] = None
    text_quality: Optional[TextQuality] = None


class NewsItem(BaseModel):
    title: str
    category: Literal[
        "airlines", "airports", "mro", "defence_tech", "safety",
        "regulation", "cargo", "business_aviation", "space", "other_aviation",
    ]
    source_url: str
    summary: Optional[str] = None
    source_name: Optional[str] = None
    published_at: Optional[str] = None
    text_quality: Optional[TextQuality] = None