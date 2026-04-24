"""Entry point for running Clip via `python -m clip`."""

from __future__ import annotations

import uvicorn

from clip.config import Settings

settings = Settings()


def main() -> None:
    """Start the Clip server."""
    uvicorn.run(
        "clip.api.routes:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    main()
