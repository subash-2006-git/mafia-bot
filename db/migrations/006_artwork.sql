-- Pictures uploaded from the dashboard, replacing the default ones in assets/.
CREATE TABLE IF NOT EXISTS guild_art (
    guild_id   bigint NOT NULL,
    moment     text   NOT NULL,
    filename   text   NOT NULL,
    data       bytea  NOT NULL CHECK (octet_length(data) <= 4194304),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (guild_id, moment)
);
