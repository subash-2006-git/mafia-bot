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
| Night order | Mafia, Doctor, Detective take turns from night 1, choosing by DM with a confirm step | my rule (changed) |
| Turn length | 40s each (settable); the next starts once everyone in that role confirms. A dead role's turn still takes 10-25s | my rule |
| Mafia kill | the most picked dies, a tie kills nobody (setting: all who vote must agree) | my rule |
| Doctor | may save themself; no same target two nights running | my rule |
| Detective | learns the chosen player's role | my rule |
| Day | discuss, then every living player votes for anyone else or skips, by DM | my rule (no nominations) |
| Who is eliminated | most votes; a tie or skip on top eliminates nobody (setting: one revote between the tied) | my rule |
| Dead players | cannot speak, role stays hidden (setting: reveal), can privately view all roles | article |
| Win | town: all mafia dead. Mafia: living mafia >= living others | parity is my reading of "majority" |
| Timers | discussion 90s for 5 living players, +15s per extra; vote 60s; night turn 40s (settable) | my rule |

## Architecture options
- **A. ★ Recommended: one process, pure game engine plus a Discord layer.** `engine/` holds rules and state with no Discord imports; cogs and views only translate button clicks into engine calls. Every rule can be tested offline. Active games live in memory, so a restart cancels them.
- **B. One large cog.** Quickest to start, but rules and Discord calls mix and are hard to test.
- **C. Bot + queue + saved game state.** Games survive restarts and it scales further. Too much for this size.

## How a game looks in Discord
1. `/mafia create` posts a lobby with Join, Leave and Start buttons.
2. The bot creates a temporary game channel and a private mafia thread. Non-players can read the channel but not write.
3. Each player gets their role by DM. If someone's DMs are closed, the channel also gets private **My role**, **Night action** and **Vote** buttons for everyone.
4. **Night:** chat is locked. The Mafia, Doctor and Detective choose from a grid of player buttons in turn; the channel says whose turn it is, and the morning says who was killed or saved.
5. **Day:** chat opens for discussion, then each living player votes by DM. Eliminated players lose chat access and get all roles by DM.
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
| 7 | Day phase | discussion, voting, game loop | 6 |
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
