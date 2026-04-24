"""Unit tests for clip service."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import pytest_asyncio

from clip.services.clip_service import ClipService, generate_slug, parse_user_agent

if TYPE_CHECKING:
    from clip.adapters.database import Database


@pytest_asyncio.fixture
async def svc(db: Database) -> ClipService:
    """Create a ClipService with test database."""
    return ClipService(db, base_url="http://localhost:8080")


def test_generate_slug() -> None:
    """Slug generation produces alphanumeric strings."""
    slug = generate_slug()
    assert len(slug) == 6
    assert slug.isalnum()


def test_generate_slug_unique() -> None:
    """Consecutive slugs are unique."""
    slugs = {generate_slug() for _ in range(100)}
    assert len(slugs) == 100


def test_parse_user_agent() -> None:
    """User agent parsing extracts device/browser/os."""
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
    parsed = parse_user_agent(ua)
    assert "Chrome" in parsed["browser"]
    assert "Windows" in parsed["os"]


@pytest.mark.asyncio
async def test_create_link(svc: ClipService) -> None:
    """Creating a link returns valid data."""
    result = await svc.create_link(url="https://example.com")
    assert result["slug"]
    assert result["url"] == "https://example.com"
    assert result["clicks"] == 0


@pytest.mark.asyncio
async def test_create_link_with_custom_slug(svc: ClipService) -> None:
    """Creating a link with custom slug works."""
    result = await svc.create_link(url="https://example.com", slug="custom")
    assert result["slug"] == "custom"


@pytest.mark.asyncio
async def test_get_link(svc: ClipService) -> None:
    """Getting a link by slug returns its data."""
    created = await svc.create_link(url="https://example.com", slug="test")
    link = await svc.get_link("test")
    assert link["id"] == created["id"]
    assert link["url"] == "https://example.com"


@pytest.mark.asyncio
async def test_record_click(svc: ClipService) -> None:
    """Recording a click increments counter."""
    created = await svc.create_link(url="https://example.com", slug="clicktest")
    await svc.record_click(
        link_id=created["id"],
        ip="127.0.0.1",
        user_agent="Mozilla/5.0 Chrome/120.0",
        referer="https://google.com",
    )
    link = await svc.get_link("clicktest")
    assert link["clicks"] == 1
