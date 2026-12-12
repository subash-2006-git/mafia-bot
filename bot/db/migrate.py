"""Apply db/migrations/*.sql once each: python -m bot.db.migrate"""

import asyncio
import os
import sys
from pathlib import Path

import asyncpg
from dotenv import load_dotenv

from bot.db.pool import create_pool

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"


async def migrate(pool: asyncpg.Pool) -> list[str]:
    """Run pending migrations in one transaction and return their names."""
    applied = []
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(727001)")  # one runner at a time
        await conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations ("
                           "name text PRIMARY KEY, "
                           "applied_at timestamptz NOT NULL DEFAULT now())")
        done = {row["name"] for row in await conn.fetch("SELECT name FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name not in done:
                await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute("INSERT INTO schema_migrations (name) VALUES ($1)", path.name)
                applied.append(path.name)
    return applied


async def _main() -> None:
    load_dotenv(ROOT / ".env")
    dsn = os.environ.get("DATABASE_URL_UNPOOLED") or os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is not set in .env.")
    pool = await create_pool(dsn)
    try:
        applied = await migrate(pool)
    finally:
        await pool.close()
    print("Applied: " + ", ".join(applied) if applied else "Database is up to date.")


if __name__ == "__main__":
    asyncio.run(_main())
