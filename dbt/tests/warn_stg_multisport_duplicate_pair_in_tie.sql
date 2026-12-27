{{ config(
    severity='warn',
    meta={'review_ui_fix': {
        'kind': 'code',
        'hint': (
            'The same pair of singles players appeared twice inside one '
            'multisport team tie (usually an upstream Wikipedia copy-paste '
            'typo in a teambox, e.g. 2026 AG MT MAC v QAT).'
        )
    }},
) }}

-- Flag any multisport team tie where the same unordered pair of singles
-- players appears in more than one rubber of the same tie.
with singles_team_rubbers as (
    select
        tie_id,
        event_key,
        round_code,
        rubber_id,
        rubber_number,
        least(home_player_1_id, away_player_1_id) as low_player_id,
        greatest(home_player_1_id, away_player_1_id) as high_player_id,
        home_player_1_name,
        away_player_1_name
    from {{ ref('stg_multisport__rubbers') }}
    where
        is_team_rubber
        and discipline = 'singles'
        and home_player_1_id is not null
        and away_player_1_id is not null
)

select
    tie_id,
    min(event_key) as event_key,
    min(round_code) as round_code,
    low_player_id,
    high_player_id,
    min(home_player_1_name) as sample_p1_name,
    min(away_player_1_name) as sample_p2_name,
    count(*)::integer as rubber_occurrences,
    string_agg(rubber_id, ', ' order by rubber_number asc) as rubber_ids
from singles_team_rubbers
group by
    tie_id,
    low_player_id,
    high_player_id
having count(*) > 1
