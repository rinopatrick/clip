"""FastAPI application and route definitions."""

from __future__ import annotations

from collections.abc import AsyncGenerator  # noqa: TC003
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from clip.adapters.database import Database
from clip.config import Settings
from clip.domain.expiry import LinkExpiry
from clip.domain.models import (
    LinkCreateRequest,
    LinkListResponse,
    LinkResponse,
    QRCodeResponse,
)
from clip.exceptions import ClipError, ConflictError, GoneError, NotFoundError
from clip.logging import get_logger, setup_logging
from clip.services.clip_service import ClipService

settings = Settings()
setup_logging("DEBUG" if settings.debug else "INFO")
logger = get_logger(__name__)

db = Database(settings)
clip_service = ClipService(db, base_url=settings.base_url, max_slug_length=settings.max_slug_length)

STATIC_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static"
FRONTEND_SCRIPT = STATIC_DIR / "app.js"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    """Manage application startup and shutdown lifecycle."""
    await db.connect()
    logger.info("Clip started on %s:%d", settings.host, settings.port)
    yield
    await db.close()
    logger.info("Clip shut down")


app = FastAPI(
    title="Clip",
    description="Self-hosted URL shortener with analytics",
    version="0.2.0",
    lifespan=lifespan,
)


@app.exception_handler(ClipError)
async def clip_error_handler(_request: Request, exc: ClipError) -> JSONResponse:
    """Handle application-specific errors."""
    status = 404 if isinstance(exc, NotFoundError) else 409 if isinstance(exc, ConflictError) else 410 if isinstance(exc, GoneError) else 400
    logger.warning("Clip error (%d): %s", status, exc)
    return JSONResponse(status_code=status, content={"error": str(exc)})


# ── Health ────────────────────────────────────────────────────────────


@app.get("/health")
async def health() -> dict[str, str]:
    """Service health check endpoint."""
    return {"status": "healthy"}


# ── Link Management ──────────────────────────────────────────────────


def _link_response(result: dict[str, Any]) -> LinkResponse:
    """Build a LinkResponse from raw dict."""
    return LinkResponse(
        id=result["id"],
        slug=result["slug"],
        url=result["url"],
        short_url=f"{settings.base_url}/{result['slug']}",
        title=result.get("title"),
        created_at=result["created_at"],
        clicks=result["clicks"],
        expiry_type=result.get("expiry_type", "permanent"),
        expiry_hours=result.get("expiry_hours"),
        max_clicks=result.get("max_clicks"),
        expires_at=result.get("expires_at"),
        is_expired=result.get("is_expired", False),
    )


@app.post("/api/links")
async def create_link(payload: LinkCreateRequest) -> LinkResponse:
    """Create a new shortened link."""
    result = await clip_service.create_link(
        url=str(payload.url),
        slug=payload.slug,
        title=payload.title,
        expiry=LinkExpiry(
            expiry_type=payload.expiry_type,
            expiry_hours=payload.expiry_hours,
            max_clicks=payload.max_clicks,
        ),
    )
    return _link_response(result)


@app.get("/api/links")
async def list_links(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> LinkListResponse:
    """List all shortened links."""
    links, total = await clip_service.get_links(offset, limit)
    return LinkListResponse(
        links=[_link_response(link) for link in links],
        total=total,
        offset=offset,
        limit=limit,
    )


@app.get("/api/links/{slug}")
async def get_link(slug: str) -> LinkResponse:
    """Get link details by slug."""
    result = await clip_service.get_link(slug)
    return _link_response(result)


@app.delete("/api/links/{slug}")
async def delete_link(slug: str) -> dict[str, str]:
    """Delete a shortened link."""
    await clip_service.delete_link(slug)
    return {"status": "deleted"}


# ── QR Code ──────────────────────────────────────────────────────────


@app.get("/api/links/{slug}/qr")
async def get_qr_code(slug: str) -> QRCodeResponse:
    """Get QR code for a shortened link."""
    await clip_service.get_link(slug)
    qr_url = await clip_service.get_qr_code_url(slug)
    return QRCodeResponse(
        slug=slug,
        qr_url=qr_url,
        short_url=f"{settings.base_url}/{slug}",
    )


# ── Analytics ────────────────────────────────────────────────────────


@app.get("/api/links/{slug}/clicks")
async def get_clicks(
    slug: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Get click analytics for a link."""
    link = await clip_service.get_link(slug)
    clicks, total = await clip_service.get_clicks(link["id"], offset, limit)
    stats = await clip_service.get_stats(link["id"])
    return {
        "clicks": clicks,
        "total": total,
        "offset": offset,
        "limit": limit,
        "stats": stats,
    }


# Register the dashboard script before /{slug}; the root static mount comes last.
if FRONTEND_SCRIPT.is_file():

    @app.get("/app.js", include_in_schema=False)
    async def frontend_script() -> FileResponse:
        return FileResponse(FRONTEND_SCRIPT)


# ── Redirect ─────────────────────────────────────────────────────────


@app.get("/{slug}")
async def redirect(slug: str, request: Request) -> RedirectResponse:
    """Redirect to the original URL and record analytics."""
    link = await clip_service.get_link(slug)

    ip = request.client.host if request.client else ""
    user_agent = request.headers.get("user-agent", "")
    referer = request.headers.get("referer", "")

    await clip_service.record_click(
        link_id=link["id"],
        ip=ip,
        user_agent=user_agent,
        referer=referer,
    )

    return RedirectResponse(url=link["url"], status_code=302)


# ── Static Frontend (must be last mount) ─────────────────────────────

if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
