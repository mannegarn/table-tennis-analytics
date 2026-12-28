-- 056: Register `wtt_player_alias` in `change_log_table_name_check` and
-- `corrections.build_row_key()` (follow-up to migration 055).

ALTER TABLE corrections.change_log
    DROP CONSTRAINT IF EXISTS change_log_table_name_check;

ALTER TABLE corrections.change_log
    ADD CONSTRAINT change_log_table_name_check CHECK (
        table_name IN (
            'player_identity',
            'player_profile',
            'event_sponsor',
            'league_match_score',
            'wtt_match_score',
            'wtt_match_format',
            'wtt_match_player',
            'wtt_deduced_match',
            'wtt_player_alias',
            'dismissal',
            'snapshot'
        )
    );

CREATE OR REPLACE FUNCTION corrections.build_row_key(
    tbl_name text,
    row_json jsonb
)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT CASE tbl_name
        WHEN 'player_identity' THEN
            coalesce(row_json ->> 'source_system', '')
            || '|'
            || coalesce(row_json ->> 'source_player_id', '')
        WHEN 'player_profile' THEN
            CASE
                WHEN row_json ->> 'ittf_id' IS NOT NULL THEN
                    'ittf|' || (row_json ->> 'ittf_id')
                ELSE
                    coalesce(row_json ->> 'source_system', '')
                    || '|'
                    || coalesce(row_json ->> 'source_player_id', '')
            END
        WHEN 'event_sponsor' THEN
            coalesce(row_json ->> 'event_id', '')
        WHEN 'league_match_score' THEN
            coalesce(row_json ->> 'source_system', '')
            || '|'
            || coalesce(row_json ->> 'match_key', '')
        WHEN 'wtt_match_score' THEN
            coalesce(row_json ->> 'event_id', '')
            || '|'
            || coalesce(row_json ->> 'document_code', '')
        WHEN 'wtt_match_format' THEN
            coalesce(row_json ->> 'override_id', '')
        WHEN 'wtt_match_player' THEN
            coalesce(row_json ->> 'event_id', '')
            || '|'
            || coalesce(row_json ->> 'document_code', '')
            || '|p'
            || coalesce(row_json ->> 'player_side', '')
        WHEN 'wtt_deduced_match' THEN
            coalesce(row_json ->> 'event_id', '')
            || '|'
            || coalesce(row_json ->> 'document_code', '')
        WHEN 'wtt_player_alias' THEN
            coalesce(row_json ->> 'alias_ittf_id', '')
        WHEN 'dismissal' THEN
            coalesce(row_json ->> 'check_name', '')
            || '|'
            || coalesce(row_json ->> 'source_system', '')
            || '|'
            || coalesce(row_json ->> 'item_key', '')
        ELSE
            coalesce(row_json ->> 'correction_id', 'unknown')
    END;
$$;

DROP FUNCTION IF EXISTS corrections.extract_row_key(text, jsonb);
