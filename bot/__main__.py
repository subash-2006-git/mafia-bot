"""Entry point: python -m bot [--sync]"""

import argparse
import logging
import sys
from pathlib import Path

import discord
from dotenv import load_dotenv

from bot.client import MafiaBot
from bot.config import ConfigError, load_config

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m bot")
    parser.add_argument("--sync", action="store_true", help="sync slash commands globally")
    args = parser.parse_args(argv)

    load_dotenv(ENV_FILE)
    discord.utils.setup_logging()
    log = logging.getLogger("bot")

    try:
        config = load_config()
    except ConfigError as error:
        sys.exit(f"Configuration error: {error}")

    try:
        MafiaBot(config, sync_global=args.sync).run(config.token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord rejected the token. Reset it in the Developer Portal and update .env.")
        sys.exit(1)


if __name__ == "__main__":
    main()
