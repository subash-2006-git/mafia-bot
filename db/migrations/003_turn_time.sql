-- night_seconds now means one role's turn; discussion is the five-player time.
UPDATE guild_settings
SET discussion_seconds = 90, night_seconds = 40, mafia_vote_rule = 'majority';
