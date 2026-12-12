"""Settings read from the environment (.env)."""

import os
from dataclasses import dataclass, field
from typing import Mapping


class ConfigError(Exception):
    """A required setting is missing or invalid."""


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)  # keep the token out of logs
    dev_guild_id: int | None = None
    database_url: str | None = field(default=None, repr=False)
    port: int | None = None  # set by web hosts such as Render


def load_config(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env

    token = env.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise ConfigError("DISCORD_TOKEN is not set. Copy .env.example to .env and fill it in.")

    raw_guild = env.get("DEV_GUILD_ID", "").strip()
    if raw_guild and not (raw_guild.isascii() and raw_guild.isdigit()):
        raise ConfigError("DEV_GUILD_ID must be a numeric server ID.")

    raw_port = env.get("PORT", "").strip()
    if raw_port and not (raw_port.isascii() and raw_port.isdigit() and int(raw_port) <= 65535):
        raise ConfigError("PORT must be a port number.")

    return Config(token=token, dev_guild_id=int(raw_guild) if raw_guild else None,
                  database_url=env.get("DATABASE_URL", "").strip() or None,
                  port=int(raw_port) if raw_port else None)
