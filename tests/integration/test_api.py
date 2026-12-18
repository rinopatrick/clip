"""Integration tests for Clip API."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from clip.api.routes import STATIC_DIR, app, db as app_db


@pytest_asyncio.fixture(autouse=True)
async def setup_db() -> None:
    """Use in-memory database for integration tests."""
    # Reconfigure with in-memory DB
    app_db._db_path = ":memory:"
    app_db._db = None
    await app_db.connect()
    # Clean up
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
    assert data["expiry_type"] == "permanent"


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
async def test_create_link_with_time_expiry(client: AsyncClient) -> None:
    """Creating a link with time expiry sets fields correctly."""
    resp = await client.post("/api/links", json={
        "url": "https://example.com",
        "slug": "timeexp",
        "expiry_type": "time",
        "expiry_hours": 24,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["expiry_type"] == "time"
    assert data["expiry_hours"] == 24
    duration = datetime.fromisoformat(data["expires_at"]) - datetime.fromisoformat(
        data["created_at"]
    )
    assert duration.total_seconds() == pytest.approx(24 * 3600, abs=1)


@pytest.mark.asyncio
async def test_create_link_with_click_expiry(client: AsyncClient) -> None:
    """Creating a link with click expiry sets fields correctly."""
    resp = await client.post("/api/links", json={
        "url": "https://example.com",
        "slug": "clickexp",
        "expiry_type": "clicks",
        "max_clicks": 10,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["expiry_type"] == "clicks"
    assert data["max_clicks"] == 10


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
async def test_expired_time_link_returns_410(client: AsyncClient) -> None:
    """Expired time-based link returns 410 Gone."""
    create_resp = await client.post("/api/links", json={
        "url": "https://example.com",
        "slug": "expired",
        "expiry_type": "time",
        "expiry_hours": 1,
    })
    assert create_resp.status_code == 200

    # Backdate the expiry
    old_time = (datetime.now() - timedelta(hours=2)).isoformat()
    await app_db.db.execute(
        "UPDATE links SET expires_at = ? WHERE slug = ?",
        (old_time, "expired"),
    )
    await app_db.db.commit()

    resp = await client.get("/expired")
    assert resp.status_code == 410


@pytest.mark.asyncio
async def test_expired_click_link_returns_410(client: AsyncClient) -> None:
    """Click-exhausted link returns 410 Gone."""
    create_resp = await client.post("/api/links", json={
        "url": "https://example.com",
        "slug": "clickgone",
        "expiry_type": "clicks",
        "max_clicks": 1,
    })
    assert create_resp.status_code == 200
    link_id = create_resp.json()["id"]

    # Set clicks to max
    await app_db.db.execute(
        "UPDATE links SET clicks = 1 WHERE id = ?",
        (link_id,),
    )
    await app_db.db.commit()

    resp = await client.get("/clickgone")
    assert resp.status_code == 410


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
async def test_get_qr_code(client: AsyncClient) -> None:
    """QR code endpoint returns QR image URL."""
    await client.post("/api/links", json={"url": "https://example.com", "slug": "qrtest"})

    resp = await client.get("/api/links/qrtest/qr")
    assert resp.status_code == 200
    data = resp.json()
    assert "qr_url" in data
    assert "chart.googleapis.com" in data["qr_url"]
    assert data["slug"] == "qrtest"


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



@pytest.mark.asyncio
async def test_click_limit_allows_exact_number_of_redirects(client: AsyncClient) -> None:
    created = await client.post(
        "/api/links",
        json={
            "url": "https://example.com/target",
            "slug": "twoclicks",
            "expiry_type": "clicks",
            "max_clicks": 2,
        },
    )
    assert created.status_code == 200

    for _ in range(2):
        response = await client.get("/twoclicks", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"] == "https://example.com/target"

    assert (await client.get("/twoclicks", follow_redirects=False)).status_code == 410
    links = (await client.get("/api/links")).json()["links"]
    assert links[0]["clicks"] == 2
    assert links[0]["is_expired"] is True


@pytest.mark.asyncio
async def test_homepage_javascript_is_served_as_a_static_asset(client: AsyncClient) -> None:
    home = await client.get("/")
    assert home.status_code == 200
    assert '<script src="/app.js">' in home.text

    script = await client.get("/app.js")
    assert script.status_code == 200
    assert script.headers["content-type"].split(";")[0] in {
        "text/javascript",
        "application/javascript",
    }
    assert script.content == (STATIC_DIR / "app.js").read_bytes()


@pytest.mark.asyncio
async def test_asset_route_does_not_shadow_short_links_or_reserved_api(
    client: AsyncClient,
) -> None:
    create = await client.post(
        "/api/links", json={"url": "https://example.com", "slug": "app-js"}
    )
    assert create.status_code == 200

    link = await client.get("/app-js", follow_redirects=False)
    assert link.status_code == 302
    assert link.headers["location"] == "https://example.com/"
    assert (await client.get("/api/links/app-js")).json()["clicks"] == 1
    assert (await client.get("/health")).json() == {"status": "healthy"}

    openapi = await client.get("/openapi.json")
    assert openapi.status_code == 200
    assert "/api/links" in openapi.json()["paths"]
    assert "/app.js" not in openapi.json()["paths"]
