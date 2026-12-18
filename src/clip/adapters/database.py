"""SQLite database adapter with async support."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import aiosqlite

from clip.domain.expiry import LinkExpiry
from clip.exceptions import ConflictError, NotFoundError, StorageError

if TYPE_CHECKING:
    from clip.config import Settings

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    url TEXT NOT NULL,
    title TEXT,
    created_at TEXT NOT NULL,
    clicks INTEGER NOT NULL DEFAULT 0,
    expiry_type TEXT NOT NULL DEFAULT 'permanent',
    expiry_hours INTEGER,
    max_clicks INTEGER,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS clicks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id INTEGER NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    referer TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    device TEXT NOT NULL DEFAULT '',
    browser TEXT NOT NULL DEFAULT '',
    os TEXT NOT NULL DEFAULT '',
    clicked_at TEXT NOT NULL,
    FOREIGN KEY (link_id) REFERENCES links(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_clicks_link_id ON clicks(link_id);
CREATE INDEX IF NOT EXISTS idx_clicks_clicked_at ON clicks(clicked_at);
"""


class Database:
    """Async SQLite database adapter for Clip."""

    def __init__(self, settings: Settings) -> None:
        self._db_path = str(settings.db_path)
        self._ttl_days = settings.request_ttl_days
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open database connection and initialize schema."""
        if self._db is not None:
            await self.close()
        self._db = await aiosqlite.connect(self._db_path)
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.execute("PRAGMA foreign_keys=ON")
        await self.db.executescript(_SCHEMA)
        await self._migrate_expiry_columns()
        # Create index after migration ensures column exists
        await self.db.execute("CREATE INDEX IF NOT EXISTS idx_links_expires_at ON links(expires_at)")
        await self.db.commit()
        logger.info("Database initialized at %s", self._db_path)

    async def _migrate_expiry_columns(self) -> None:
        """Add expiry columns if they don't exist (migration from old schema)."""
        cursor = await self.db.execute("PRAGMA table_info(links)")
        columns = {row[1] for row in await cursor.fetchall()}

        if "expiry_type" not in columns:
            await self.db.execute(
                "ALTER TABLE links ADD COLUMN expiry_type TEXT NOT NULL DEFAULT 'permanent'"
            )
        if "expiry_hours" not in columns:
            await self.db.execute(
                "ALTER TABLE links ADD COLUMN expiry_hours INTEGER"
            )
        if "max_clicks" not in columns:
            await self.db.execute(
                "ALTER TABLE links ADD COLUMN max_clicks INTEGER"
            )
        if "expires_at" not in columns:
            await self.db.execute(
                "ALTER TABLE links ADD COLUMN expires_at TEXT"
            )

    async def close(self) -> None:
        """Close the database connection."""
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        """Return active database connection or raise."""
        if self._db is None:
            msg = "Database not connected. Call connect() first."
            raise StorageError(msg)
        return self._db

    async def create_link(
        self,
        slug: str,
        url: str,
        title: str | None = None,
        *,
        expiry: LinkExpiry | None = None,
    ) -> dict[str, Any]:
        """Insert a new shortened link."""
        expiry = expiry if expiry is not None else LinkExpiry()
        now = datetime.now().isoformat()
        expires_at = None
        if expiry.expiry_type == "time" and expiry.expiry_hours is not None:
            expires_at = (datetime.now() + timedelta(hours=expiry.expiry_hours)).isoformat()

        try:
            cursor = await self.db.execute(
                """INSERT INTO links
                (slug, url, title, created_at, expiry_type, expiry_hours, max_clicks, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    slug, url, title, now, expiry.expiry_type,
                    expiry.expiry_hours, expiry.max_clicks, expires_at,
                ),
            )
            await self.db.commit()
            return {
                "id": cursor.lastrowid,
                "slug": slug,
                "url": url,
                "title": title,
                "created_at": now,
                "clicks": 0,
                "expiry_type": expiry.expiry_type,
                "expiry_hours": expiry.expiry_hours,
                "max_clicks": expiry.max_clicks,
                "expires_at": expires_at,
            }
        except aiosqlite.IntegrityError as exc:
            raise ConflictError(f"Slug '{slug}' already exists") from exc

    async def get_link_by_slug(self, slug: str) -> dict[str, Any]:
        """Retrieve a link by its slug."""
        cursor = await self.db.execute(
            """SELECT id, slug, url, title, created_at, clicks,
                      expiry_type, expiry_hours, max_clicks, expires_at
               FROM links WHERE slug = ?""",
            (slug,),
        )
        row = await cursor.fetchone()
        if row is None:
            raise NotFoundError(f"Link '{slug}' not found")
        return {
            "id": row[0],
            "slug": row[1],
            "url": row[2],
            "title": row[3],
            "created_at": row[4],
            "clicks": row[5],
            "expiry_type": row[6],
            "expiry_hours": row[7],
            "max_clicks": row[8],
            "expires_at": row[9],
            "is_expired": await self._is_link_expired(row[6], row[9], row[5], row[8]),
        }

    async def _is_link_expired(
        self,
        expiry_type: str,
        expires_at: str | None,
        clicks: int,
        max_clicks: int | None,
    ) -> bool:
        """Check if a link is expired based on its expiry type."""
        if expiry_type == "permanent":
            return False
        if expiry_type == "time" and expires_at is not None:
            return datetime.now() > datetime.fromisoformat(expires_at)
        if expiry_type == "clicks" and max_clicks is not None:
            return clicks >= max_clicks
        return False

    async def increment_clicks(self, link_id: int) -> None:
        """Increment click counter for a link."""
        await self.db.execute(
            "UPDATE links SET clicks = clicks + 1 WHERE id = ?",
            (link_id,),
        )
        await self.db.commit()

    async def record_click(  # noqa: PLR0913
        self,
        link_id: int,
        ip: str,
        user_agent: str,
        referer: str,
        country: str,
        device: str,
        browser: str,
        os: str,
    ) -> None:
        """Record analytics for a click."""
        now = datetime.now().isoformat()
        await self.db.execute(
            """INSERT INTO clicks
            (link_id, ip, user_agent, referer, country, device, browser, os, clicked_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (link_id, ip, user_agent, referer, country, device, browser, os, now),
        )
        await self.db.commit()

    async def get_links(
        self, offset: int = 0, limit: int = 50
    ) -> tuple[list[dict[str, Any]], int]:
        """List all shortened links with pagination."""
        count_cursor = await self.db.execute("SELECT COUNT(*) FROM links")
        total = (await count_cursor.fetchone())[0]

        cursor = await self.db.execute(
            """SELECT id, slug, url, title, created_at, clicks,
                      expiry_type, expiry_hours, max_clicks, expires_at
               FROM links
               ORDER BY created_at DESC
               LIMIT ? OFFSET ?""",
            (limit, offset),
        )
        rows = await cursor.fetchall()
        links = []
        for r in rows:
            is_expired = await self._is_link_expired(r[6], r[9], r[5], r[8])
            links.append({
                "id": r[0],
                "slug": r[1],
                "url": r[2],
                "title": r[3],
                "created_at": r[4],
                "clicks": r[5],
                "expiry_type": r[6],
                "expiry_hours": r[7],
                "max_clicks": r[8],
                "expires_at": r[9],
                "is_expired": is_expired,
            })
        return links, total

    async def get_clicks(
        self, link_id: int, offset: int = 0, limit: int = 50
    ) -> tuple[list[dict[str, Any]], int]:
        """Get click analytics for a link."""
        count_cursor = await self.db.execute(
            "SELECT COUNT(*) FROM clicks WHERE link_id = ?",
            (link_id,),
        )
        total = (await count_cursor.fetchone())[0]

        cursor = await self.db.execute(
            """SELECT id, ip, user_agent, referer, country, device, browser, os, clicked_at
               FROM clicks
               WHERE link_id = ?
               ORDER BY clicked_at DESC
               LIMIT ? OFFSET ?""",
            (link_id, limit, offset),
        )
        rows = await cursor.fetchall()
        clicks = [
            {
                "id": r[0],
                "ip": r[1],
                "user_agent": r[2],
                "referer": r[3],
                "country": r[4],
                "device": r[5],
                "browser": r[6],
                "os": r[7],
                "clicked_at": r[8],
            }
            for r in rows
        ]
        return clicks, total

    async def get_stats(self, link_id: int) -> dict[str, Any]:
        """Get aggregated stats for a link."""
        cursor = await self.db.execute(
            """SELECT browser, COUNT(*) as count
               FROM clicks WHERE link_id = ? GROUP BY browser ORDER BY count DESC""",
            (link_id,),
        )
        browsers = {r[0]: r[1] for r in await cursor.fetchall()}

        cursor = await self.db.execute(
            """SELECT os, COUNT(*) as count
               FROM clicks WHERE link_id = ? GROUP BY os ORDER BY count DESC""",
            (link_id,),
        )
        os_stats = {r[0]: r[1] for r in await cursor.fetchall()}

        cursor = await self.db.execute(
            """SELECT device, COUNT(*) as count
               FROM clicks WHERE link_id = ? GROUP BY device ORDER BY count DESC""",
            (link_id,),
        )
        devices = {r[0]: r[1] for r in await cursor.fetchall()}

        cursor = await self.db.execute(
            """SELECT country, COUNT(*) as count
               FROM clicks WHERE link_id = ? GROUP BY country ORDER BY count DESC""",
            (link_id,),
        )
        countries = {r[0]: r[1] for r in await cursor.fetchall()}

        return {
            "browsers": browsers,
            "os": os_stats,
            "devices": devices,
            "countries": countries,
        }

    async def delete_link(self, slug: str) -> None:
        """Delete a link and its clicks."""
        link = await self.get_link_by_slug(slug)
        await self.db.execute("DELETE FROM clicks WHERE link_id = ?", (link["id"],))
        await self.db.execute("DELETE FROM links WHERE id = ?", (link["id"],))
        await self.db.commit()

    async def cleanup_expired(self) -> int:
        """Delete links older than TTL."""
        cutoff = (datetime.now() - timedelta(days=self._ttl_days)).isoformat()
        cursor = await self.db.execute(
            "DELETE FROM links WHERE created_at < ?",
            (cutoff,),
        )
        await self.db.commit()
        deleted = cursor.rowcount
        if deleted > 0:
            logger.info("Cleaned up %d expired links", deleted)
        return deleted
