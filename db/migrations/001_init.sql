CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id           bigint PRIMARY KEY,
    discussion_seconds integer NOT NULL CHECK (discussion_seconds BETWEEN 30 AND 900),
    vote_seconds       integer NOT NULL CHECK (vote_seconds BETWEEN 15 AND 300),
    night_seconds      integer NOT NULL CHECK (night_seconds BETWEEN 15 AND 300),
    tie_rule           text    NOT NULL CHECK (tie_rule IN ('none', 'revote')),
    mafia_vote_rule    text    NOT NULL CHECK (mafia_vote_rule IN ('unanimous', 'majority')),
    reveal_roles       boolean NOT NULL,
    updated_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS games (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guild_id   bigint NOT NULL,
    channel_id bigint NOT NULL,
    host_id    bigint NOT NULL,
    status     text   NOT NULL DEFAULT 'active'
               CHECK (status IN ('active', 'finished', 'cancelled')),
    winner     text   CHECK (winner IN ('town', 'mafia')),
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at   timestamptz
);
CREATE INDEX IF NOT EXISTS games_guild_idx ON games (guild_id);
CREATE INDEX IF NOT EXISTS games_active_idx ON games (id) WHERE status = 'active';

CREATE TABLE IF NOT EXISTS game_players (
    game_id  bigint  NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    user_id  bigint  NOT NULL,
    role     text    NOT NULL CHECK (role IN ('mafia', 'doctor', 'detective', 'civilian')),
    survived boolean,
    won      boolean,
    PRIMARY KEY (game_id, user_id)
);
CREATE INDEX IF NOT EXISTS game_players_user_idx ON game_players (user_id);
