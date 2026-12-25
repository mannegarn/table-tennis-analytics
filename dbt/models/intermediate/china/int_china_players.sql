{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-China player table (1 row per canonical_china_player_id).
-- Consolidates source IDs merged explicitly via corrections.player_identity
-- (for example linking a zh.wikipedia.org player to their tabletennis.media
-- profile) while keeping unlinked IDs strictly separate. Preserves exact DOB
-- from tabletennis.media profiles for exact_name_country_dob matching in
-- int_player_identity, and exposes name_en = NULL for Chinese-only rows so
-- Latin token matching only runs on Latin names.
with mapped_slots as (
    select
        m.canonical_china_player_id,
        m.china_player_sk,
        m.player_id,
        p.upstream_source,
        p.player_name,
        p.player_name_zh,
        p.player_slug,
        p.gender,
        p.country_code,
        p.team_name,
        p.dob,
        p.height_cm,
        p.hand,
        p.grip,
        p.style,
        p.latest_season
    from {{ ref('int_china_player_id_map') }} as m
    left join {{ ref('stg_china__players') }} as p
        on m.player_id = p.source_player_id
),

best_identity as (
    select distinct on (canonical_china_player_id)
        canonical_china_player_id,
        china_player_sk,
        player_name as full_name,
        gender,
        upstream_source
    from mapped_slots
    order by
        canonical_china_player_id asc,
        (player_name is not null) desc,
        (gender is not null) desc,
        (player_id = canonical_china_player_id) desc,
        (player_name ~ '[A-Za-z]') desc nulls last,
        (dob is not null) desc,
        latest_season desc nulls last,
        player_id asc
),

best_name_en as (
    select distinct on (canonical_china_player_id)
        canonical_china_player_id,
        player_name as name_en
    from mapped_slots
    where player_name ~ '[A-Za-z]'
    order by
        canonical_china_player_id asc,
        (player_id = canonical_china_player_id) desc,
        (player_slug is not null) desc,
        latest_season desc nulls last,
        player_id asc
),

best_name_zh as (
    select distinct on (canonical_china_player_id)
        canonical_china_player_id,
        player_name_zh as name_zh
    from mapped_slots
    where player_name_zh is not null
    order by
        canonical_china_player_id asc,
        (upstream_source = 'zh_wikipedia') desc,
        (player_id = canonical_china_player_id) desc,
        latest_season desc nulls last,
        player_id asc
),

best_bio as (
    select distinct on (canonical_china_player_id)
        canonical_china_player_id,
        dob,
        height_cm,
        hand,
        grip,
        style,
        player_slug
    from mapped_slots
    where
        dob is not null
        or height_cm is not null
        or hand is not null
        or grip is not null
        or style is not null
        or player_slug is not null
    order by
        canonical_china_player_id asc,
        (dob is not null) desc,
        (player_slug is not null) desc,
        (player_id = canonical_china_player_id) desc,
        latest_season desc nulls last,
        player_id asc
),

best_country as (
    select distinct on (canonical_china_player_id)
        canonical_china_player_id,
        country_code
    from mapped_slots
    where country_code is not null
    order by
        canonical_china_player_id asc,
        (player_slug is not null) desc,
        (player_id = canonical_china_player_id) desc,
        latest_season desc nulls last,
        player_id asc
),

latest_team as (
    select distinct on (canonical_china_player_id)
        canonical_china_player_id,
        team_name as latest_team_name
    from mapped_slots
    where team_name is not null
    order by
        canonical_china_player_id asc,
        latest_season desc nulls last,
        (player_id = canonical_china_player_id) desc,
        player_id asc
),

slot_stats as (
    select
        canonical_china_player_id,
        count(distinct player_id)::integer as source_id_count,
        min(latest_season)::smallint as first_season,
        max(latest_season)::smallint as latest_season
    from mapped_slots
    group by canonical_china_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.home_player_1_id,
        r.away_player_1_id,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                case
                    when r.is_default_upstream then r.result_suffix
                    when
                        r.match_format = 'fixed_3_games'
                        and coalesce(
                            case
                                when
                                    nullif(btrim(o.overall_scores), '')
                                    ~ '^[0-9]+-[0-9]+$'
                                    and char_length(
                                        split_part(btrim(o.overall_scores), '-', 1)
                                    ) <= 5
                                    and split_part(
                                        btrim(o.overall_scores), '-', 1
                                    )::integer <= 32767
                                    then split_part(
                                        btrim(o.overall_scores), '-', 1
                                    )::smallint
                            end,
                            r.home_games_won
                        )
                        = coalesce(
                            case
                                when
                                    nullif(btrim(o.overall_scores), '')
                                    ~ '^[0-9]+-[0-9]+$'
                                    and char_length(
                                        split_part(btrim(o.overall_scores), '-', 2)
                                    ) <= 5
                                    and split_part(
                                        btrim(o.overall_scores), '-', 2
                                    )::integer <= 32767
                                    then split_part(
                                        btrim(o.overall_scores), '-', 2
                                    )::smallint
                            end,
                            r.away_games_won
                        )
                        and coalesce(
                            case
                                when
                                    nullif(btrim(o.overall_scores), '')
                                    ~ '^[0-9]+-[0-9]+$'
                                    and char_length(
                                        split_part(btrim(o.overall_scores), '-', 1)
                                    ) <= 5
                                    and split_part(
                                        btrim(o.overall_scores), '-', 1
                                    )::integer <= 32767
                                    then split_part(
                                        btrim(o.overall_scores), '-', 1
                                    )::smallint
                            end,
                            r.home_games_won
                        ) > 0
                        then 'DRAW'
                    else 'PLAYED'
                end
            )
        ) as effective_result_code
    from {{ ref('stg_china__rubbers') }} as r
    left join {{ ref('china_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_china_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_china_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_china_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_china_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_china_player_id,
        count(*) filter (
            where effective_result_code in ('PLAYED', 'DRAW')
        )::integer as singles_matches_played,
        count(*)::integer as singles_matches_total
    from rubber_appearances
    group by canonical_china_player_id
)

select
    bi.canonical_china_player_id,
    bi.china_player_sk,
    coalesce(bne.name_en, bi.full_name) as full_name,
    bne.name_en,
    bnz.name_zh,
    bi.gender,
    bc.country_code,
    bb.dob,
    bb.height_cm,
    bb.hand,
    bb.grip,
    bb.style,
    bb.player_slug,
    lt.latest_team_name,
    ss.first_season,
    ss.latest_season,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    ss.source_id_count
from best_identity as bi
left join best_name_en as bne
    on bi.canonical_china_player_id = bne.canonical_china_player_id
left join best_name_zh as bnz
    on bi.canonical_china_player_id = bnz.canonical_china_player_id
left join best_bio as bb
    on bi.canonical_china_player_id = bb.canonical_china_player_id
left join best_country as bc
    on bi.canonical_china_player_id = bc.canonical_china_player_id
left join latest_team as lt
    on bi.canonical_china_player_id = lt.canonical_china_player_id
inner join slot_stats as ss
    on bi.canonical_china_player_id = ss.canonical_china_player_id
left join match_counts as mc
    on bi.canonical_china_player_id = mc.canonical_china_player_id
