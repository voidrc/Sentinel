"""Command line interface."""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

import structlog

from sentinel.core.config import load_config
from sentinel.core.logging import configure_logging
from sentinel.storage.database import AsyncDatabase

logger = structlog.get_logger()


def main() -> int:
    parser = argparse.ArgumentParser(description="Sentinel investigation engine")
    sub = parser.add_subparsers(dest="command", required=True)

    _ = sub.add_parser("init-db", help="Create database tables")
    _ = sub.add_parser("migrate", help="Run Alembic migrations")
    boot = sub.add_parser("bootstrap-admin", help="Create the initial admin user")
    boot.add_argument("--username", help="Override ADMIN_USERNAME (default: admin)")
    boot.add_argument("--password", help="Override ADMIN_PASSWORD")
    pipe = sub.add_parser("pipeline", help="Run the stream pipeline")
    pipe.add_argument("--auto-stop", action="store_true", help="stop when the producer drains")
    api = sub.add_parser("api", help="Run the admin API server")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8090)

    args = parser.parse_args()

    config = load_config()
    configure_logging(config.logging)

    if args.command == "init-db":
        return asyncio.run(_init_db(config.database_url))
    if args.command == "migrate":
        return _migrate()
    if args.command == "bootstrap-admin":
        username = args.username if args.username is not None else config.admin_username or "admin"
        password = (
            args.password if args.password is not None else config.admin_password.get_secret_value()
        )
        return asyncio.run(_bootstrap_admin(config, username, password))
    if args.command == "pipeline":
        from sentinel.pipeline.runner import run_pipeline

        status = asyncio.run(run_pipeline(config, auto_stop_after_produce=args.auto_stop))
        print(status)
        return 0
    if args.command == "api":
        import uvicorn

        from sentinel.api.app import create_app
        from sentinel.pipeline.bus import build_bus

        bus = build_bus(config.pipeline.backend, config.pipeline.redis_url)
        app = create_app(config, bus=bus)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    return 1


async def _init_db(database_url: str) -> int:
    db = AsyncDatabase(database_url)
    await db.create_tables()
    logger.info("database_initialized")
    return 0


async def _bootstrap_admin(config: Any, username: str, password: str) -> int:
    from sentinel.auth.service import AuthError, bootstrap_admin

    db = AsyncDatabase(config.database_url)
    try:
        async with db.session() as session:
            try:
                user = await bootstrap_admin(session, username, password)
                await session.commit()
            except AuthError as exc:
                await session.rollback()
                logger.error("bootstrap_failed", error=str(exc))
                return 1
        if user is None:
            logger.info("admin_exists")
            return 0
        logger.info("admin_created", username=user.username)
        return 0
    finally:
        await db.engine.dispose()


def _migrate() -> int:
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    core_dir = Path(__file__).resolve().parents[3]  # services/core
    alembic_cfg = Config(str(core_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(core_dir / "alembic"))
    command.upgrade(alembic_cfg, "head")
    logger.info("migrations_applied")
    return 0


if __name__ == "__main__":
    sys.exit(main())
