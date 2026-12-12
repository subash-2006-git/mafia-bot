"""Connection pool creation."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg


def clean_dsn(dsn: str) -> str:
    """Drop channel_binding, which asyncpg would send to the server as a setting."""
    parts = urlsplit(dsn)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "channel_binding"]
    return urlunsplit(parts._replace(query=urlencode(query)))


async def create_pool(dsn: str, **kwargs) -> asyncpg.Pool:
    options = {
        "min_size": 0,  # connect on first use, so startup never waits on the database
        "max_size": 5,
        "timeout": 15,  # Neon may need a few seconds to wake up
        "command_timeout": 15,
        "statement_cache_size": 0,  # required by Neon's pooled endpoint
    }
    return await asyncpg.create_pool(clean_dsn(dsn), **(options | kwargs))
