{{ config(
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk)",
        "analyze {{ this }}",
    ],
) }}

-- For every senior singles match inside a team match: did each player's team
-- win that team match? 1 row per match_sk. A player can win their own match
-- while the team loses. A team match shows up once per singles match in it, so
-- count it by (event_sk, parent_document_code).
with rubbers as (
    select
        f.match_sk,
        f.event_sk,
        f.source_system,
        f.parent_document_code,
        t.winner_side,
        case
            when f.source_system <> 'wtt' then '1'
            when
                f.p1_country_code = t.team_1_code and f.p2_country_code = t.team_2_code
                then '1'
            when
                f.p1_country_code = t.team_2_code and f.p2_country_code = t.team_1_code
                then '2'
        end as p1_side
    from {{ ref('fct_senior_singles_matches') }} as f
    left join {{ ref('int_team_match_results') }} as t
        on
            f.source_system = t.source_system
            and f.source_event_id = t.source_event_id
            and f.parent_document_code = t.parent_document_code
    where f.is_team_rubber
)

select
    match_sk,
    event_sk,
    source_system,
    parent_document_code,
    case
        when p1_side is null or winner_side is null then null
        when winner_side = 'draw' then 'D'
        when winner_side = p1_side then 'W'
        else 'L'
    end as p1_team_result,
    case
        when p1_side is null or winner_side is null then null
        when winner_side = 'draw' then 'D'
        when winner_side = p1_side then 'L'
        else 'W'
    end as p2_team_result
from rubbers
