-- Optional rules. The defaults are how the game already played.
ALTER TABLE guild_settings
    ADD COLUMN IF NOT EXISTS announce_saves text NOT NULL DEFAULT 'named'
        CHECK (announce_saves IN ('named', 'unnamed', 'silent')),
    ADD COLUMN IF NOT EXISTS doctor_self_save boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS doctor_repeat_save boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS anonymous_votes boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS first_night_kill boolean NOT NULL DEFAULT true;
