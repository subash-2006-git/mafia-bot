import aiohttp
import pytest

from bot.client import MafiaBot
from bot.config import Config, ConfigError, load_config


def test_port_setting():
    assert load_config({"DISCORD_TOKEN": "x"}).port is None
    assert load_config({"DISCORD_TOKEN": "x", "PORT": "10000"}).port == 10000
    for bad in ("abc", "-1", "70000"):
        with pytest.raises(ConfigError, match="PORT"):
            load_config({"DISCORD_TOKEN": "x", "PORT": bad})


async def test_page_answers_and_closes():
    bot = MafiaBot(Config(token="x", port=0))  # 0 picks a free port
    await bot.setup_hook()
    port = bot.health.addresses[0][1]
    async with aiohttp.ClientSession() as session:
        async with session.get(f"http://127.0.0.1:{port}/") as response:
            assert (response.status, await response.text()) == (200, "ok")
    await bot.close()
    assert bot.health is None
