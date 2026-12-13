"""The HTML. Everything that came from Discord or the database is escaped."""

import json
from html import escape
from math import ceil

from bot.db.repo import GameRecord, LeaderboardEntry, Settings, StatsSummary
from bot.engine import BANDS, DEFAULT_ROLE_BANDS, MafiaRule, SaveNotice, TieRule
from bot.engine.roles import MAX_SPECIALS
from bot.services.layout import KINDS, Layout
from bot.services.narrator import LINES, default_clip
from bot.views.theme import MOMENTS
from dashboard.forms import NUMBERS

TIE_TEXT = {TieRule.NO_ELIMINATION: "Nobody is eliminated", TieRule.REVOTE: "One more vote"}
SAVE_TEXT = {SaveNotice.NAMED: "Name the saved player",
             SaveNotice.UNNAMED: "Say someone was saved",
             SaveNotice.SILENT: "Say nothing"}
MAFIA_TEXT = {MafiaRule.MAJORITY: "Most picked dies; a tie kills nobody",
              MafiaRule.UNANIMOUS: "All who choose must agree"}

STYLE = """
:root{--bg:#0f0d1a;--side:#141126;--card:#1a1730;--line:#342e5c;--text:#ece9f7;--dim:#ada7cc;
      --accent:#7c3aed;--soft:#2a2350;--red:#dc2626;--green:#34d399}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 Inter,system-ui,sans-serif}
.app{min-height:100vh;display:flex;flex-wrap:wrap;align-items:stretch}
.side{flex:1 1 232px;max-width:100%;padding:24px 16px;background:var(--side);
  border-right:1px solid var(--line);display:flex;flex-direction:column;gap:8px}
.brand{font-size:20px;font-weight:700;padding:0 14px 12px}
.server{margin-bottom:12px;border:1px solid var(--line);border-radius:10px;background:var(--bg)}
.server summary{cursor:pointer;padding:11px 14px}
.server a{display:block;padding:9px 14px;color:var(--dim);text-decoration:none}
.server a.on{color:var(--text);font-weight:700}
nav{display:flex;flex-direction:column;gap:8px}
nav a{display:flex;align-items:center;gap:12px;min-height:44px;padding:0 14px;border-radius:10px;
  color:var(--dim);font-weight:600;text-decoration:none}
nav a:hover{background:var(--soft)}nav a.on{color:#fff;background:var(--accent)}
main{flex:999 1 640px;min-width:0;max-width:1100px;padding:32px}
h1{margin:0;font-size:30px;line-height:1.2}h2{margin:0 0 14px;font-size:18px}
.sub{color:var(--dim);margin:4px 0 20px}
section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;
        margin-bottom:20px}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}
label{display:block;font-weight:600}small{display:block;color:var(--dim);font-weight:400;font-size:12px}
input[type=number],input[type=text],select{width:100%;min-height:44px;margin-top:6px;padding:0 12px;
  background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:10px;font:inherit}
.check{display:flex;gap:10px;align-items:flex-start;margin-top:14px}
.check input{width:18px;height:18px;margin-top:2px;accent-color:var(--accent)}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:10px 8px;border-bottom:1px solid var(--line)}
th{color:var(--dim);font-weight:600;font-size:12px}tr:last-child td{border-bottom:0}
td input[type=number]{margin:0;width:80px}
.stepper{display:flex;align-items:center;gap:6px}
.stepper input[type=number]{width:56px;text-align:center;-moz-appearance:textfield}
.stepper input::-webkit-inner-spin-button{-webkit-appearance:none}
button{font:inherit;font-weight:700;border:0;border-radius:10px;min-height:44px;padding:0 22px;
  cursor:pointer;background:var(--accent);color:#fff}
.stepper button{width:44px;padding:0;font-size:20px;background:var(--bg);color:var(--text);
  border:1px solid var(--line)}
button.danger{background:var(--red)}
button.plain{background:transparent;border:1px solid var(--line);color:var(--dim)}
.presets{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:20px}
.presets button{flex:1 1 180px;min-height:64px;padding:10px 16px;text-align:left;
  background:var(--card);color:var(--text);border:1px solid var(--line)}
.presets button[aria-pressed=true]{border-color:var(--accent);box-shadow:inset 0 0 0 2px var(--accent)}
.estimate{background:var(--soft);border-radius:12px;padding:12px 16px;margin-bottom:20px}
.actions{position:sticky;bottom:0;display:flex;flex-wrap:wrap;align-items:center;gap:10px;
  justify-content:flex-end;background:var(--card);border:1px solid var(--line);border-radius:14px;
  padding:12px 16px}
.actions span{margin-right:auto;color:var(--dim);order:-2}.actions .plain{order:-1}
tr:last-child th{border-bottom:0}
@media(max-width:600px){main{padding:20px 16px}.actions{padding:8px 10px}
  .actions span{flex-basis:100%;font-size:12px}.actions button{flex:1;padding:0 8px}}
.tiles{display:flex;flex-wrap:wrap;gap:14px;margin-bottom:20px}
.tile{flex:1 1 180px;background:var(--card);border:1px solid var(--line);border-radius:14px;
  padding:16px 20px;color:var(--dim)}
.tile strong{display:block;font-size:30px;color:var(--text)}
.bar{display:flex;align-items:center;gap:12px;margin-top:10px}
.bar>span{width:90px}.bar>strong{width:44px;text-align:right}
.track{flex:1;height:12px;border-radius:999px;background:var(--soft);overflow:hidden}
.track i{display:block;height:100%;background:var(--accent)}
.avatar{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;
  margin-right:10px;border-radius:50%;background:var(--soft);font-size:12px}
figure audio{width:100%;margin:8px 0}figure form{display:flex;flex-direction:column;gap:6px}
.quote{color:var(--dim);margin:2px 0}
.clips{grid-template-columns:repeat(auto-fill,minmax(260px,1fr));margin-bottom:20px}.clips section{margin:0}
figure{margin:0}figure img{width:100%;border-radius:10px;display:block;margin:8px 0}
figure input[type=file]{width:100%;color:var(--dim);margin-bottom:8px}
.note{padding:12px 16px;border-radius:10px;border:1px solid var(--line);margin-bottom:16px}
.good{border-color:var(--green)}.bad{border-color:var(--red)}
"""


def _icon(shapes: str) -> str:
    return ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f"{shapes}</svg>")


# key: (name, what the page is for, icon)
TABS = {
    "settings": ("Settings", "Pick a preset, then fine-tune.", _icon(
        '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/>'
        '<circle cx="15" cy="12" r="2"/><circle cx="8" cy="18" r="2"/>')),
    "channels": ("Channels", "Where games are played and kept.",
                 _icon('<path d="M5 9h14M5 15h14M10 4 8 20M16 4l-2 16"/>')),
    "artwork": ("Artwork", "The picture on each card.", _icon(
        '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 17 5-5 4 4 3-3 6 6"/>')),
    "voice": ("Voice", "What the narrator says, moment by moment.", _icon(
        '<rect x="9" y="3" width="6" height="11" rx="3"/>'
        '<path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>')),
    "stats": ("Stats", "Results of finished games.", _icon('<path d="M5 20V11M12 20V4M19 20v-6"/>')),
}


def layout(guilds: dict[int, str], guild_id: int | None, tab: str, body: str) -> str:
    title, sub, _ = TABS[tab]
    side = ""
    if guild_id is not None:
        servers = "".join(
            f'<a class="{"on" if g == guild_id else ""}" href="/g/{g}/{tab}">{escape(name)}</a>'
            for g, name in guilds.items())
        tabs = "".join(
            f'<a class="{"on" if key == tab else ""}" href="/g/{guild_id}/{key}">{icon}{label}</a>'
            for key, (label, _, icon) in TABS.items())
        side = (f'<details class="server"><summary>{escape(guilds[guild_id])}</summary>'
                f"{servers}</details><nav>{tabs}</nav>")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{title} - Mafia Dashboard</title><style>{STYLE}</style>"
            f'<script src="/static/dashboard.js" defer></script></head><body><div class="app">'
            f'<div class="side"><div class="brand">🎭 Mafia Dashboard</div>{side}</div>'
            f'<main><h1>{title}</h1><div class="sub">{sub}</div>{body}</main></div></body></html>')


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


# name: (what it feels like, timers in the order of NUMBERS)
PRESETS = {
    "Quick": ("Short turns, fast votes", (10, 25, 60, 10, 30)),
    "Classic": ("The defaults", tuple(getattr(Settings(), name) for name in NUMBERS)),
    "Party": ("Time to argue", (20, 60, 180, 20, 90)),
}
ESTIMATE_PLAYERS = 10  # the round length shown is for a table this size


def _int(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) < 6 else None


def _round_minutes(timers: dict[str, int], turns: int) -> int:
    """The longest a round can last: every night turn and the whole day."""
    day = (timers["discussion_seconds"] + timers["vote_seconds"]
           + timers["extra_player_seconds"] * (ESTIMATE_PLAYERS - 5))
    return ceil((turns * timers["night_seconds"] + day) / 60)


def settings_form(settings: Settings, token: str, typed=None) -> str:
    """`typed` is a refused submission, shown again so that nothing has to be retyped."""
    def number(name: str, saved: int) -> str:
        return str(saved) if typed is None else str(typed.get(name, ""))

    def choice(name: str, rules: dict, saved):
        return saved if typed is None else next(
            (rule for rule in rules if rule.value == typed.get(name)), saved)

    def ticked(name: str, saved: bool) -> bool:
        return saved if typed is None else name in typed

    shown = {name: number(name, getattr(settings, name)) for name in NUMBERS}
    timers = "".join(
        f'<label>{label}<small>{hint} ({low} to {high}s)</small>'
        f'<input type="number" name="{name}" min="{low}" max="{high}" required '
        f'value="{escape(shown[name])}"></label>'
        for name, (label, low, high, hint) in NUMBERS.items())

    presets = "".join(
        f'<button type="button" aria-pressed='
        f'"{"true" if tuple(shown.values()) == tuple(map(str, values)) else "false"}" '
        f'data-preset="{escape(json.dumps(dict(zip(NUMBERS, values))))}">'
        f"{name}<small>{hint}</small></button>"
        for name, (hint, values) in PRESETS.items())

    rows, turns = "", 3
    for row, ((low, high), counts) in enumerate(
            zip(BANDS, settings.role_bands or DEFAULT_ROLE_BANDS)):
        cells, values = "", []
        for column, (title, count) in enumerate(zip(("Mafia", "Doctors", "Detectives"), counts)):
            name = f"role_{row}_{column}"
            text = number(name, count)
            values.append(_int(text))
            least, most = (1, (low - 1) // 2) if column == 0 else (0, MAX_SPECIALS)
            cells += (f'<td><input type="number" name="{name}" min="{least}" max="{most}" '
                      f'required aria-label="{title}, {low} to {high} players" '
                      f'value="{escape(text)}"></td>')
        left = None if None in values else low - sum(values)
        civilians = "-" if left is None or left < 0 else f"{left} at {low} players"
        rows += (f'<tr data-players="{low}"><th scope="row">{low} to {high}</th>{cells}'
                 f"<td data-civilians>{civilians}</td></tr>")
        if low <= ESTIMATE_PLAYERS <= high:
            turns = sum(1 for value in values if value != 0)

    seconds = {name: _int(text) for name, text in shown.items()}
    if None in seconds.values():
        seconds = {name: getattr(settings, name) for name in NUMBERS}

    return (
        f'<form method="post" data-settings><input type="hidden" name="token" value="{token}">'
        f'<div class="presets" data-presets hidden>{presets}</div>'
        f'<div class="estimate">A {ESTIMATE_PLAYERS}-player round takes '
        f"<strong data-estimate>up to {_round_minutes(seconds, turns)} minutes</strong>. "
        "Turns and votes end early when everyone has chosen.</div>"
        f'<section><h2>⏳ Timers (seconds)</h2><div class="grid">{timers}</div></section>'
        '<section><h2>🎭 Roles</h2><div class="scroll"><table><tr><th>Players</th>'
        "<th>🔪 Mafia</th><th>💉 Doctors</th><th>🔍 Detectives</th><th>Civilians</th></tr>"
        + rows + "</table></div></section>"
        '<section><h2>⚖️ Rules</h2><div class="grid">'
        + _select("tie_rule", "Tied day vote", TIE_TEXT,
                  choice("tie_rule", TIE_TEXT, settings.tie_rule))
        + _select("mafia_rule", "Mafia kill", MAFIA_TEXT,
                  choice("mafia_rule", MAFIA_TEXT, settings.mafia_rule))
        + _select("announce_saves", "When the Doctor saves", SAVE_TEXT,
                  choice("announce_saves", SAVE_TEXT, settings.announce_saves))
        + "</div>"
        + _check("reveal_roles", "Reveal roles", "Show everyone a dead player's role. A caught Mafia is always announced.",
                 ticked("reveal_roles", settings.reveal_roles))
        + _check("voice", "Voice muting", "Mute players when the host is in a voice channel.",
                 ticked("voice", settings.voice))
        + _check("narrator", "Spoken narrator",
                 "Read the game out in the host's voice channel.",
                 ticked("narrator", settings.narrator))
        + "".join(_check(name, label, hint, ticked(name, getattr(settings, name)))
                  for name, label, hint in (
                      ("doctor_self_save", "Doctor can self-save",
                       "The Doctor may save themself."),
                      ("doctor_repeat_save", "Doctor can repeat a save",
                       "The same player two nights running."),
                      ("anonymous_votes", "Anonymous votes",
                       "Show totals, not who voted for whom."),
                      ("first_night_kill", "Kill on the first night",
                       "Untick so everyone reaches the first discussion.")))
        + '</section><section><h2>💬 Chat</h2><div class="grid">'
        '<label>Slow mode<small>Seconds between messages, 0 for off (up to 120)</small>'
        '<input type="number" name="slowmode_seconds" min="0" max="120" required '
        f'value="{escape(number("slowmode_seconds", settings.slowmode_seconds))}"></label></div>'
        + _check("sticky_cards", "Sticky cards",
                 "Keep the lobby, night and vote cards at the bottom when people chat.",
                 ticked("sticky_cards", settings.sticky_cards))
        + '</section><div class="actions"><span data-status>Changes apply from the next game.</span>'
        '<button name="action" value="save">Save changes</button>'
        '<button class="plain" name="action" value="reset" formnovalidate>'
        "Reset to defaults</button></div></form>")


def _percent(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "-"


def stats(leaders: list[LeaderboardEntry], games: list[GameRecord],
          names: dict[int, str], summary: StatsSummary) -> str:
    mafia_wins = summary.games - summary.town_wins
    tiles = "".join(
        f'<div class="tile">{label}<strong>{value}</strong><small>{hint}</small></div>'
        for label, value, hint in (
            ("Games played", summary.games, "Finished games"),
            ("Town wins", _percent(summary.town_wins, summary.games), f"{summary.town_wins} games"),
            ("Mafia wins", _percent(mafia_wins, summary.games), f"{mafia_wins} games"),
            ("Average table", f"{summary.average_players:.1f}", "Players per game")))
    by_role = "".join(
        f'<div class="bar"><span>{role.title()}</span><div class="track">'
        f'<i style="width:{_percent(wins, played)}"></i></div>'
        f"<strong>{_percent(wins, played)}</strong></div>"
        for role in ("mafia", "doctor", "detective", "civilian")
        for played, wins in [summary.roles.get(role, (0, 0))] if played)
    board = ""
    for place, e in enumerate(leaders, 1):
        name = names.get(e.user_id, str(e.user_id))
        board += (f'<tr><td>{place}</td><td><span class="avatar" aria-hidden="true">'
                  f"{escape(name[:2])}</span>{escape(name)}</td><td>{e.wins}</td>"
                  f"<td>{e.games}</td><td>{_percent(e.wins, e.games)}</td></tr>")
    history = "".join(
        f"<tr><td>#{g.id}</td><td>{g.started_at:%d %b %Y, %H:%M} UTC</td><td>{g.players}</td>"
        f"<td>{escape(g.winner.title() + ' won' if g.winner else g.status.title())}</td></tr>"
        for g in games)
    return (
        f'<div class="tiles">{tiles}</div>'
        + (f"<section><h2>Win rate by role</h2>{by_role}</section>" if by_role else "")
        + "<section><h2>🏆 Leaderboard</h2>"
        + (f'<div class="scroll"><table><tr><th>#</th><th>Player</th><th>Wins</th><th>Games</th>'
           f"<th>Win rate</th></tr>{board}</table></div>"
           if board else "<small>No finished games yet.</small>")
        + "</section><section><h2>🗂️ Recent games</h2>"
        + (f'<div class="scroll"><table><tr><th>Game</th><th>Started</th><th>Players</th>'
           f"<th>Result</th></tr>{history}</table></div>"
           if history else "<small>No games yet.</small>")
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


def voice(guild_id: int, own: set[str], token: str) -> str:
    cards = []
    for moment, (label, words) in LINES.items():
        if moment in own:
            source = "Your clip"
        else:
            source = "Default clip" if default_clip(moment) else "Silent: no clip yet"
        player = (f'<audio controls preload="none" src="/g/{guild_id}/clip/{moment}"></audio>'
                  if moment in own or default_clip(moment) else "")
        cards.append(
            f'<section><figure><form method="post" enctype="multipart/form-data">'
            f'<input type="hidden" name="token" value="{token}">'
            f'<input type="hidden" name="moment" value="{moment}">'
            f"<label>{label}<small>{source}</small></label>"
            f'<div class="quote">&ldquo;{escape(words)}&rdquo;</div>{player}'
            f'<input type="file" name="file" accept=".mp3,.wav,.ogg,.m4a" '
            f'aria-label="Clip for {label}">'
            '<button name="action" value="upload">Upload</button>'
            + ('<button class="plain" name="action" value="reset">Use default</button>'
               if moment in own else "")
            + "</form></figure></section>")
    return ('<div class="estimate">MP3, WAV, OGG or M4A up to 4 MB. Only the first 20 seconds '
            "play. Upload only what you're allowed to use.</div>"
            f'<div class="grid clips">{"".join(cards)}</div>')
