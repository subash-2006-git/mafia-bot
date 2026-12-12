-- Which categories and channels a server uses. NULL means "find it by name".
CREATE TABLE IF NOT EXISTS guild_layout (
    guild_id            bigint PRIMARY KEY,
    play_category_id    bigint,
    lobby_channel_id    bigint,
    voice_channel_id    bigint,
    archive_category_id bigint,
    updated_at          timestamptz NOT NULL DEFAULT now()
);
