-- The spoken narrator, and clips uploaded from the dashboard.
ALTER TABLE guild_settings ADD COLUMN IF NOT EXISTS narrator boolean NOT NULL DEFAULT true;

CREATE TABLE IF NOT EXISTS guild_voice (
    guild_id   bigint NOT NULL,
    moment     text   NOT NULL,
    filename   text   NOT NULL,
    data       bytea  NOT NULL CHECK (octet_length(data) <= 4194304),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (guild_id, moment)
);
