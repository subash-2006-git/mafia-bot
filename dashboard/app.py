"""Routes. There is no sign-in, so the server listens on this computer only, answers
only to its own local address, and accepts only forms it served itself."""

import secrets
from pathlib import Path

from aiohttp import web

from bot.db.repo import DatabaseUnavailable, Repository, Settings
from bot.services.layout import LayoutIds
from bot.services.narrator import LINES, default_clip
from bot.views import theme
from bot.views.theme import MOMENTS
from dashboard import forms, pages
from dashboard.channels import ChannelError

REPO = web.AppKey("repo", Repository)
DIRECTORY = web.AppKey("directory", object)
TOKEN = web.AppKey("token", str)
HOSTS = web.AppKey("hosts", set)
CHANNELS = web.AppKey("channels", object)
MAX_UPLOAD = 4 * 1024 * 1024  # the database's limit too
SCRIPT = Path(__file__).with_name("dashboard.js")

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
                               "img-src 'self'; media-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


@web.middleware
async def guard(request: web.Request, handler):
    # A website that points its own name at 127.0.0.1 still sends that name here.
    if request.host not in request.app[HOSTS]:
        raise web.HTTPForbidden(text="Open the dashboard by its local address.")
    try:
        response = await handler(request)
    except DatabaseUnavailable:
        response = _page({}, None, "settings", pages.note(
            "The database can't be reached. Nothing was changed. Try again in a moment.", "bad"))
    response.headers.update(HEADERS)
    return response


def _page(guilds, guild_id, tab, body) -> web.Response:
    return web.Response(text=pages.layout(guilds, guild_id, tab, body), content_type="text/html")


async def _guilds(app: web.Application) -> dict[int, str]:
    """The bot's servers; if Discord can't be asked, those the database knows."""
    return (await app[DIRECTORY].guilds()
            or {g: f"Server {g}" for g in await app[REPO].known_guilds()})


async def _guild(request: web.Request) -> tuple[dict[int, str], int]:
    guilds = await _guilds(request.app)
    guild_id = int(request.match_info["guild"])
    if guild_id not in guilds:
        raise web.HTTPNotFound(text="The bot isn't in that server.")
    return guilds, guild_id


async def index(request: web.Request) -> web.Response:
    guilds = await _guilds(request.app)
    if guilds:
        raise web.HTTPFound(f"/g/{next(iter(guilds))}/settings")
    return _page({}, None, "settings", pages.note("The bot isn't in any server yet."))


async def script(request: web.Request) -> web.Response:
    return web.Response(text=SCRIPT.read_text(encoding="utf-8"), content_type="text/javascript")


async def _settings_page(request: web.Request, message: str = "", kind: str = "",
                         typed=None) -> web.Response:
    guilds, guild_id = await _guild(request)
    repo = request.app[REPO]
    if await repo.needs_migration():
        return _page(guilds, guild_id, "settings", pages.note(
            "The database needs an update first: run  python -m bot.db.migrate", "bad"))
    settings = await repo.load_settings(guild_id)
    body = (pages.note(message, kind) if message else "") + pages.settings_form(
        settings, request.app[TOKEN], typed)
    return _page(guilds, guild_id, "settings", body)


async def _form(request: web.Request):
    """The submitted form, only if this dashboard served it."""
    data = await request.post()
    if not secrets.compare_digest(str(data.get("token", "")).encode(),
                                  request.app[TOKEN].encode()):
        raise web.HTTPForbidden(text="This page is out of date. Reload it and try again.")
    return data


async def show_settings(request: web.Request) -> web.Response:
    return await _settings_page(request)


async def save_settings(request: web.Request) -> web.Response:
    data = await _form(request)
    _, guild_id = await _guild(request)
    try:
        settings = Settings() if data.get("action") == "reset" else forms.parse(data)
    except ValueError as error:
        return await _settings_page(request, f"Not saved. {error}", "bad", typed=data)
    repo = request.app[REPO]
    if await repo.needs_migration():
        return await _settings_page(request)
    await repo.save_settings(guild_id, settings)
    return await _settings_page(request, "Saved. It applies from the next game.", "good")


async def show_stats(request: web.Request) -> web.Response:
    guilds, guild_id = await _guild(request)
    repo = request.app[REPO]
    leaders = await repo.leaderboard(guild_id)
    games = await repo.recent_games(guild_id)
    names = await request.app[DIRECTORY].names(guild_id, [e.user_id for e in leaders])
    summary = await repo.summary(guild_id)
    return _page(guilds, guild_id, "stats", pages.stats(leaders, games, names, summary))


async def _channels_page(request: web.Request, message: str = "",
                         kind: str = "") -> web.Response:
    guilds, guild_id = await _guild(request)
    repo = request.app[REPO]
    if await repo.needs_migration():
        return _page(guilds, guild_id, "channels", pages.note(
            "The database needs an update first: run  python -m bot.db.migrate", "bad"))
    body = pages.note(message, kind) if message else ""
    try:
        view = await request.app[CHANNELS].view(guild_id, await repo.load_layout(guild_id))
        body += pages.channels_page(*view, request.app[TOKEN])
    except ChannelError as error:
        body += pages.note(str(error), "bad")
    return _page(guilds, guild_id, "channels", body)


async def show_channels(request: web.Request) -> web.Response:
    return await _channels_page(request)


def _id(text) -> int | None:
    text = str(text or "")
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 20 else None


async def change_channels(request: web.Request) -> web.Response:
    data = await _form(request)
    guilds, guild_id = await _guild(request)
    repo, manager = request.app[REPO], request.app[CHANNELS]
    if await repo.needs_migration():
        return await _channels_page(request)
    ids = await repo.load_layout(guild_id)
    action = data.get("action")
    ticked = [n for key in data if key.startswith("game_") and (n := _id(key[5:]))]
    try:
        if action == "setup":
            current, done = await manager.set_up(guild_id, ids)
            await repo.save_layout(guild_id, current.ids())
            message = ". ".join(done) or "Everything was already in place"
        elif action == "choose":
            chosen = LayoutIds(*(_id(data.get(k)) for k in ("play", "lobby", "voice", "archive")))
            await repo.save_layout(guild_id, await manager.choose(guild_id, chosen))
            message = "Saved. It applies from the next game"
        elif action == "rename":
            names = {k: str(data.get(f"name_{k}", ""))
                     for k in ("play", "lobby", "voice", "archive")}
            changed, current = await manager.rename(guild_id, ids, names)
            await repo.save_layout(guild_id, current)  # so the new names are still found
            message = f"Renamed {changed} channel(s)"
        elif action in ("delete", "delete_confirmed"):
            if not ticked:
                return await _channels_page(request, "Tick the channels to delete first.", "bad")
            if action == "delete":  # only ask; nothing is touched yet
                _, _, old_games = await manager.view(guild_id, ids)
                chosen = [c for c in old_games if c.id in ticked]
                return _page(guilds, guild_id, "channels",
                             pages.confirm_delete(guild_id, chosen, request.app[TOKEN]))
            deleted, skipped = await manager.delete(guild_id, ids, ticked)
            message = f"Deleted {deleted} channel(s)" + (
                f"; {skipped} could not be deleted" if skipped else "")
        else:
            raise web.HTTPBadRequest(text="Unknown action.")
    except ChannelError as error:
        return await _channels_page(request, str(error), "bad")
    return await _channels_page(request, message + ".", "good")


def _picture_type(data: bytes) -> str | None:
    """The file type by its contents, never by the name the browser gave it."""
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


async def _artwork_page(request: web.Request, message: str = "", kind: str = "") -> web.Response:
    guilds, guild_id = await _guild(request)
    repo = request.app[REPO]
    if await repo.needs_migration():
        return _page(guilds, guild_id, "artwork", pages.note(
            "The database needs an update first: run  python -m bot.db.migrate", "bad"))
    body = (pages.note(message, kind) if message else "") + pages.artwork(
        guild_id, await repo.art_moments(guild_id), request.app[TOKEN])
    return _page(guilds, guild_id, "artwork", body)


async def show_artwork(request: web.Request) -> web.Response:
    return await _artwork_page(request)


async def change_artwork(request: web.Request) -> web.Response:
    data = await _form(request)
    _, guild_id = await _guild(request)
    repo = request.app[REPO]
    moment = data.get("moment")
    if moment not in MOMENTS:
        raise web.HTTPBadRequest(text="Unknown picture.")
    if await repo.needs_migration():
        return await _artwork_page(request)
    if data.get("action") == "reset":
        await repo.delete_art(guild_id, moment)
        return await _artwork_page(request, "Back to the default picture.", "good")
    upload = data.get("file")
    if not isinstance(upload, web.FileField):
        return await _artwork_page(request, "Choose a file first.", "bad")
    contents = upload.file.read(MAX_UPLOAD + 1)
    extension = _picture_type(contents)
    if len(contents) > MAX_UPLOAD:
        return await _artwork_page(request, "Not saved. The file is over 4 MB.", "bad")
    if extension is None:
        return await _artwork_page(
            request, "Not saved. Use a GIF, PNG, JPG or WEBP picture.", "bad")
    await repo.save_art(guild_id, moment, f"{moment}.{extension}", contents)
    return await _artwork_page(request, "Saved. It applies from the next game.", "good")


async def picture(request: web.Request) -> web.Response:
    """The picture in use, for the previews."""
    _, guild_id = await _guild(request)
    moment = request.match_info["moment"]
    if moment not in MOMENTS:
        raise web.HTTPNotFound()
    own = (await request.app[REPO].load_art(guild_id)).get(moment)
    if own is None:
        path = theme.art_path(moment)
        if path is None:
            raise web.HTTPNotFound()
        own = path.name, path.read_bytes()
    name, contents = own
    kind = name.rpartition(".")[2].replace("jpg", "jpeg")
    return web.Response(body=contents, content_type=f"image/{kind}")


def _sound_type(data: bytes) -> str | None:
    """The file type by its contents, as for pictures."""
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data.startswith(b"OggS"):
        return "ogg"
    if data[4:8] == b"ftyp":
        return "m4a"
    return None


SOUND_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4"}


async def _voice_page(request: web.Request, message: str = "", kind: str = "") -> web.Response:
    guilds, guild_id = await _guild(request)
    repo = request.app[REPO]
    if await repo.needs_migration():
        return _page(guilds, guild_id, "voice", pages.note(
            "The database needs an update first: run  python -m bot.db.migrate", "bad"))
    body = (pages.note(message, kind) if message else "") + pages.voice(
        guild_id, await repo.voice_moments(guild_id), request.app[TOKEN])
    return _page(guilds, guild_id, "voice", body)


async def show_voice(request: web.Request) -> web.Response:
    return await _voice_page(request)


async def change_voice(request: web.Request) -> web.Response:
    data = await _form(request)
    _, guild_id = await _guild(request)
    repo = request.app[REPO]
    moment = data.get("moment")
    if moment not in LINES:
        raise web.HTTPBadRequest(text="Unknown clip.")
    if await repo.needs_migration():
        return await _voice_page(request)
    if data.get("action") == "reset":
        await repo.delete_voice(guild_id, moment)
        return await _voice_page(request, "Back to the default clip.", "good")
    upload = data.get("file")
    if not isinstance(upload, web.FileField):
        return await _voice_page(request, "Choose a file first.", "bad")
    contents = upload.file.read(MAX_UPLOAD + 1)
    extension = _sound_type(contents)
    if len(contents) > MAX_UPLOAD:
        return await _voice_page(request, "Not saved. The file is over 4 MB.", "bad")
    if extension is None:
        return await _voice_page(request, "Not saved. Use an MP3, WAV, OGG or M4A file.", "bad")
    await repo.save_voice(guild_id, moment, f"{moment}.{extension}", contents)
    return await _voice_page(
        request, f"Saved for {LINES[moment][0]}. It applies from the next game.", "good")


async def clip(request: web.Request) -> web.Response:
    """The clip in use, for listening on the Voice page."""
    _, guild_id = await _guild(request)
    moment = request.match_info["moment"]
    if moment not in LINES:
        raise web.HTTPNotFound()
    own = (await request.app[REPO].load_voice(guild_id)).get(moment)
    if own is None:
        path = default_clip(moment)
        if path is None:
            raise web.HTTPNotFound()
        own = path.name, path.read_bytes()
    name, contents = own
    return web.Response(body=contents, content_type=SOUND_MIME[name.rpartition(".")[2]])


def create_app(repo: Repository, directory, channels, port: int) -> web.Application:
    app = web.Application(middlewares=[guard], client_max_size=MAX_UPLOAD + 64 * 1024)
    app[REPO], app[DIRECTORY], app[CHANNELS] = repo, directory, channels
    app[TOKEN] = secrets.token_urlsafe(32)
    app[HOSTS] = {f"127.0.0.1:{port}", f"localhost:{port}"}
    app.router.add_get("/", index)
    app.router.add_get("/static/dashboard.js", script)
    app.router.add_get(r"/g/{guild:\d{1,20}}/settings", show_settings)
    app.router.add_post(r"/g/{guild:\d{1,20}}/settings", save_settings)
    app.router.add_get(r"/g/{guild:\d{1,20}}/stats", show_stats)
    app.router.add_get(r"/g/{guild:\d{1,20}}/artwork", show_artwork)
    app.router.add_post(r"/g/{guild:\d{1,20}}/artwork", change_artwork)
    app.router.add_get(r"/g/{guild:\d{1,20}}/art/{moment:[a-z_]+}", picture)
    app.router.add_get(r"/g/{guild:\d{1,20}}/voice", show_voice)
    app.router.add_post(r"/g/{guild:\d{1,20}}/voice", change_voice)
    app.router.add_get(r"/g/{guild:\d{1,20}}/clip/{moment:[a-z_]+}", clip)
    app.router.add_get(r"/g/{guild:\d{1,20}}/channels", show_channels)
    app.router.add_post(r"/g/{guild:\d{1,20}}/channels", change_channels)
    return app
