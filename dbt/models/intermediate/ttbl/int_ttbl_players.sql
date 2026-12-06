{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-TTBL player profile table (1 row per unique TTBL human).
-- Consolidates attributes across all league_player_ids and merged
-- permanent_player_ids belonging to the same canonical_ttbl_player_id.
with joined as (
    select
        m.canonical_ttbl_player_id,
        m.ttbl_player_sk,
        m.league_player_id,
        m.permanent_player_id,
        p.league,
        p.season,
        p.is_redirected_profile,
        p.fetched_at,
        p.first_name,
        p.last_name,
        p.full_name,
        p.dob,
        p.nationality,
        p.nationality_secondary,
        p.hand,
        p.grip,
        p.role,
        p.height_cm,
        p.weight_kg,
        p.qttr_value,
        p.world_rank,
        p.wtt_id,
        p.league_team_id,
        p.permanent_team_id,
        p.team_name,
        p.outfitter_company,
        p.outfitter_website,
        p.outfitter_link,
        p.image_url,
        p.action_image_url,
        p.instagram_link,
        p.youtube_link,
        p.website_link
    from {{ ref('int_ttbl_player_id_map') }} as m
    inner join {{ ref('stg_ttbl__players') }} as p
        on m.league_player_id = p.league_player_id
),

latest_row as (
    select distinct on (canonical_ttbl_player_id)
        canonical_ttbl_player_id,
        ttbl_player_sk,
        first_name,
        last_name,
        full_name,
        role as latest_role,
        league_team_id as latest_league_team_id,
        permanent_team_id as latest_permanent_team_id,
        team_name as latest_team_name
    from joined
    order by
        canonical_ttbl_player_id asc,
        season desc,
        (league = 'Bundesliga') desc,
        (permanent_player_id = canonical_ttbl_player_id) desc,
        is_redirected_profile asc,
        fetched_at desc,
        league_player_id asc
),

consolidated as (
    select
        canonical_ttbl_player_id,
        (
            array_agg(
                dob
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where dob is not null)
        )[1] as dob,
        (
            array_agg(
                nationality
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where nationality is not null)
        )[1] as nationality,
        (
            array_agg(
                nationality_secondary
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where nationality_secondary is not null)
        )[1] as nationality_secondary,
        (
            array_agg(
                hand
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where hand is not null)
        )[1] as hand,
        (
            array_agg(
                grip
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where grip is not null)
        )[1] as grip,
        (
            array_agg(
                height_cm
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where height_cm is not null)
        )[1] as height_cm,
        (
            array_agg(
                weight_kg
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where weight_kg is not null)
        )[1] as weight_kg,
        (
            array_agg(
                qttr_value
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where qttr_value is not null)
        )[1] as latest_qttr_value,
        min(world_rank) as best_world_rank,
        (
            array_agg(
                wtt_id
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where wtt_id is not null)
        )[1] as wtt_id,
        (
            array_agg(
                outfitter_company
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where outfitter_company is not null)
        )[1] as latest_outfitter_company,
        (
            array_agg(
                outfitter_website
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where outfitter_website is not null)
        )[1] as latest_outfitter_website,
        (
            array_agg(
                outfitter_link
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where outfitter_link is not null)
        )[1] as latest_outfitter_link,
        (
            array_agg(
                image_url
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where image_url is not null)
        )[1] as image_url,
        (
            array_agg(
                action_image_url
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where action_image_url is not null)
        )[1] as action_image_url,
        (
            array_agg(
                instagram_link
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where instagram_link is not null)
        )[1] as instagram_link,
        (
            array_agg(
                youtube_link
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where youtube_link is not null)
        )[1] as youtube_link,
        (
            array_agg(
                website_link
                order by
                    season desc,
                    (league = 'Bundesliga') desc,
                    is_redirected_profile asc,
                    fetched_at desc,
                    league_player_id asc
            ) filter (where website_link is not null)
        )[1] as website_link,
        count(distinct permanent_player_id)::integer as permanent_id_count,
        count(distinct league_player_id)::integer as league_id_count
    from joined
    group by canonical_ttbl_player_id
)

select
    lr.canonical_ttbl_player_id,
    lr.ttbl_player_sk,
    lr.first_name,
    lr.last_name,
    lr.full_name,
    'M'::text as gender,
    c.dob,
    c.nationality,
    c.nationality_secondary,
    c.hand,
    c.grip,
    lr.latest_role,
    c.height_cm,
    c.weight_kg,
    c.latest_qttr_value,
    c.best_world_rank,
    c.wtt_id,
    lr.latest_league_team_id,
    lr.latest_permanent_team_id,
    lr.latest_team_name,
    c.latest_outfitter_company,
    c.latest_outfitter_website,
    c.latest_outfitter_link,
    c.image_url,
    c.action_image_url,
    c.instagram_link,
    c.youtube_link,
    c.website_link,
    c.permanent_id_count,
    c.league_id_count
from latest_row as lr
inner join consolidated as c
    on lr.canonical_ttbl_player_id = c.canonical_ttbl_player_id
