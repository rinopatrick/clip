"""Domain models for Clip."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003

from pydantic import BaseModel, Field, HttpUrl


class LinkCreateRequest(BaseModel):
    """Request to create a shortened link."""

    url: HttpUrl = Field(description="Original URL to shorten")
    slug: str | None = Field(default=None, description="Optional custom slug")
    title: str | None = Field(default=None, description="Optional title")


class LinkResponse(BaseModel):
    """Response with shortened link data."""

    id: int = Field(description="Link ID")
    slug: str = Field(description="Short slug")
    url: str = Field(description="Original URL")
    short_url: str = Field(description="Full short URL")
    title: str | None = Field(default=None, description="Optional title")
    created_at: datetime = Field(description="Creation timestamp")
    clicks: int = Field(default=0, description="Total click count")


class ClickResponse(BaseModel):
    """A recorded click event."""

    id: int = Field(description="Click ID")
    ip: str = Field(default="", description="Visitor IP")
    user_agent: str = Field(default="", description="User agent string")
    referer: str = Field(default="", description="Referer header")
    country: str = Field(default="", description="Detected country")
    device: str = Field(default="", description="Device type")
    browser: str = Field(default="", description="Browser name")
    os: str = Field(default="", description="Operating system")
    clicked_at: datetime = Field(description="Click timestamp")


class StatsResponse(BaseModel):
    """Aggregated click statistics."""

    total_clicks: int = Field(default=0, description="Total click count")
    browsers: dict[str, int] = Field(default_factory=dict, description="Clicks by browser")
    os: dict[str, int] = Field(default_factory=dict, description="Clicks by OS")
    devices: dict[str, int] = Field(default_factory=dict, description="Clicks by device")
    countries: dict[str, int] = Field(default_factory=dict, description="Clicks by country")


class LinkListResponse(BaseModel):
    """Paginated list of links."""

    links: list[LinkResponse] = Field(default_factory=list)
    total: int = Field(default=0)
    offset: int = Field(default=0)
    limit: int = Field(default=50)


class ClickListResponse(BaseModel):
    """Paginated list of clicks."""

    clicks: list[ClickResponse] = Field(default_factory=list)
    total: int = Field(default=0)
    offset: int = Field(default=0)
    limit: int = Field(default=50)
