{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'Unpacked stg_multisport__games rows disagree with '
        'stg_multisport__rubbers game counts or exist for a Tier B / WO / '
        'DSQ rubber. Check staging_multisport SQL.'
    )
}}) }}

-- Pure unpacking check (zero override exemptions): verify stg_multisport__games
-- counts and game winners reconcile exactly with stg_multisport__rubbers for
-- every Tier A PLAYED/RET rubber with unpacked games, and that Tier B or
-- non-PLAYED/RET rubbers emit 0 game rows.
with game_totals as (
    select
        rubber_id,
        count(*)::smallint as unpacked_games_count,
        count(*) filter (where winner_side = 1)::smallint as unpacked_home_wins,
        count(*) filter (where winner_side = 2)::smallint as unpacked_away_wins
    from {{ ref('stg_multisport__games') }}
    group by rubber_id
),

expected_games_rubbers as (
    select
        rubber_id,
        event_key,
        data_tier,
        result_status,
        games_played_count,
        derived_home_games_won,
        derived_away_games_won,
        (
            data_tier = 'A'
            and result_status in ('PLAYED', 'RET')
            and games_played_count > 0
        ) as expects_game_rows
    from {{ ref('stg_multisport__rubbers') }}
)

select
    coalesce(r.rubber_id, gt.rubber_id) as rubber_id,
    r.event_key,
    r.data_tier,
    r.result_status,
    r.games_played_count,
    r.derived_home_games_won,
    r.derived_away_games_won,
    coalesce(gt.unpacked_games_count, 0::smallint) as unpacked_games_count,
    coalesce(gt.unpacked_home_wins, 0::smallint) as unpacked_home_wins,
    coalesce(gt.unpacked_away_wins, 0::smallint) as unpacked_away_wins
from expected_games_rubbers as r
full outer join game_totals as gt
    on r.rubber_id = gt.rubber_id
where
    r.rubber_id is null
    or (
        not r.expects_game_rows
        and gt.unpacked_games_count is not null
    )
    or (
        r.expects_game_rows
        and (
            r.games_played_count
            is distinct from coalesce(gt.unpacked_games_count, 0::smallint)
            or r.derived_home_games_won
            is distinct from coalesce(gt.unpacked_home_wins, 0::smallint)
            or r.derived_away_games_won
            is distinct from coalesce(gt.unpacked_away_wins, 0::smallint)
        )
    )
