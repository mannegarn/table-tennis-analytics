{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-T.League player table (1 row per canonical_tleague_player_id).
-- Consolidates bio attributes from stg_tleague__players with match appearance
-- fallbacks (name_ja, gender, latest team) so the 9 single-season players
-- without a tleague.jp bio page remain linked cleanly to their matches.
with rubber_appearances as (
    select
        m.canonical_tleague_player_id,
        r.season,
        r.season_start_year,
        r.gender,
        r.home_team_slug as team_slug,
        r.home_player_1_name_ja as name_ja,
        r.match_date_local,
        r.tie_id
    from {{ ref('stg_tleague__rubbers') }} as r
    inner join {{ ref('int_tleague_player_id_map') }} as m
        on r.home_player_1_id = m.player_id
    where
        r.game_state = 'Finished'
        and r.home_player_1_id is not null

    union all

    select
        m.canonical_tleague_player_id,
        r.season,
        r.season_start_year,
        r.gender,
        r.home_team_slug as team_slug,
        r.home_player_2_name_ja as name_ja,
        r.match_date_local,
        r.tie_id
    from {{ ref('stg_tleague__rubbers') }} as r
    inner join {{ ref('int_tleague_player_id_map') }} as m
        on r.home_player_2_id = m.player_id
    where
        r.game_state = 'Finished'
        and r.home_player_2_id is not null

    union all

    select
        m.canonical_tleague_player_id,
        r.season,
        r.season_start_year,
        r.gender,
        r.away_team_slug as team_slug,
        r.away_player_1_name_ja as name_ja,
        r.match_date_local,
        r.tie_id
    from {{ ref('stg_tleague__rubbers') }} as r
    inner join {{ ref('int_tleague_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
    where
        r.game_state = 'Finished'
        and r.away_player_1_id is not null

    union all

    select
        m.canonical_tleague_player_id,
        r.season,
        r.season_start_year,
        r.gender,
        r.away_team_slug as team_slug,
        r.away_player_2_name_ja as name_ja,
        r.match_date_local,
        r.tie_id
    from {{ ref('stg_tleague__rubbers') }} as r
    inner join {{ ref('int_tleague_player_id_map') }} as m
        on r.away_player_2_id = m.player_id
    where
        r.game_state = 'Finished'
        and r.away_player_2_id is not null
),

latest_appearance as (
    select distinct on (canonical_tleague_player_id)
        canonical_tleague_player_id,
        gender as appearance_gender,
        name_ja as appearance_name_ja,
        team_slug as appearance_team_slug,
        season as appearance_season
    from rubber_appearances
    order by
        canonical_tleague_player_id asc,
        season_start_year desc,
        match_date_local desc nulls last,
        tie_id::integer desc
),

profile_joined as (
    select
        m.canonical_tleague_player_id,
        m.tleague_player_sk,
        m.player_id,
        p.season,
        p.season_start_year,
        p.profile_source_season,
        p.name_ja,
        p.name_en,
        p.back_name,
        p.jersey_number,
        p.team_slug,
        p.team_name_ja,
        t.gender as team_gender,
        p.dob,
        p.height_cm,
        p.nationality_ja,
        p.country_code,
        p.birthplace_ja,
        p.play_style_ja,
        p.hand,
        p.grip,
        p.style,
        p.world_ranking,
        p.best_world_ranking,
        p.head_shot_url,
        p.fetched_at
    from {{ ref('int_tleague_player_id_map') }} as m
    left join {{ ref('stg_tleague__players') }} as p
        on m.player_id = p.player_id
    left join {{ ref('stg_tleague__teams') }} as t
        on p.team_slug = t.team_slug
),

best_profile as (
    select distinct on (canonical_tleague_player_id)
        canonical_tleague_player_id,
        tleague_player_sk,
        (name_ja is not null) as has_profile,
        season as latest_profile_season,
        profile_source_season,
        name_ja as profile_name_ja,
        name_en,
        back_name,
        jersey_number,
        team_slug as profile_team_slug,
        team_name_ja as profile_team_name_ja,
        team_gender,
        dob,
        height_cm,
        nationality_ja,
        country_code,
        birthplace_ja,
        play_style_ja,
        hand,
        grip,
        style,
        world_ranking,
        best_world_ranking,
        head_shot_url
    from profile_joined
    order by
        canonical_tleague_player_id asc,
        (name_ja is null) asc,
        (player_id = canonical_tleague_player_id) desc,
        season_start_year desc nulls last,
        fetched_at desc nulls last,
        player_id asc
),

id_counts as (
    select
        canonical_tleague_player_id,
        count(distinct player_id)::integer as source_id_count
    from {{ ref('int_tleague_player_id_map') }}
    group by canonical_tleague_player_id
)

select
    bp.canonical_tleague_player_id,
    bp.tleague_player_sk,
    bp.has_profile,
    coalesce(bp.name_en, bp.profile_name_ja, la.appearance_name_ja) as full_name,
    coalesce(bp.profile_name_ja, la.appearance_name_ja) as name_ja,
    bp.name_en,
    bp.back_name,
    case
        when coalesce(la.appearance_gender, bp.team_gender) = 'M' then 'M'
        when coalesce(la.appearance_gender, bp.team_gender) = 'W' then 'F'
        when left(bp.canonical_tleague_player_id, 1) = '1' then 'M'
        when left(bp.canonical_tleague_player_id, 1) = '3' then 'F'
    end as gender,
    bp.dob,
    bp.nationality_ja,
    bp.country_code,
    bp.birthplace_ja,
    bp.play_style_ja,
    bp.hand,
    bp.grip,
    bp.style,
    bp.height_cm,
    bp.world_ranking,
    bp.best_world_ranking,
    coalesce(bp.profile_team_slug, la.appearance_team_slug) as latest_team_slug,
    coalesce(bp.profile_team_name_ja, tm.team_name_ja) as latest_team_name_ja,
    coalesce(bp.latest_profile_season, la.appearance_season) as latest_season,
    bp.profile_source_season,
    bp.jersey_number,
    bp.head_shot_url,
    ic.source_id_count
from best_profile as bp
left join latest_appearance as la
    on bp.canonical_tleague_player_id = la.canonical_tleague_player_id
left join {{ ref('stg_tleague__teams') }} as tm
    on coalesce(bp.profile_team_slug, la.appearance_team_slug) = tm.team_slug
inner join id_counts as ic
    on bp.canonical_tleague_player_id = ic.canonical_tleague_player_id
