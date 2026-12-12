"""The HTML. Everything that came from Discord or the database is escaped."""

from html import escape

from bot.db.repo import GameRecord, LeaderboardEntry, Settings
from bot.engine import BANDS, DEFAULT_ROLE_BANDS, MafiaRule, TieRule
from bot.services.layout import KINDS, Layout
from bot.views.theme import MOMENTS
from dashboard.forms import NUMBERS

TIE_TEXT = {TieRule.NO_ELIMINATION: "Nobody is eliminated", TieRule.REVOTE: "One more vote"}
MAFIA_TEXT = {MafiaRule.MAJORITY: "Most picked dies; a tie kills nobody",
              MafiaRule.UNANIMOUS: "All who choose must agree"}

STYLE = """
:root{--bg:#0f0d1a;--card:#1a1730;--line:#2e2950;--text:#ece9f7;--dim:#9d97bd;
      --accent:#8b5cf6;--red:#dc2626;--green:#10b981}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}
main,header{max-width:860px;margin:0 auto;padding:0 20px}
header{padding-top:28px}h1{margin:0;font-size:26px}h2{margin:0 0 14px;font-size:17px}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}
nav a{color:var(--dim);text-decoration:none;padding:6px 14px;border:1px solid var(--line);
      border-radius:999px}
nav a.on{color:#fff;background:var(--accent);border-color:var(--accent)}
section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;
        margin-bottom:16px}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
label{display:block;font-weight:600}small{display:block;color:var(--dim);font-weight:400}
input[type=number],select{width:100%;margin-top:6px;padding:8px 10px;background:var(--bg);
  color:var(--text);border:1px solid var(--line);border-radius:8px;font:inherit}
.check{display:flex;gap:10px;align-items:flex-start;margin-top:14px}
.check input{margin-top:4px;accent-color:var(--accent)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px;
  border-bottom:1px solid var(--line)}th{color:var(--dim);font-weight:600}
td input[type=number]{margin:0;max-width:100px}
button{font:inherit;font-weight:700;border:0;border-radius:10px;padding:11px 22px;cursor:pointer;
  background:var(--accent);color:#fff}
button.danger{background:var(--red)}input[type=text]{width:100%;margin-top:6px;padding:8px 10px;
  background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;font:inherit}
figure{margin:0}figure img{width:100%;border-radius:10px;display:block;margin:8px 0}
figure input[type=file]{width:100%;color:var(--dim);margin-bottom:8px}
figure button{padding:7px 14px}
button.plain{background:transparent;border:1px solid var(--line);color:var(--dim)}
.actions{display:flex;gap:12px;margin-bottom:40px}
.note{padding:12px 16px;border-radius:10px;border:1px solid var(--line);margin-bottom:16px}
.good{border-color:var(--green)}.bad{border-color:var(--red)}
"""


def layout(guilds: dict[int, str], guild_id: int | None, tab: str, body: str) -> str:
    servers = "".join(
        f'<a class="{"on" if g == guild_id else ""}" href="/g/{g}/{tab}">{escape(name)}</a>'
        for g, name in guilds.items())
    tabs = "" if guild_id is None else "".join(
        f'<a class="{"on" if key == tab else ""}" href="/g/{guild_id}/{key}">{label}</a>'
        for key, label in (("settings", "⚙️ Settings"), ("channels", "📺 Channels"),
                           ("artwork", "🖼️ Artwork"), ("stats", "📊 Stats")))
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>Mafia Dashboard</title><style>{STYLE}</style></head><body>"
            f"<header><h1>🎭 Mafia Dashboard</h1><nav>{servers}</nav><nav>{tabs}</nav></header>"
            f"<main>{body}</main></body></html>")


def note(text: str, kind: str = "") -> str:
    return f'<div class="note {kind}">{escape(text)}</div>'


def _select(name: str, label: str, texts: dict, current) -> str:
    options = "".join(
        f'<option value="{rule.value}"{" selected" if rule is current else ""}>{text}</option>'
        for rule, text in texts.items())
    return f'<label>{label}<select name="{name}">{options}</select></label>'


def _check(name: str, label: str, hint: str, on: bool) -> str:
    return (f'<label class="check"><input type="checkbox" name="{name}"'
            f'{" checked" if on else ""}><span>{label}<small>{hint}</small></span></label>')


def settings_form(settings: Settings, token: str) -> str:
    timers = "".join(
        f'<label>{label}<small>{hint} ({low} to {high}s)</small>'
        f'<input type="number" name="{name}" min="{low}" max="{high}" required '
        f'value="{getattr(settings, name)}"></label>'
        for name, (label, low, high, hint) in NUMBERS.items())
    rows = "".join(
        f"<tr><td>{low} to {high} players</td>" + "".join(
            f'<td><input type="number" name="role_{row}_{column}" min="0" max="9" required '
            f'aria-label="{title}, {low} to {high} players" value="{count}"></td>'
            for column, (title, count) in enumerate(zip(("Mafia", "Doctors", "Detectives"), counts)))
        + "</tr>"
        for row, ((low, high), counts) in enumerate(
            zip(BANDS, settings.role_bands or DEFAULT_ROLE_BANDS)))
    return (
        f'<form method="post"><input type="hidden" name="token" value="{token}">'
        f'<section><h2>⏳ Timers (seconds)</h2><div class="grid">{timers}</div></section>'
        "<section><h2>🎭 Roles</h2><table><tr><th>Game size</th><th>🔪 Mafia</th>"
        "<th>💉 Doctors</th><th>🔍 Detectives</th></tr>" + rows + "</table>"
        "<small>Everyone else is a Civilian.</small></section>"
        '<section><h2>⚖️ Rules</h2><div class="grid">'
        + _select("tie_rule", "Tied day vote", TIE_TEXT, settings.tie_rule)
        + _select("mafia_rule", "Mafia kill", MAFIA_TEXT, settings.mafia_rule)
        + "</div>"
        + _check("reveal_roles", "Reveal roles", "Show everyone a dead player's role.",
                 settings.reveal_roles)
        + _check("voice", "Voice muting", "Mute players when the host is in a voice channel.",
                 settings.voice)
        + '</section><div class="actions"><button name="action" value="save">Save</button>'
        '<button class="plain" name="action" value="reset" formnovalidate>'
        "Reset to defaults</button></div></form>")


def stats(leaders: list[LeaderboardEntry], games: list[GameRecord],
          names: dict[int, str]) -> str:
    board = "".join(
        f"<tr><td>{place}</td><td>{escape(names.get(e.user_id, str(e.user_id)))}</td>"
        f"<td>{e.wins}</td><td>{e.games}</td><td>{round(100 * e.wins / e.games)}%</td></tr>"
        for place, e in enumerate(leaders, 1))
    history = "".join(
        f"<tr><td>#{g.id}</td><td>{g.started_at:%d %b %Y, %H:%M} UTC</td><td>{g.players}</td>"
        f"<td>{escape(g.winner.title() + ' won' if g.winner else g.status.title())}</td></tr>"
        for g in games)
    return (
        "<section><h2>🏆 Leaderboard</h2>"
        + (f"<table><tr><th>#</th><th>Player</th><th>Wins</th><th>Games</th><th>Win rate</th>"
           f"</tr>{board}</table>" if board else "<small>No finished games yet.</small>")
        + "</section><section><h2>🗂️ Recent games</h2>"
        + (f"<table><tr><th>Game</th><th>Started</th><th>Players</th><th>Result</th></tr>"
           f"{history}</table>" if history else "<small>No games yet.</small>")
        + "<small>Games with test players are not recorded.</small></section>")


CHANNEL_LABELS = {"play": "Play category", "lobby": "Lobby channel",
                  "voice": "Voice channel", "archive": "Archive category"}


def _form(token: str, body: str) -> str:
    return f'<form method="post"><input type="hidden" name="token" value="{token}">{body}</form>'


def _button(action: str, label: str, kind: str = "") -> str:
    return f'<button class="{kind}" name="action" value="{action}">{label}</button>'


def channels_page(channels: list, current: Layout, old_games: list, token: str) -> str:
    picks, names = "", ""
    for key, (kind, default) in KINDS.items():
        chosen = getattr(current, key)
        options = "".join(
            f'<option value="{c.id}"{" selected" if chosen and c.id == chosen.id else ""}>'
            f"{escape(c.name)}</option>" for c in channels if isinstance(c, kind))
        blank = "" if chosen else '<option value="" selected>Not set</option>'
        picks += (f"<label>{CHANNEL_LABELS[key]}<select name=\"{key}\">{blank}{options}"
                  "</select></label>")
        if chosen:
            names += (f"<label>{CHANNEL_LABELS[key]}<input type=\"text\" name=\"name_{key}\" "
                      f'maxlength="100" value="{escape(chosen.name)}"></label>')
    games = "".join(
        f'<label class="check"><input type="checkbox" name="game_{c.id}">'
        f"<span>#{escape(c.name)}</span></label>" for c in old_games)
    body = (
        "<section><h2>🛠️ Set up</h2><small>Creates whatever is missing and moves finished "
        "games to the archive. Nothing is deleted.</small><br>"
        + _form(token, _button("setup", "Set up channels")) + "</section>"
        + "<section><h2>📌 Which to use</h2>"
        + _form(token, f'<div class="grid">{picks}</div><br>' + _button("choose", "Use these"))
        + "</section>")
    if names:
        body += ("<section><h2>✏️ Names</h2>"
                 + _form(token, f'<div class="grid">{names}</div><br>'
                         + _button("rename", "Rename"))
                 + "</section>")
    body += "<section><h2>🗑️ Old games</h2>"
    body += (_form(token, games + "<br>" + _button("delete", "Delete ticked…", "danger"))
             if games else "<small>No archived games.</small>")
    return body + "</section>"


def confirm_delete(guild_id: int, chosen: list, token: str) -> str:
    listed = "".join(f"<li>#{escape(c.name)}</li>" for c in chosen)
    hidden = "".join(f'<input type="hidden" name="game_{c.id}" value="on">' for c in chosen)
    return (f"<section><h2>Delete {len(chosen)} channel(s) permanently?</h2><ul>{listed}</ul>"
            "<p>Their messages are lost. This cannot be undone.</p>"
            + _form(token, hidden + _button("delete_confirmed", "Delete permanently", "danger"))
            + f'<p><a style="color:var(--dim)" href="/g/{guild_id}/channels">Cancel</a></p>'
            "</section>")


ART_LABELS = {
    "lobby": "Lobby", "night": "Night", "day": "Day", "vote": "Voting",
    "morning_death": "Morning: a death", "morning_safe": "Morning: all safe",
    "eliminated": "Eliminated", "town_wins": "Town wins", "mafia_wins": "Mafia wins",
    "mafia": "Mafia role card", "doctor": "Doctor role card",
    "detective": "Detective role card", "civilian": "Civilian role card",
}


def artwork(guild_id: int, own: set[str], token: str) -> str:
    cards = "".join(
        f'<figure><form method="post" enctype="multipart/form-data">'
        f'<input type="hidden" name="token" value="{token}">'
        f'<input type="hidden" name="moment" value="{moment}">'
        f"<label>{ART_LABELS[moment]}<small>{'Your picture' if moment in own else 'Default'}"
        f'</small></label><img src="/g/{guild_id}/art/{moment}" alt="{ART_LABELS[moment]}">'
        f'<input type="file" name="file" accept=".gif,.png,.jpg,.jpeg,.webp">'
        '<button name="action" value="upload">Upload</button> '
        + ('<button class="plain" name="action" value="reset">Use default</button>'
           if moment in own else "")
        + "</form></figure>"
        for moment in MOMENTS)
    return ("<section><h2>🖼️ Artwork</h2><small>GIF, PNG, JPG or WEBP up to 4 MB; wide "
            "pictures look best. Only upload what you're allowed to use.</small><br>"
            f'<div class="grid">{cards}</div></section>')

