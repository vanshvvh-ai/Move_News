"""Request and response models for the ALIP API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


ScanStatusValue = Literal[
    "queued", "fetching", "fetched", "extracting", "stopping", "cancelled",
    "done", "failed"
]


class ScanCreateRequest(BaseModel):
    regions: list[str] | str | None = None


class ScanCounts(BaseModel):
    headlines_found: int = 0
    leadership_candidates: int = 0
    extraction_attempted: int = 0
    movements_saved: int = 0
    extraction_failed: int = 0
    skipped_old_articles: int = 0


class ScanStartResponse(BaseModel):
    scan_id: str
    status: ScanStatusValue


class ScanStopResponse(BaseModel):
    scan_id: str
    status: Literal["stopping", "cancelled"]


class RegionResponse(BaseModel):
    code: str
    label: str


class FailedExtractionResponse(BaseModel):
    headline: str
    url: str
    reason: str
    failed_at: datetime


class ScanResponse(ScanStartResponse):
    phase: str
    progress_message: str
    counts: ScanCounts
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    regions: list[str] = Field(default_factory=list)
    failed_extractions: list[FailedExtractionResponse] = Field(default_factory=list)


class ExtractRequest(BaseModel):
    mode: str


class MovementResponse(BaseModel):
    id: int
    executive_name: str
    new_role: str
    company: str
    change_type: str
    previous_role: str | None = None
    previous_company: str | None = None
    predecessor: str | None = None
    effective_date: str | None = None
    source_name: str | None = None
    source_url: str
    published_at: str | None = None
    confidence: str
    needs_review: bool
    discovered_at: datetime


class MovementSourceResponse(BaseModel):
    source_url: str
    source_name: str | None = None


class MovementSummaryResponse(BaseModel):
    id: int
    executive_name: str
    company: str
    summary: str | None = None
    source_url: str
    sources: list[MovementSourceResponse]


class MovementHistoryResponse(BaseModel):
    items: list[MovementResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    scan_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
