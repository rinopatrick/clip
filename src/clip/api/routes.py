"""FastAPI application and route definitions."""

from __future__ import annotations

from collections.abc import AsyncGenerator  # noqa: TC003
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from clip.adapters.database import Database
from clip.config import Settings
from clip.domain.models import LinkCreateRequest, LinkListResponse, LinkResponse
from clip.exceptions import ClipError, ConflictError, NotFoundError
from clip.logging import get_logger, setup_logging
from clip.services.clip_service import ClipService

settings = Settings()
setup_logging("DEBUG" if settings.debug else "INFO")
logger = get_logger(__name__)

db = Database(settings)
clip_service = ClipService(db, base_url=settings.base_url, max_slug_length=settings.max_slug_length)

STATIC_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static"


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
    version="0.1.0",
    lifespan=lifespan,
)


@app.exception_handler(ClipError)
async def clip_error_handler(_request: Request, exc: ClipError) -> JSONResponse:
    """Handle application-specific errors."""
    status = 404 if isinstance(exc, NotFoundError) else 409 if isinstance(exc, ConflictError) else 400
    logger.warning("Clip error (%d): %s", status, exc)
    return JSONResponse(status_code=status, content={"error": str(exc)})


# ── Health ────────────────────────────────────────────────────────────


@app.get("/health")
async def health() -> dict[str, str]:
    """Service health check endpoint."""
    return {"status": "healthy"}


# ── Link Management ──────────────────────────────────────────────────


@app.post("/api/links")
async def create_link(payload: LinkCreateRequest) -> LinkResponse:
    """Create a new shortened link."""
    result = await clip_service.create_link(
        url=str(payload.url),
        slug=payload.slug,
        title=payload.title,
    )
    return LinkResponse(
        id=result["id"],
        slug=result["slug"],
        url=result["url"],
        short_url=f"{settings.base_url}/{result['slug']}",
        title=result["title"],
        created_at=result["created_at"],
        clicks=result["clicks"],
    )


@app.get("/api/links")
async def list_links(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> LinkListResponse:
    """List all shortened links."""
    links, total = await clip_service.get_links(offset, limit)
    return LinkListResponse(
        links=[
            LinkResponse(
                id=link["id"],
                slug=link["slug"],
                url=link["url"],
                short_url=f"{settings.base_url}/{link['slug']}",
                title=link["title"],
                created_at=link["created_at"],
                clicks=link["clicks"],
            )
            for link in links
        ],
        total=total,
        offset=offset,
        limit=limit,
    )


@app.get("/api/links/{slug}")
async def get_link(slug: str) -> LinkResponse:
    """Get link details by slug."""
    result = await clip_service.get_link(slug)
    return LinkResponse(
        id=result["id"],
        slug=result["slug"],
        url=result["url"],
        short_url=f"{settings.base_url}/{result['slug']}",
        title=result["title"],
        created_at=result["created_at"],
        clicks=result["clicks"],
    )


@app.delete("/api/links/{slug}")
async def delete_link(slug: str) -> dict[str, str]:
    """Delete a shortened link."""
    await clip_service.delete_link(slug)
    return {"status": "deleted"}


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
