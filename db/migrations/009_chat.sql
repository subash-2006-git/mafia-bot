-- Game channel slow mode, and whether cards with buttons stay at the bottom.
ALTER TABLE guild_settings ADD COLUMN IF NOT EXISTS slowmode_seconds integer NOT NULL DEFAULT 15
    CHECK (slowmode_seconds BETWEEN 0 AND 120);
ALTER TABLE guild_settings ADD COLUMN IF NOT EXISTS sticky_cards boolean NOT NULL DEFAULT true;
