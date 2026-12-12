"""python -m dashboard [--port 8080]"""

import argparse
import sys
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv

from bot.config import ConfigError, load_config
from bot.db.pool import create_pool
from bot.db.repo import Repository
from dashboard.app import create_app
from dashboard.channels import ChannelManager
from dashboard.discord_api import Directory

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
HOST = "127.0.0.1"  # never reachable from another machine: there is no sign-in


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m dashboard")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)

    load_dotenv(ENV_FILE)
    try:
        config = load_config()
    except ConfigError as error:
        sys.exit(f"Configuration error: {error}")
    if not config.database_url:
        sys.exit("DATABASE_URL is not set in .env, so there is nothing to edit.")

    async def build() -> web.Application:
        pool = await create_pool(config.database_url)
        directory = Directory(config.token)
        channels = ChannelManager(config.token)
        app = create_app(Repository(pool), directory, channels, args.port)

        async def close(_app):
            await directory.close()
            await channels.close()
            await pool.close()

        app.on_cleanup.append(close)
        return app

    print(f"Mafia dashboard: http://{HOST}:{args.port}  (Ctrl+C to stop)")
    web.run_app(build(), host=HOST, port=args.port, print=None)


if __name__ == "__main__":
    main()
