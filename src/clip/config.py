"""Application configuration using pydantic-settings."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    All variables use the ``CLIP_`` prefix.
    """

    model_config = SettingsConfigDict(
        env_prefix="CLIP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "0.0.0.0"  # noqa: S104
    port: int = 8080
    debug: bool = False
    database_url: str = "sqlite+aiosqlite:///./clip.db"
    base_url: str = "http://localhost:8080"
    request_ttl_days: int = 30
    cleanup_interval_seconds: int = 3600
    max_slug_length: int = 32

    @property
    def db_path(self) -> Path:
        """Extract filesystem path from the SQLite URL."""
        url = self.database_url
        if url.startswith("sqlite+aiosqlite:///./"):
            return Path(url.removeprefix("sqlite+aiosqlite:///./"))
        if url.startswith("sqlite:///"):
            return Path(url.removeprefix("sqlite:///"))
        if url == "sqlite+aiosqlite:///:memory:":
            return Path(":memory:")
        return Path(url)
