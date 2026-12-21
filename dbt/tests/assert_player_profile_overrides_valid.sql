{{ config(meta={'review_ui_fix': {
    'kind': 'correction',
    'table': 'player_profile',
    'hint': (
        'A saved player detail fix names its player twice or in two ways. Find '
        'it by the IDs in the rows, then edit or undo it.'
    )
}}) }}

-- Every row in staging_corrections.player_profile_overrides must identify a player cleanly:
-- either by ittf_id (with blank source_system/source_player_id) OR by
-- (source_system, source_player_id) (with blank ittf_id), with no duplicate
-- trimmed keys.
with normalized as (
    select
        nullif(btrim(ittf_id), '') as ittf_id,
        lower(nullif(btrim(source_system), '')) as source_system,
        nullif(btrim(source_player_id), '') as source_player_id
    from {{ ref('player_profile_overrides') }}
),

bad_key_shape as (
    select
        'invalid_key_shape' as issue_type,
        coalesce(ittf_id, source_system || ':' || source_player_id, '<blank>') as key_value
    from normalized
    where
        not (
            (
                ittf_id is not null
                and source_system is null
                and source_player_id is null
            )
            or (
                ittf_id is null
                and source_system is not null
                and source_player_id is not null
            )
        )
),

duplicate_ittf_keys as (
    select
        'duplicate_ittf_key' as issue_type,
        ittf_id as key_value
    from normalized
    where ittf_id is not null
    group by ittf_id
    having count(*) > 1
),

duplicate_source_keys as (
    select
        'duplicate_source_key' as issue_type,
        source_system || ':' || source_player_id as key_value
    from normalized
    where
        ittf_id is null
        and source_system is not null
        and source_player_id is not null
    group by
        source_system,
        source_player_id
    having count(*) > 1
)

select * from bad_key_shape
union all
select * from duplicate_ittf_keys
union all
select * from duplicate_source_keys
