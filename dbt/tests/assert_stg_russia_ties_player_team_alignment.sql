{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Russia team rubber has a player on side 1/2 who does not belong to home_team_id/away_team_id, or whose tie_id is missing from stg_russia__ties.'
}}) }}

-- Verify every Finished Russian team rubber joins to stg_russia__ties with
-- matching (home_team_id, away_team_id), and that every FNTR team rubber's
-- home_player_1_id / away_player_1_id belongs to home_team_id / away_team_id
-- in fntr_participants_raw so fct_team_rubber_results side 1/2 stays aligned.
with fntr_team_rosters as (
    select distinct
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
            as team_id,
        {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}::text
            as player_id
    from {{ source('russia', 'fntr_participants_raw') }} as p
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            p.championship_id = dt.championship_id
            and p.discipline_id = dt.discipline_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.payload) = 'array' then p.payload
                else '[]'::jsonb
            end
        ) as tm (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(tm.value) = 'object'
                    and jsonb_typeof(tm.value -> 'competitors') = 'array'
                    then tm.value -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where
        dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(comp.value) = 'object'
)

select
    r.rubber_id,
    r.tie_id,
    r.upstream_source,
    r.match_date_local as match_date,
    r.home_team_id,
    r.away_team_id,
    r.home_player_1_id,
    r.away_player_1_id,
    case
        when t.tie_id is null then 'missing_parent_tie'
        when
            r.home_team_id is distinct from t.home_team_id
            or r.away_team_id is distinct from t.away_team_id
            then 'tie_team_id_mismatch'
        when
            r.upstream_source = 'fntr'
            and r.home_player_1_id is not null
            and rm_home.player_id is null
            then 'home_player_not_on_home_team'
        when
            r.upstream_source = 'fntr'
            and r.away_player_1_id is not null
            and rm_away.player_id is null
            then 'away_player_not_on_away_team'
    end as violation
from {{ ref('stg_russia__rubbers') }} as r
left join {{ ref('stg_russia__ties') }} as t
    on r.tie_id = t.tie_id
left join fntr_team_rosters as rm_home
    on
        r.upstream_source = 'fntr'
        and r.championship_id = rm_home.championship_id
        and r.discipline_id = rm_home.discipline_id
        and r.home_team_id = rm_home.team_id
        and r.home_player_1_id = rm_home.player_id
left join fntr_team_rosters as rm_away
    on
        r.upstream_source = 'fntr'
        and r.championship_id = rm_away.championship_id
        and r.discipline_id = rm_away.discipline_id
        and r.away_team_id = rm_away.team_id
        and r.away_player_1_id = rm_away.player_id
where
    r.is_team_rubber
    and r.game_state = 'Finished'
    and (
        t.tie_id is null
        or r.home_team_id is distinct from t.home_team_id
        or r.away_team_id is distinct from t.away_team_id
        or (
            r.upstream_source = 'fntr'
            and r.home_player_1_id is not null
            and rm_home.player_id is null
        )
        or (
            r.upstream_source = 'fntr'
            and r.away_player_1_id is not null
            and rm_away.player_id is null
        )
    )
