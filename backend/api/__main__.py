"""One-command launcher: py -3.11 -m backend.api"""

from __future__ import annotations

import uvicorn

from backend.api.settings import get_settings


def main() -> None:
    cfg = get_settings()
    uvicorn.run(
        "backend.api.main:app",
        host=cfg.host,
        port=cfg.port,
        reload=(cfg.mode == "dev"),
    )


if __name__ == "__main__":
    main()
