{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A Finished TTBL rubber from the click-TT fallback has a missing player, or '
        'a player who is not on that side of the tie in stg_ttbl__players. Add or '
        'fix the person_id row in clicktt_player_map in '
        'dbt/models/staging/ttbl/stg_ttbl__rubbers.sql.'
    )
}}) }}

-- Verify every Finished rubber built from ingest_ttbl.clicktt_matches_raw
-- (rubber_source = 'clicktt') has all required player IDs, and that each ID is a
-- Bundesliga player of the exact home or away league team of its tie (catches
-- unmapped or side-swapped players).
with fallback_rubbers as (
    select
        r.rubber_id,
        r.match_id,
        r.season,
        r.rubber_index,
        r.discipline,
        r.home_player_1_id,
        r.home_player_2_id,
        r.away_player_1_id,
        r.away_player_2_id,
        t.home_league_team_id,
        t.away_league_team_id
    from {{ ref('stg_ttbl__rubbers') }} as r
    left join {{ ref('stg_ttbl__ties') }} as t
        on r.match_id = t.match_id
    where
        r.game_state = 'Finished'
        and r.rubber_source = 'clicktt'
),

player_slots as (
    select
        fr.rubber_id,
        fr.match_id,
        fr.season,
        fr.rubber_index,
        fr.discipline,
        s.slot,
        s.league_player_id,
        s.expected_league_team_id
    from fallback_rubbers as fr
    cross join
        lateral (
            values
                ('home_player_1_id', fr.home_player_1_id, fr.home_league_team_id, true),
                (
                    'home_player_2_id',
                    fr.home_player_2_id,
                    fr.home_league_team_id,
                    fr.discipline = 'doubles'
                ),
                ('away_player_1_id', fr.away_player_1_id, fr.away_league_team_id, true),
                (
                    'away_player_2_id',
                    fr.away_player_2_id,
                    fr.away_league_team_id,
                    fr.discipline = 'doubles'
                )
        ) as s (slot, league_player_id, expected_league_team_id, is_required)
    where s.is_required or s.league_player_id is not null
)

select
    ps.rubber_id,
    ps.match_id,
    ps.season,
    ps.rubber_index,
    ps.discipline,
    ps.slot,
    ps.league_player_id,
    ps.expected_league_team_id,
    p.league_team_id as actual_league_team_id,
    case
        when ps.league_player_id is null then 'missing_player_id'
        when ps.expected_league_team_id is null then 'tie_missing_team'
        when p.league_player_id is null then 'player_not_on_team'
    end as violation
from player_slots as ps
left join {{ ref('stg_ttbl__players') }} as p
    on
        ps.league_player_id = p.league_player_id
        and ps.expected_league_team_id = p.league_team_id
        and p.league = 'Bundesliga'
where
    ps.league_player_id is null
    or ps.expected_league_team_id is null
    or p.league_player_id is null
