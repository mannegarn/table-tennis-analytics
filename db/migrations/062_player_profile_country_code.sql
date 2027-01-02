-- Add editable IOC country_code override column to corrections.player_profile.
-- Format matches marts.dim_players / dim_players (3-letter uppercase IOC code, e.g. JAM, ENG, KOR).

ALTER TABLE corrections.player_profile
    ADD COLUMN IF NOT EXISTS country_code text;

ALTER TABLE corrections.player_profile
    DROP CONSTRAINT IF EXISTS player_profile_country_code_check;

ALTER TABLE corrections.player_profile
    ADD CONSTRAINT player_profile_country_code_check CHECK (
        country_code IS NULL OR country_code ~ '^[A-Z]{3}$'
    );

ALTER TABLE corrections.player_profile
    DROP CONSTRAINT IF EXISTS player_profile_has_override_check;

ALTER TABLE corrections.player_profile
    ADD CONSTRAINT player_profile_has_override_check CHECK (
        dob IS NOT NULL
        OR hand IS NOT NULL
        OR grip IS NOT NULL
        OR style IS NOT NULL
        OR country_code IS NOT NULL
    );

COMMENT ON TABLE corrections.player_profile IS
    'Manual player profile overrides (dob, hand, grip, style, country_code) keyed by ittf_id '
    'or (source_system, source_player_id). Exact birth dates stay local-only.';
