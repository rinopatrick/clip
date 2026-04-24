"""Shared test fixtures."""

from __future__ import annotations

import pytest_asyncio

from clip.adapters.database import Database
from clip.config import Settings


@pytest_asyncio.fixture
async def db() -> Database:
    """Create an in-memory database for testing."""
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:")
    database = Database(settings)
    await database.connect()
    yield database
    await database.close()
