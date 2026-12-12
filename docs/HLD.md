# Mafia Discord Bot: High-Level Design

## Context
You want a Discord bot that runs the party game Mafia, based on the [KQED guide](https://www.kqed.org/pop/10178/how-to-play-mafia-an-in-depth-guide-to-the-perfect-holiday-game). The bot is the narrator: it deals secret roles, runs night and day, counts votes and announces the winner. `D:\mafia bot` is empty, so there is no code to reuse.

**Stack:** Python 3.11.9 (installed) + discord.py 2.x · **DB:** Neon (asyncpg) · **Play:** text with buttons · **Rules:** flexible · **Hosting:** your PC for now (assumed)

## Scope
- **In v1:** one game per server, 5-20 players, Mafia / Doctor / Detective / Civilian, lobby, timers, configurable rules, stats.
- **Added after v1:** optional muting in the host's voice channel.
- **Later:** extra roles, web dashboard, resuming a game after a bot restart.

## Game rules (defaults)
The article leaves several points open. These are my defaults.

| Point | Default | Source |
|---|---|---|
| Mafia count | 5-6 players: 1; 7-9: 2; 10-13: 3; 14-17: 4; 18-20: 5 | scaled (article needs 10+, uses 3) |
| Doctor, Detective | one of each; the rest are Civilians | article |
| Night 1 | mafia meet, no kill, no doctor or detective action | article |
| Later nights | mafia, doctor and detective act at the same time, so timing reveals nothing | changed (article goes in order) |
| Mafia kill | all living mafia who vote must agree, else no kill (setting: majority) | article |
| Doctor | no self-save (article); no same target two nights running (my rule) | |
| Detective | private yes/no answer | my reading |
| Day | discuss, nominate, second; up to 2 nominees go to a vote; majority of votes cast | article; "cast" is my rule |
| Single nominee | eliminate or skip vote | my rule |
| Tie or no majority | nobody dies (setting: one revote) | my rule |
| Dead players | cannot speak, role stays hidden (setting: reveal), can privately view all roles | article |
| Win | town: all mafia dead. Mafia: living mafia >= living others | parity is my reading of "majority" |
| Timers | discussion 180s, vote 60s, night 60s (settable) | my rule |

## Architecture options
- **A. ★ Recommended: one process, pure game engine plus a Discord layer.** `engine/` holds rules and state with no Discord imports; cogs and views only translate button clicks into engine calls. Every rule can be tested offline. Active games live in memory, so a restart cancels them.
- **B. One large cog.** Quickest to start, but rules and Discord calls mix and are hard to test.
- **C. Bot + queue + saved game state.** Games survive restarts and it scales further. Too much for this size.

## How a game looks in Discord
1. `/mafia create` posts a lobby with Join, Leave and Start buttons.
2. The bot creates a temporary game channel and a private mafia thread. Non-players can read the channel but not write.
3. **My role** button shows your role privately (no DMs needed).
4. **Night:** chat is locked. Everyone presses **Night action**; each gets a private menu or "you are asleep", so clicks don't expose roles.
5. **Day:** chat opens; nominate, second and vote with menus and buttons. Eliminated players lose chat access.
6. End: winner and all roles are revealed, stats saved, the channel is kept and becomes admin-only after a delay.

## Layout and components (build order)
```
bot/__main__.py, config.py
bot/engine/   roles.py, game.py, resolution.py
bot/cogs/     lobby.py, admin.py, stats.py
bot/views/    lobby.py, night.py, day.py
bot/services/ channels.py, game_runner.py
bot/db/       pool.py, repo.py
db/migrations/, tests/
```
| # | Component | Purpose | Needs |
|---|---|---|---|
| 1 | Skeleton and config | venv, `.env`, logging, bot start, command sync, `.gitignore`, `git init` | - |
| 2 | Game engine | roles, phases, night and vote resolution, win check | 1 |
| 3 | Database layer | pool, migrations, repository | 1 |
| 4 | Lobby | `/mafia create`, join, leave, start, cancel | 2 |
| 5 | Channels and roles | game channel, mafia thread, permissions, My role, cleanup | 4 |
| 6 | Night phase | action menus and timer | 5 |
| 7 | Day phase | discussion, nominations, voting, game loop | 6 |
| 8 | Settings and stats | `/mafia settings`, `/mafia stats`, `/mafia leaderboard` | 3, 7 |
| 9 | Hardening and docs | error handler, orphan cleanup, README | all |

## Data model
- `guild_settings`: guild_id PK, timers, tie_rule, mafia_vote_rule, reveal_roles
- `games`: id, guild_id, channel_id, host_id, status, winner, started_at, ended_at
- `game_players`: game_id, user_id, role, survived, won (PK game_id + user_id)

Stats are computed from these tables; all lookups are scoped by guild_id. On startup, games still marked active are cancelled and their channels made admin-only.

## Discord surface
- **Commands:** `/mafia create|cancel|status|help|stats|leaderboard`; `/mafia settings` (Manage Server only); cancel is for the host or a moderator.
- **Intents:** Guilds only. No privileged intents.
- **Bot permissions:** View Channels, Send Messages, Embed Links, Read Message History, Manage Channels, Manage Roles (channel overwrites), Create Private Threads, Send Messages in Threads, Manage Threads. No Administrator.

## Security
Token and database URLs stay in `.env` (git-ignored; `.env.example` has names only). Queries are parametrised. Every button checks that the clicker is a living player with the right role and that the phase is current.

## Risks
- Server admins bypass channel locks and can see private threads, so they shouldn't be trusted not to peek if they play.
- Players can still share information by DM; the bot can't prevent it.
- Buttons must be acknowledged within 3 seconds; defer before any database call.

## What you need to provide (before components 1 and 3)
A Discord application and bot token, a test server, and a Neon project with a `dev` branch. Put the values in `.env` yourself; don't paste them in chat.

## Process after approval
1. Save this design to `docs/HLD.md`.
2. For each component: short plan, your approval, build, test, report.

## Verification
- **Offline:** pytest for every rule in the table (role counts, ties, doctor save, mafia disagreement, parity) and full simulated games with 5-20 players; mocked interactions for views; a startup import test without logging in.
- **Database:** migrations and repository tests against the Neon `dev` branch only.
- **Live:** with your go-ahead, a playthrough in your test server with 5 accounts, or with a dev-only fake-player option limited to the test server.
