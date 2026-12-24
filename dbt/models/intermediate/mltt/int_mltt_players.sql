{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-MLTT player profile table (1 row per canonical_mltt_player_id).
-- Consolidates canonical name, gender, spindex_id, coupled (citizenship,
-- country_code), playing hand, latest MLTT rating, coupled latest team fields,
-- and deduplicated Finished rubber and season counts across merged UUIDs.
with joined as (
    select
        m.canonical_mltt_player_id,
        m.mltt_player_sk,
        m.player_id,
        p.spindex_id,
        p.player_name,
        p.gender,
        p.citizenship,
        p.country_code,
        p.residence,
        p.playing_hand,
        p.us_eligible,
        p.latest_mltt_rating,
        p.latest_team_id,
        p.latest_team_name,
        p.latest_team_region,
        p.first_season_number,
        p.latest_season_number,
        p.latest_match_date
    from {{ ref('int_mltt_player_id_map') }} as m
    inner join {{ ref('stg_mltt__players') }} as p
        on m.player_id = p.player_id
),

latest_country as (
    select distinct on (canonical_mltt_player_id)
        canonical_mltt_player_id,
        citizenship,
        country_code
    from joined
    where citizenship is not null
    order by
        canonical_mltt_player_id asc,
        latest_season_number desc nulls last,
        latest_match_date desc nulls last,
        (player_id = canonical_mltt_player_id) desc,
        citizenship asc,
        player_id asc
),

latest_team as (
    select distinct on (canonical_mltt_player_id)
        canonical_mltt_player_id,
        latest_team_id,
        latest_team_name,
        latest_team_region
    from joined
    where latest_team_id is not null
    order by
        canonical_mltt_player_id asc,
        latest_season_number desc nulls last,
        latest_match_date desc nulls last,
        (player_id = canonical_mltt_player_id) desc,
        latest_team_name asc,
        player_id asc
),

finished_appearances as (
    select
        m.canonical_mltt_player_id,
        r.season_id,
        r.discipline
    from {{ ref('stg_mltt__rubbers') }} as r
    inner join {{ ref('int_mltt_player_id_map') }} as m
        on r.home_player_1_id = m.player_id
    where r.game_state = 'Finished'

    union all

    select
        m.canonical_mltt_player_id,
        r.season_id,
        r.discipline
    from {{ ref('stg_mltt__rubbers') }} as r
    inner join {{ ref('int_mltt_player_id_map') }} as m
        on r.home_player_2_id = m.player_id
    where r.game_state = 'Finished'

    union all

    select
        m.canonical_mltt_player_id,
        r.season_id,
        r.discipline
    from {{ ref('stg_mltt__rubbers') }} as r
    inner join {{ ref('int_mltt_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
    where r.game_state = 'Finished'

    union all

    select
        m.canonical_mltt_player_id,
        r.season_id,
        r.discipline
    from {{ ref('stg_mltt__rubbers') }} as r
    inner join {{ ref('int_mltt_player_id_map') }} as m
        on r.away_player_2_id = m.player_id
    where r.game_state = 'Finished'
),

appearance_counts as (
    select
        canonical_mltt_player_id,
        count(distinct season_id)::integer as season_count,
        count(*) filter (where discipline = 'singles')::integer as singles_rubbers_played,
        count(*) filter (where discipline = 'doubles')::integer as doubles_rubbers_played
    from finished_appearances
    group by canonical_mltt_player_id
),

compiled as (
    select
        canonical_mltt_player_id,
        min(mltt_player_sk) as mltt_player_sk,
        (
            array_agg(
                player_name
                order by
                    (player_id = canonical_mltt_player_id) desc,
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
                    (player_id = canonical_mltt_player_id) desc,
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    gender asc,
                    player_id asc
            ) filter (where gender is not null)
        )[1] as gender,
        (
            array_agg(
                spindex_id
                order by
                    (player_id = canonical_mltt_player_id) desc,
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    spindex_id asc,
                    player_id asc
            ) filter (where spindex_id is not null)
        )[1] as spindex_id,
        (
            array_agg(
                playing_hand
                order by
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    (player_id = canonical_mltt_player_id) desc,
                    playing_hand asc,
                    player_id asc
            ) filter (where playing_hand is not null)
        )[1] as hand,
        (
            array_agg(
                residence
                order by
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    (player_id = canonical_mltt_player_id) desc,
                    residence asc,
                    player_id asc
            ) filter (where residence is not null)
        )[1] as residence,
        (
            array_agg(
                us_eligible
                order by
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    (player_id = canonical_mltt_player_id) desc,
                    us_eligible asc,
                    player_id asc
            ) filter (where us_eligible is not null)
        )[1] as us_eligible,
        (
            array_agg(
                latest_mltt_rating
                order by
                    latest_season_number desc nulls last,
                    latest_match_date desc nulls last,
                    (player_id = canonical_mltt_player_id) desc,
                    latest_mltt_rating asc,
                    player_id asc
            ) filter (where latest_mltt_rating is not null)
        )[1] as latest_mltt_rating,
        min(first_season_number)::integer as first_season_number,
        max(latest_season_number)::integer as latest_season_number,
        max(latest_match_date) as latest_match_date,
        count(distinct player_id)::integer as source_id_count
    from joined
    group by canonical_mltt_player_id
)

select
    c.canonical_mltt_player_id,
    c.mltt_player_sk,
    c.full_name,
    c.gender,
    c.spindex_id,
    lc.citizenship,
    lc.country_code,
    c.hand,
    c.residence,
    c.us_eligible,
    c.latest_mltt_rating,
    lt.latest_team_id,
    lt.latest_team_name,
    lt.latest_team_region,
    c.first_season_number,
    c.latest_season_number,
    c.latest_match_date,
    coalesce(ac.season_count, 0)::integer as season_count,
    coalesce(ac.singles_rubbers_played, 0)::integer as singles_rubbers_played,
    coalesce(ac.doubles_rubbers_played, 0)::integer as doubles_rubbers_played,
    c.source_id_count
from compiled as c
left join latest_country as lc
    on c.canonical_mltt_player_id = lc.canonical_mltt_player_id
left join latest_team as lt
    on c.canonical_mltt_player_id = lt.canonical_mltt_player_id
left join appearance_counts as ac
    on c.canonical_mltt_player_id = ac.canonical_mltt_player_id
