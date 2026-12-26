{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-UTT player profile table (1 row per canonical_utt_player_id,
-- strictly scoped to Finished singles players). Consolidates canonical name,
-- slot-inferred gender, latest franchise team name (for Review UI), and
-- deduplicated Finished singles counts across merged Strapi documentIds.
with joined as (
    select
        m.canonical_utt_player_id,
        m.utt_player_sk,
        m.player_id,
        p.player_name,
        p.gender,
        p.latest_team_name,
        p.first_season_number,
        p.latest_season_number,
        p.latest_match_date
    from {{ ref('int_utt_player_id_map') }} as m
    inner join {{ ref('stg_utt__players') }} as p
        on m.player_id = p.player_id
),

latest_team as (
    select distinct on (canonical_utt_player_id)
        canonical_utt_player_id,
        latest_team_name
    from joined
    where latest_team_name is not null
    order by
        canonical_utt_player_id asc,
        latest_season_number desc nulls last,
        latest_match_date desc nulls last,
        (player_id = canonical_utt_player_id) desc,
        latest_team_name asc,
        player_id asc
),

finished_appearances as (
    select
        m.canonical_utt_player_id,
        r.season_number
    from {{ ref('stg_utt__rubbers') }} as r
    inner join {{ ref('int_utt_player_id_map') }} as m
        on r.home_player_1_id = m.player_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'

    union all

    select
        m.canonical_utt_player_id,
        r.season_number
    from {{ ref('stg_utt__rubbers') }} as r
    inner join {{ ref('int_utt_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
),

appearance_counts as (
    select
        canonical_utt_player_id,
        count(distinct season_number)::integer as season_count,
        count(*)::integer as singles_rubbers_played
    from finished_appearances
    group by canonical_utt_player_id
),

compiled as (
    select
        canonical_utt_player_id,
        min(utt_player_sk) as utt_player_sk,
        (
            array_agg(
                player_name
                order by
                    (player_id = canonical_utt_player_id) desc,
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    player_name asc,
                    player_id asc
            ) filter (where player_name is not null)
        )[1] as full_name,
        (
            array_agg(
                gender
                order by
                    (player_id = canonical_utt_player_id) desc,
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    gender asc,
                    player_id asc
            ) filter (where gender is not null)
        )[1] as gender,
        min(first_season_number)::smallint as first_season_number,
        max(latest_season_number)::smallint as latest_season_number,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_utt_player_id
)

select
    c.canonical_utt_player_id,
    c.utt_player_sk,
    c.full_name,
    c.gender,
    null::text as country_code,
    null::date as dob,
    lt.latest_team_name,
    c.first_season_number,
    c.latest_season_number,
    c.latest_match_date,
    coalesce(ac.season_count, 0)::integer as season_count,
    coalesce(ac.singles_rubbers_played, 0)::integer as singles_rubbers_played,
    c.source_id_count
from compiled as c
left join latest_team as lt
    on c.canonical_utt_player_id = lt.canonical_utt_player_id
left join appearance_counts as ac
    on c.canonical_utt_player_id = ac.canonical_utt_player_id
