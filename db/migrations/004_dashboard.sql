-- Settings the local dashboard can change. role_bands NULL means the defaults.
ALTER TABLE guild_settings
    ADD COLUMN IF NOT EXISTS first_night_seconds integer NOT NULL DEFAULT 15
        CHECK (first_night_seconds BETWEEN 5 AND 60),
    ADD COLUMN IF NOT EXISTS extra_player_seconds integer NOT NULL DEFAULT 15
        CHECK (extra_player_seconds BETWEEN 0 AND 60),
    ADD COLUMN IF NOT EXISTS role_bands jsonb;
