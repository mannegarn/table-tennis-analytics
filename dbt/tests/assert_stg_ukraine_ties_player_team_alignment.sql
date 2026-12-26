{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Ukraine team rubber has a player on side A/X who does not belong to competitorAId/competitorXId; inspect isReversed or team roster alignment.'
}}) }}

-- Verify every team rubber playerAId belongs to home_competitor_id and
-- playerXId belongs to away_competitor_id, guaranteeing fct_team_rubber_results
-- side 1 / side 2 alignment across all Ukrainian team ties.
with roster_members as (
    select distinct
        t.tournament_slug,
        nullif(btrim(comp.value ->> 'id'), '') as competitor_id,
        nullif(btrim(pl.value ->> 'id'), '') as player_id
    from {{ ref('stg_ukraine__tournaments') }} as t
    inner join {{ source('ukraine', 'tournaments_raw') }} as tr
        on t.tournament_slug = tr.tournament_slug
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tr.payload -> 'competitors') = 'array'
                    then tr.payload -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(comp.value) = 'object'
                    and jsonb_typeof(comp.value -> 'players') = 'array'
                    then comp.value -> 'players'
                else '[]'::jsonb
            end
        ) as pl (value)
    where
        t.is_team_tournament
        and jsonb_typeof(pl.value) = 'object'
)

select
    r.rubber_id,
    r.tournament_slug,
    r.match_date_local as match_date,
    r.home_player_1_name,
    r.away_player_1_name,
    r.is_reversed,
    case
        when
            r.home_player_1_id is not null
            and rm_home.player_id is null
            then 'home_player_not_on_home_team'
        when
            r.away_player_1_id is not null
            and rm_away.player_id is null
            then 'away_player_not_on_away_team'
    end as violation
from {{ ref('stg_ukraine__rubbers') }} as r
left join roster_members as rm_home
    on
        r.tournament_slug = rm_home.tournament_slug
        and r.home_competitor_id = rm_home.competitor_id
        and r.home_player_1_id = rm_home.player_id
left join roster_members as rm_away
    on
        r.tournament_slug = rm_away.tournament_slug
        and r.away_competitor_id = rm_away.competitor_id
        and r.away_player_1_id = rm_away.player_id
where
    r.is_team_rubber
    and r.game_state = 'Finished'
    and (
        (r.home_player_1_id is not null and rm_home.player_id is null)
        or (r.away_player_1_id is not null and rm_away.player_id is null)
    )
