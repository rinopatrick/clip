"""Business logic for link shortening and analytics."""

from __future__ import annotations

import logging
import secrets
import string
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from user_agents import parse

from clip.exceptions import ConflictError, GoneError

if TYPE_CHECKING:
    from clip.adapters.database import Database

logger = logging.getLogger(__name__)

_ALPHABET = string.ascii_letters + string.digits


def generate_slug(length: int = 6) -> str:
    """Generate a short random slug."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def parse_user_agent(ua_string: str) -> dict[str, str]:
    """Parse user agent string into device/browser/os."""
    try:
        ua = parse(ua_string)
        return {
            "device": ua.get_device(),
            "browser": ua.get_browser(),
            "os": ua.get_os(),
        }
    except Exception:
        return {"device": "Unknown", "browser": "Unknown", "os": "Unknown"}


class ClipService:
    """Business logic for link shortening and click analytics."""

    def __init__(self, db: Database, base_url: str, max_slug_length: int = 32) -> None:
        self._db = db
        self._base_url = base_url.rstrip("/")
        self._max_slug_length = max_slug_length

    async def create_link(
        self,
        url: str,
        slug: str | None = None,
        title: str | None = None,
        expiry_type: str = "permanent",
        expiry_hours: int | None = None,
        max_clicks: int | None = None,
    ) -> dict[str, Any]:
        """Create a shortened link."""
        if slug:
            if len(slug) > self._max_slug_length or not slug.replace("-", "").replace("_", "").isalnum():
                raise ValueError("Invalid slug format")
        else:
            max_attempts = 5
            for attempt in range(1, max_attempts + 1):
                slug = generate_slug()
                try:
                    return await self._db.create_link(
                        slug, url, title, expiry_type, expiry_hours, max_clicks
                    )
                except ConflictError:
                    if attempt == max_attempts:
                        raise
                    logger.warning("Slug collision, retrying (%d/%d)", attempt, max_attempts)

        return await self._db.create_link(
            slug, url, title, expiry_type, expiry_hours, max_clicks
        )

    async def get_link(self, slug: str) -> dict[str, Any]:
        """Get link by slug, checking expiry."""
        link = await self._db.get_link_by_slug(slug)
        if link.get("is_expired"):
            raise GoneError(f"Link '{slug}' has expired")
        return link

    async def record_click(
        self,
        link_id: int,
        ip: str,
        user_agent: str,
        referer: str,
    ) -> None:
        """Record a click with parsed analytics."""
        parsed = parse_user_agent(user_agent)
        await self._db.increment_clicks(link_id)
        await self._db.record_click(
            link_id=link_id,
            ip=ip,
            user_agent=user_agent,
            referer=referer,
            country="Unknown",  # Would need GeoIP for real country detection
            device=parsed["device"],
            browser=parsed["browser"],
            os=parsed["os"],
        )

    async def get_links(
        self, offset: int = 0, limit: int = 50
    ) -> tuple[list[dict[str, Any]], int]:
        """List all links."""
        return await self._db.get_links(offset, limit)

    async def get_clicks(
        self, link_id: int, offset: int = 0, limit: int = 50
    ) -> tuple[list[dict[str, Any]], int]:
        """Get click analytics for a link."""
        return await self._db.get_clicks(link_id, offset, limit)

    async def get_stats(self, link_id: int) -> dict[str, Any]:
        """Get aggregated stats."""
        return await self._db.get_stats(link_id)

    async def delete_link(self, slug: str) -> None:
        """Delete a link."""
        await self._db.delete_link(slug)
        logger.info("Deleted link %s", slug)

    async def get_qr_code_url(self, slug: str) -> str:
        """Get the QR code URL for a link."""
        short_url = f"{self._base_url}/{slug}"
        # Generate QR code using Google's chart API (free, no deps)
        import urllib.parse
        encoded = urllib.parse.quote(short_url, safe='')
        return f"https://chart.googleapis.com/chart?cht=qr&chs=300x300&chld=H|0&chl={encoded}"
