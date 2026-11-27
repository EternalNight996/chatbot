from __future__ import annotations

import argparse
import logging

from .api.app import create_app
from .config import Settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="ccp", description="Chatbot Control Plane")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--db", default=None)
    parser.add_argument("--no-mock", action="store_true", help="disable the demo event generator")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()

    settings = Settings.load(
        host=args.host,
        port=args.port,
        db_path=args.db,
        mock=False if args.no_mock else None,
    )
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )

    import uvicorn

    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=args.log_level,
    )


if __name__ == "__main__":
    main()
