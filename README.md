# Mafia bot

A Discord bot that narrates the party game Mafia for 5 to 20 players, based on
[this guide](https://www.kqed.org/pop/10178/how-to-play-mafia-an-in-depth-guide-to-the-perfect-holiday-game).
The design and the rule choices are in [docs/HLD.md](docs/HLD.md).

## Setup

Needs Python 3.11 and a [Neon](https://neon.tech) database (optional: without one,
games work but settings and stats don't).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env   # only if you don't have a .env yet
.venv\Scripts\python -m bot.db.migrate
```

Fill in `.env`:

| Name | Value |
|---|---|
| `DISCORD_TOKEN` | Developer Portal, your application, **Bot** |
| `DEV_GUILD_ID` | Optional test server ID: commands appear there at once, and `/mafia-fill` is enabled |
| `DATABASE_URL` | Neon **pooled** connection string |
| `DATABASE_URL_UNPOOLED` | Neon direct connection string, for migrations and tests |

No privileged intents are needed.

## Invite

Replace `YOUR_APPLICATION_ID`:

```
https://discord.com/oauth2/authorize?client_id=YOUR_APPLICATION_ID&scope=bot+applications.commands&permissions=361049975824
```

That grants: View Channels, Send Messages, Embed Links, Read Message History,
Manage Channels, Manage Roles, Create Private Threads, Send Messages in Threads
Manage Threads, Manage Messages (to delete what administrators type out of turn)
and Mute Members (only needed for voice games).

## Run

```powershell
.venv\Scripts\python -m bot          # syncs commands to DEV_GUILD_ID, if set
.venv\Scripts\python -m bot --sync   # also publishes commands to every server
```

A global sync can take a while to show up. In the test server you may then see
each command twice.

## Commands

| Command | Who | What |
|---|---|---|
| `/mafia create` | anyone | open a lobby |
| `/mafia status` | anyone | show the current game |
| `/mafia cancel` | host or Manage Server | stop the lobby or game |
| `/mafia settings` | Manage Server | timers, tie rule, mafia vote rule, role reveal, voice |

The dashboard also has rules for how saves are announced, the Doctor, anonymous votes and a
peaceful first night. After updating, run `python -m bot.db.migrate` once.

### Spoken narrator

When the host is in a voice channel, the bot joins it and reads the game out. It needs the
**Connect** and **Speak** permissions there, and `pip install -r requirements.txt`. On
Linux, also install `libopus0`.

The repository ships no sound files. Make the default clips once on your computer:

    pip install piper-tts
    python tools/make_voice.py

Or upload your own for any moment on the dashboard's **Voice** page (MP3, WAV, OGG or M4A,
up to 4 MB; the first 20 seconds play). A moment with no clip is silent. Switch the
narrator off under Settings.
| `/mafia stats`, `/mafia leaderboard` | anyone | results of finished games |
| `/mafia help` | anyone | rules |
| `/mafia-fill` | host, test server only | add test players |

## Roles

| Players | Mafia | Doctors | Detectives |
|---|---|---|---|
| 5 to 9 | 1 | 1 | 1 |
| 10 to 15 | 2 | 1 | 1 |
| 16 to 20 | 3 | 2 | 2 |

Everyone else is a Civilian.

## Dashboard

A settings and stats page that runs on your own computer:

```
python -m bot.db.migrate   # once, adds the columns it edits
python -m dashboard        # then open http://127.0.0.1:8080
```

It uses the token and database in `.env`, so it edits the live bot's settings; changes
apply from the next game. It has no sign-in, so it only listens on this computer.

## Artwork

Every card has its own animated picture. Swap any of them per server on the dashboard's
**Artwork** tab.

## Channels

`/mafia setup` (or the dashboard's **Channels** tab) creates a **🎭 Mafia** category with
`#mafia-lobby` and a voice channel, and an admin-only **📁 Mafia Archive**. Games can then
only be started in the lobby, and finished ones move to the archive. From the dashboard you
can also pick other channels, rename them, and permanently delete archived games.

## How a round goes

Everything private happens in the game channel as replies only you can see. No DMs.

1. Press **My role** to see your role. The first night falls 15 seconds later;
   everyone is muted in chat and voice until then.
2. **Night:** the Mafia, then the Doctor, then the Detective press **Night action**.
   Pick a name, then **Confirm**. Each turn lasts up to 40 seconds. After a kill, only
   the Mafia are told the victim's role, in their private thread.
3. **Day:** talk, and press **Vote** whenever you've decided (or Skip). Most votes is
   out. The day lasts 90 seconds for five players, plus 15 for each extra living
   player, plus 60, and ends early once everyone has voted.

Everyone in a lobby or game has the **Mafia Ping** role until it ends. The bot
creates the role if needed; keep it below the bot's own role.

## Voice

If the host is in a voice channel when pressing Start, the bot mutes every player at
night and keeps the dead muted; everyone is unmuted when the game ends. Turn it off
with `/mafia settings voice:False`. The bot does not join the channel. Spectators are
not muted. If the bot is killed without shutting down, lift leftover mutes by hand.

## Good to know

- Games live in memory. Restarting the bot cancels them.
- Game channels are never deleted. Five minutes after a game ends, or at once when it is
  cancelled, the channel becomes admin-only. Delete old ones by hand when you like
  (Discord allows 50 channels in a category).
- Run **one** copy of the bot per database. A second copy would cancel the first one's games.
- Test games (with `/mafia-fill`) are not saved, so hide or delete a leftover test channel by hand.
  The same applies to any game started while the database was down, and to a
  finished game's channel if the bot is killed before hiding it.
- Server admins can see the mafia thread and write in locked channels.

## Hosting

On your own PC the bot is online only while the command runs. Wherever it runs,
keep **one** copy, and stop the local one once it is hosted.

On [Render](https://render.com):

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt && python -m bot.db.migrate` |
| Start command | `python -m bot` |
| Environment | `PYTHON_VERSION=3.11.9`, `DISCORD_TOKEN`, `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, optionally `DEV_GUILD_ID` |

- **Background Worker** (paid): nothing else to do.
- **Free Web Service**: when `PORT` is set (Render sets it), the bot serves a small
  page at `/` that answers `ok`. A free service sleeps after 15 minutes without
  incoming traffic, so have an uptime monitor request the service URL every
  5 to 10 minutes. Free plan limits still apply.

Without `DEV_GUILD_ID`, run once with `python -m bot --sync` to publish the commands.
Each redeploy or restart cancels games in progress.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

Database tests use a temporary schema through `DATABASE_URL_UNPOOLED` and are
skipped without it. Point it at a development branch, not at production data.
