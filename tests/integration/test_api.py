"""Integration tests for Clip API."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from clip.api.routes import app, db as app_db


@pytest_asyncio.fixture(autouse=True)
async def setup_db() -> None:
    """Ensure the app database is connected and clean before each test."""
    if app_db._db is None:
        await app_db.connect()
    # Clean up tables for isolation
    await app_db.db.execute("DELETE FROM clicks")
    await app_db.db.execute("DELETE FROM links")
    await app_db.db.commit()
    yield
    await app_db.close()


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    """Create an async HTTP test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_health(client: AsyncClient) -> None:
    """Health endpoint returns healthy status."""
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


@pytest.mark.asyncio
async def test_create_link(client: AsyncClient) -> None:
    """Creating a link returns slug and short URL."""
    resp = await client.post("/api/links", json={"url": "https://example.com/very/long/path"})
    assert resp.status_code == 200
    data = resp.json()
    assert "slug" in data
    assert "short_url" in data
    assert data["url"] == "https://example.com/very/long/path"
    assert data["clicks"] == 0


@pytest.mark.asyncio
async def test_create_link_with_custom_slug(client: AsyncClient) -> None:
    """Creating a link with custom slug works."""
    resp = await client.post(
        "/api/links",
        json={"url": "https://example.com", "slug": "mylink"},
    )
    assert resp.status_code == 200
    assert resp.json()["slug"] == "mylink"


@pytest.mark.asyncio
async def test_create_link_duplicate_slug(client: AsyncClient) -> None:
    """Duplicate slug returns 409."""
    await client.post("/api/links", json={"url": "https://a.com", "slug": "dup"})
    resp = await client.post("/api/links", json={"url": "https://b.com", "slug": "dup"})
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_list_links(client: AsyncClient) -> None:
    """Listing links returns paginated results."""
    await client.post("/api/links", json={"url": "https://a.com"})
    await client.post("/api/links", json={"url": "https://b.com"})

    resp = await client.get("/api/links")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert len(data["links"]) == 2


@pytest.mark.asyncio
async def test_redirect_and_click_tracking(client: AsyncClient) -> None:
    """Redirect endpoint increments clicks and records analytics."""
    create_resp = await client.post("/api/links", json={"url": "https://target.com"})
    slug = create_resp.json()["slug"]

    # Follow redirects manually
    resp = await client.get(f"/{slug}", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == "https://target.com/"

    # Verify click was recorded
    link_resp = await client.get(f"/api/links/{slug}")
    assert link_resp.json()["clicks"] == 1


@pytest.mark.asyncio
async def test_get_clicks(client: AsyncClient) -> None:
    """Click analytics endpoint returns stats."""
    create_resp = await client.post("/api/links", json={"url": "https://example.com"})
    slug = create_resp.json()["slug"]

    await client.get(f"/{slug}", follow_redirects=False)

    resp = await client.get(f"/api/links/{slug}/clicks")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert "stats" in data


@pytest.mark.asyncio
async def test_delete_link(client: AsyncClient) -> None:
    """Deleting a link removes it."""
    create_resp = await client.post("/api/links", json={"url": "https://example.com"})
    slug = create_resp.json()["slug"]

    resp = await client.delete(f"/api/links/{slug}")
    assert resp.status_code == 200

    resp2 = await client.get(f"/api/links/{slug}")
    assert resp2.status_code == 404


@pytest.mark.asyncio
async def test_redirect_nonexistent(client: AsyncClient) -> None:
    """Redirecting a non-existent slug returns 404."""
    resp = await client.get("/nonexistent")
    assert resp.status_code == 404
