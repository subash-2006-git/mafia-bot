"""A tiny web page so hosts that expect a web service see the bot as alive."""

import logging

from aiohttp import web  # installed with discord.py

log = logging.getLogger(__name__)


async def _ok(request: web.Request) -> web.Response:
    return web.Response(text="ok")  # deliberately reveals nothing about the bot


async def start_health_server(port: int) -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", _ok)
    runner = web.AppRunner(app, access_log=None)  # pings would flood the log
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Health page listening on port %d", port)
    return runner
