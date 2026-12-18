"""FastAPI application exposing scan and movement operations."""

import hmac
import logging
import math
import os
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from alip import config
from alip.core import pipeline_v2
from alip.database import db
from .schemas import (
    ErrorResponse,
    ExtractRequest,
    FailedExtractionResponse,
    MovementHistoryResponse,
    MovementResponse,
    MovementSummaryResponse,
    RegionResponse,
    ScanCreateRequest,
    ScanCounts,
    ScanResponse,
    ScanStartResponse,
    ScanStopResponse,
)

logger = logging.getLogger(__name__)
KOLKATA = ZoneInfo("Asia/Kolkata")
COUNT_FIELDS = (
    "headlines_found",
    "leadership_candidates",
    "extraction_attempted",
    "movements_saved",
    "extraction_failed",
    "skipped_old_articles",
)
REGION_LABELS = {
    "US": "United States",
    "GB": "United Kingdom",
    "IN": "India",
    "AE": "United Arab Emirates",
}
DEFAULT_FRONTEND_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173"
)


def _parse_frontend_origins(value: str) -> list[str]:
    origins = []
    for candidate in value.split(","):
        origin = candidate.strip().rstrip("/")
        if origin and origin not in origins:
            origins.append(origin)
    return origins


fastapi_app = FastAPI(title="ALIP API", version="1.0.0")


def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None),
) -> None:
    if request.method == "OPTIONS":
        return
    expected = os.environ.get("API_KEY")
    if expected and not hmac.compare_digest(x_api_key or "", expected):
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_api_key", "message": "A valid X-API-Key header is required."},
        )


@fastapi_app.exception_handler(HTTPException)
async def handle_http_error(_request, exc: HTTPException):
    detail = exc.detail
    if not isinstance(detail, dict) or "code" not in detail or "message" not in detail:
        detail = {"code": "http_error", "message": str(detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": detail})


@fastapi_app.exception_handler(RequestValidationError)
async def handle_validation_error(_request, exc: RequestValidationError):
    message = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    )
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": message or "Request validation failed.",
            }
        },
    )


@fastapi_app.exception_handler(Exception)
async def handle_unexpected_error(_request, exc: Exception):
    logger.error(
        "Unhandled API error",
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "internal_error",
                "message": "An unexpected server error occurred.",
            }
        },
    )


@fastapi_app.on_event("startup")
def initialize_api() -> None:
    db.init_db()
    db.fail_interrupted_scan_runs()


def _normalise_counts(value: dict[str, Any] | None) -> dict[str, int]:
    value = value or {}
    return {field: int(value.get(field, 0) or 0) for field in COUNT_FIELDS}


def _scan_response(row: dict) -> ScanResponse:
    return ScanResponse(
        scan_id=row["id"],
        status=row["status"],
        phase=row["phase"],
        progress_message=row["progress_message"],
        counts=ScanCounts(**_normalise_counts(row["counts"])),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        error=row["error"],
        regions=row.get("regions") or [],
        failed_extractions=[
            FailedExtractionResponse(**failure)
            for failure in db.get_scan_failures(row["id"])
        ],
    )


def _progress_callback(scan_id: str, *, extracting: bool):
    def update(message: str) -> None:
        text = str(message).strip()[:500]
        if not text:
            return
        phase = "extracting" if extracting else "fetching"
        if not extracting:
            lowered = text.lower()
            if "scoring" in lowered or "pre-filter" in lowered:
                phase = "scoring"
        db.update_scan_run(
            scan_id,
            status="extracting" if extracting else "fetching",
            phase=phase,
            progress_message=text,
        )

    return update


def _mark_failed(scan_id: str, exc: Exception) -> None:
    logger.error(
        "Scan %s failed",
        scan_id,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    row = db.get_scan_run(scan_id)
    if row and row["status"] == "stopping":
        db.finish_scan_cancellation(scan_id)
        return
    counts = _normalise_counts(row["counts"] if row else None)
    db.update_scan_run(
        scan_id,
        status="failed",
        phase="failed",
        progress_message="Scan failed.",
        counts=counts,
        error=f"{type(exc).__name__}: {exc}"[:2000],
        finished=True,
    )
    latest = db.get_scan_run(scan_id)
    if latest and latest["status"] == "stopping":
        db.finish_scan_cancellation(scan_id)


def _run_fetch_phase(
    scan_id: str, regions: list[dict] | None = None
) -> None:
    try:
        if db.is_scan_stopping(scan_id):
            db.finish_scan_cancellation(scan_id)
            return
        db.update_scan_run(
            scan_id,
            status="fetching",
            phase="fetching",
            progress_message="Fetching headlines and scoring candidates.",
        )
        result = pipeline_v2.run_scan_fetch_phase(
            scan_id,
            regions=regions,
            progress=_progress_callback(scan_id, extracting=False),
        )
        if db.is_scan_stopping(scan_id):
            db.finish_scan_cancellation(scan_id)
            return
        counts = {
            "headlines_found": result.get("headlines_found", 0),
            "leadership_candidates": result.get("leadership_changes", 0),
            "extraction_attempted": 0,
            "movements_saved": 0,
            "extraction_failed": 0,
            "skipped_old_articles": result.get("skipped_old_articles", 0),
        }
        db.update_scan_run(
            scan_id,
            status="fetched",
            phase="fetched",
            progress_message="Fetch complete. Choose movements to extract.",
            counts=counts,
        )
        if db.is_scan_stopping(scan_id):
            db.finish_scan_cancellation(scan_id)
    except pipeline_v2.ScanCancelled:
        db.finish_scan_cancellation(scan_id)
    except Exception as exc:
        _mark_failed(scan_id, exc)


def _run_extraction_phase(scan_id: str) -> None:
    try:
        if db.is_scan_stopping(scan_id):
            db.finish_scan_cancellation(scan_id)
            return
        result = pipeline_v2.run_scan_extraction_phase(
            scan_id, progress=_progress_callback(scan_id, extracting=True)
        )
        if db.is_scan_stopping(scan_id):
            db.finish_scan_cancellation(scan_id)
            return
        row = db.get_scan_run(scan_id)
        counts = _normalise_counts(row["counts"] if row else None)
        counts["extraction_attempted"] += result.get("extraction_attempted", 0)
        counts["movements_saved"] += result.get("movement_saved", 0)
        counts["extraction_failed"] += result.get("extraction_failed", 0)
        counts["skipped_old_articles"] += result.get("skipped_old_articles", 0)
        message = "Movement extraction complete."
        if counts["extraction_failed"]:
            message += " Failed items remain pending for retry."
        db.update_scan_run(
            scan_id,
            status="done",
            phase="done",
            progress_message=message,
            counts=counts,
            finished=True,
        )
        if db.is_scan_stopping(scan_id):
            db.finish_scan_cancellation(scan_id)
    except pipeline_v2.ScanCancelled:
        db.finish_scan_cancellation(scan_id)
    except Exception as exc:
        _mark_failed(scan_id, exc)


def _active_scan_conflict() -> HTTPException:
    active = db.get_active_scan_run()
    detail = {
        "code": "scan_already_running",
        "message": "Another scan is currently running.",
    }
    if active:
        detail["scan_id"] = active["id"]
        detail["message"] = f"Scan {active['id']} is currently running."
    return HTTPException(status_code=409, detail=detail)


def _select_regions(request: ScanCreateRequest | None) -> list[dict]:
    configured = {
        str(region["gl"]).upper(): region
        for region in config.GOOGLE_NEWS_REGIONS
    }
    requested = request.regions if request else None
    if (
        requested is None
        or requested == []
        or (isinstance(requested, str) and requested.strip().lower() == "all")
    ):
        codes = list(configured)
    elif isinstance(requested, str):
        code = requested.strip().upper()
        if code not in configured:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "unknown_region",
                    "message": f"Unknown region code(s): {code}.",
                },
            )
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_regions",
                "message": "regions must be a list of region codes or 'all'.",
            },
        )
    else:
        codes = list(dict.fromkeys(code.upper() for code in requested))
    unknown = [code for code in codes if code not in configured]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "unknown_region",
                "message": f"Unknown region code(s): {', '.join(unknown)}.",
            },
        )
    return [configured[code] for code in codes]


@fastapi_app.get(
    "/api/regions",
    response_model=list[RegionResponse],
    dependencies=[Depends(require_api_key)],
)
def get_regions() -> list[RegionResponse]:
    return [
        RegionResponse(
            code=str(region["gl"]).upper(),
            label=REGION_LABELS.get(
                str(region["gl"]).upper(), str(region["gl"]).upper()
            ),
        )
        for region in config.GOOGLE_NEWS_REGIONS
    ]


@fastapi_app.post(
    "/api/scans",
    response_model=ScanStartResponse,
    status_code=202,
    dependencies=[Depends(require_api_key)],
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_scan(
    background_tasks: BackgroundTasks,
    request: ScanCreateRequest | None = None,
) -> ScanStartResponse:
    regions = _select_regions(request)
    region_codes = [str(region["gl"]).upper() for region in regions]
    scan_id = str(uuid4())
    try:
        db.create_scan_run(scan_id, region_codes)
    except psycopg.errors.UniqueViolation:
        raise _active_scan_conflict()
    background_tasks.add_task(_run_fetch_phase, scan_id, regions)
    return ScanStartResponse(scan_id=scan_id, status="queued")


@fastapi_app.get(
    "/api/scans/latest",
    response_model=ScanResponse | None,
    dependencies=[Depends(require_api_key)],
)
def get_latest_scan() -> ScanResponse | None:
    row = db.get_latest_scan_run()
    return _scan_response(row) if row else None


@fastapi_app.get(
    "/api/scans/{scan_id}",
    response_model=ScanResponse,
    dependencies=[Depends(require_api_key)],
    responses={404: {"model": ErrorResponse}},
)
def get_scan(scan_id: str) -> ScanResponse:
    row = db.get_scan_run(scan_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "scan_not_found", "message": "Scan was not found."},
        )
    return _scan_response(row)


@fastapi_app.post(
    "/api/scans/{scan_id}/stop",
    response_model=ScanStopResponse,
    status_code=202,
    dependencies=[Depends(require_api_key)],
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def stop_scan(scan_id: str) -> ScanStopResponse:
    row = db.request_scan_stop(scan_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "scan_not_found", "message": "Scan was not found."},
        )
    status = row["status"]
    if status in ("done", "failed", "cancelled"):
        if not (status == "cancelled" and row.get("accepted")):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "scan_not_stoppable",
                    "message": f"Scan cannot be stopped while status is '{status}'.",
                },
            )
    return ScanStopResponse(scan_id=scan_id, status=status)


@fastapi_app.post(
    "/api/scans/{scan_id}/extract",
    response_model=ScanStartResponse,
    status_code=202,
    dependencies=[Depends(require_api_key)],
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 501: {"model": ErrorResponse}},
)
def extract_scan(
    scan_id: str,
    request: ExtractRequest,
    background_tasks: BackgroundTasks,
) -> ScanStartResponse:
    if request.mode == "news":
        raise HTTPException(
            status_code=501,
            detail={
                "code": "mode_not_supported",
                "message": "News extraction is not supported; choose mode='movements'.",
            },
        )
    if request.mode != "movements":
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_mode",
                "message": "mode must be 'movements'.",
            },
        )
    try:
        row = db.claim_scan_extraction(scan_id)
    except psycopg.errors.UniqueViolation:
        raise _active_scan_conflict()
    if row is None:
        existing = db.get_scan_run(scan_id)
        if existing is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "scan_not_found", "message": "Scan was not found."},
            )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "scan_not_ready",
                "message": f"Extraction requires status 'fetched'; current status is '{existing['status']}'.",
                "scan_id": scan_id,
            },
        )
    background_tasks.add_task(_run_extraction_phase, scan_id)
    return ScanStartResponse(scan_id=scan_id, status="extracting")


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=KOLKATA)
    return start, start + timedelta(days=1)


def _history_bounds(
    from_date: date | None, to_date: date | None
) -> tuple[datetime, datetime]:
    local_today = datetime.now(KOLKATA).date()
    first_day = from_date or date.min
    last_day = to_date or local_today
    if first_day > last_day:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_date_range",
                "message": "'from' must be on or before 'to'.",
            },
        )
    start, _ = _day_bounds(first_day)
    _, end = _day_bounds(last_day)
    return start, end


@fastapi_app.get(
    "/api/movements",
    response_model=list[MovementResponse],
    dependencies=[Depends(require_api_key)],
)
def get_movements(for_date: date | None = Query(default=None, alias="date")):
    selected_date = for_date or datetime.now(KOLKATA).date()
    start, end = _day_bounds(selected_date)
    return db.list_moves_between(start, end)


@fastapi_app.get(
    "/api/movements/history",
    response_model=MovementHistoryResponse,
    dependencies=[Depends(require_api_key)],
)
def get_movement_history(
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    company: str | None = Query(default=None, max_length=200),
    q: str | None = Query(default=None, max_length=200),
) -> MovementHistoryResponse:
    start, end = _history_bounds(from_date, to_date)
    items, total = db.get_moves_history(start, end, page, page_size, company, q)
    return MovementHistoryResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size),
    )


@fastapi_app.get(
    "/api/movements/{move_id}/summary",
    response_model=MovementSummaryResponse,
    dependencies=[Depends(require_api_key)],
    responses={404: {"model": ErrorResponse}},
)
def get_movement_summary(
    move_id: int = Path(..., gt=0),
) -> MovementSummaryResponse:
    move = db.get_move_summary(move_id)
    if move is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "movement_not_found",
                "message": "Movement was not found.",
            },
        )
    return move


_configured_origins = os.environ.get(
    "FRONTEND_ORIGINS",
    DEFAULT_FRONTEND_ORIGINS,
)
app = CORSMiddleware(
    app=fastapi_app,
    allow_origins=_parse_frontend_origins(_configured_origins),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
    allow_credentials=False,
)
