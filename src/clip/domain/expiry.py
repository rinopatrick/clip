"""Internal value object for optional link expiry settings."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LinkExpiry:
    """Settings carried together from link creation to storage."""

    expiry_type: str = "permanent"
    expiry_hours: int | None = None
    max_clicks: int | None = None
