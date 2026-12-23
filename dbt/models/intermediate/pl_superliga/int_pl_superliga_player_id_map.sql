{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every known per-season Polish PZTS player_id (from
-- stg_pl_superliga__players and Finished stg_pl_superliga__rubbers) to one
-- canonical intra-league player ID and deterministic source surrogate key
-- (pl_superliga_player_sk).
--
-- PZTS mints a fresh zawodnik_id every season. Stage 1 applies guarded
-- intra-league cross-season stitching strictly across different seasons
-- (<= 1 raw ID per season on exact non-null (gender, folded_sorted_tokens,
-- country_code, birth_year), choosing numeric min(player_id_num)::text so
-- canonical IDs stay stable as future seasons arrive, and respecting any
-- split dismissals in review_dismissals). Stage 2 overlays manual
-- pl_superliga -> pl_superliga merges from player_identity_overrides.
with known_players as (
    select player_id
    from {{ ref('stg_pl_superliga__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_pl_superliga__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_1_id is not null

    union

    select home_player_2_id as player_id
    from {{ ref('stg_pl_superliga__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_2_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_pl_superliga__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_1_id is not null

    union

    select away_player_2_id as player_id
    from {{ ref('stg_pl_superliga__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_2_id is not null
),

manual_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'pl_superliga'
        and target_source_system = 'pl_superliga'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
        and nullif(btrim(source_player_id), '') <> nullif(btrim(target_source_player_id), '')
),

split_dismissals as (
    select distinct nullif(btrim(item_key), '') as player_id
    from {{ ref('review_dismissals') }}
    where
        check_name = 'pl_superliga_auto_stitch_split'
        and source_system = 'pl_superliga'
        and nullif(btrim(item_key), '') is not null
),

player_keys_base as (
    select
        kp.player_id,
        case
            when kp.player_id ~ '^[1-9][0-9]*$' and char_length(kp.player_id) <= 18
                then kp.player_id::bigint
        end as player_id_num,
        p.season,
        case p.gender
            when 'men' then 'M'
            when 'women' then 'F'
        end as gender,
        case
            when nullif(btrim(p.player_name), '') is not null
                then nullif({{ normalize_player_name_tokens('p.player_name') }}, '')
        end as sorted_tokens,
        nullif(btrim(p.country_code), '') as country_code,
        p.birth_year,
        (sd.player_id is not null) as is_split_dismissed,
        mm.target_player_id as direct_manual_target_id
    from known_players as kp
    left join {{ ref('stg_pl_superliga__players') }} as p
        on kp.player_id = p.player_id
    left join split_dismissals as sd
        on kp.player_id = sd.player_id
    left join manual_merges as mm
        on kp.player_id = mm.source_player_id
),

intra_group_manual_targets as (
    select distinct tgt.player_id
    from manual_merges as mm
    inner join player_keys_base as src
        on mm.source_player_id = src.player_id
    inner join player_keys_base as tgt
        on mm.target_player_id = tgt.player_id
    where
        src.gender is not null
        and src.sorted_tokens is not null
        and src.country_code is not null
        and src.birth_year is not null
        and src.gender = tgt.gender
        and src.sorted_tokens = tgt.sorted_tokens
        and src.country_code = tgt.country_code
        and src.birth_year = tgt.birth_year
),

player_keys as (
    select
        pkb.*,
        (igmt.player_id is not null) as is_intra_group_manual_target
    from player_keys_base as pkb
    left join intra_group_manual_targets as igmt
        on pkb.player_id = igmt.player_id
),

per_season_counts as (
    select
        gender,
        sorted_tokens,
        country_code,
        birth_year,
        season,
        count(*) as season_row_count
    from player_keys
    where
        player_id_num is not null
        and season is not null
        and gender is not null
        and sorted_tokens is not null
        and country_code is not null
        and birth_year is not null
    group by
        gender,
        sorted_tokens,
        country_code,
        birth_year,
        season
),

key_season_max as (
    select
        gender,
        sorted_tokens,
        country_code,
        birth_year,
        max(season_row_count) as max_in_one_season
    from per_season_counts
    group by
        gender,
        sorted_tokens,
        country_code,
        birth_year
),

stitch_groups as (
    select
        pk.gender,
        pk.sorted_tokens,
        pk.country_code,
        pk.birth_year,
        count(*) as key_row_count,
        min(pk.player_id_num)::text as oldest_player_id,
        ksm.max_in_one_season,
        bool_or(pk.is_split_dismissed) as has_split_dismissal,
        count(distinct pk.direct_manual_target_id) as distinct_manual_targets
    from player_keys as pk
    inner join key_season_max as ksm
        on
            pk.gender = ksm.gender
            and pk.sorted_tokens = ksm.sorted_tokens
            and pk.country_code = ksm.country_code
            and pk.birth_year = ksm.birth_year
    where
        pk.player_id_num is not null
        and pk.season is not null
    group by
        pk.gender,
        pk.sorted_tokens,
        pk.country_code,
        pk.birth_year,
        ksm.max_in_one_season
),

stage1_auto as (
    select
        pk.player_id,
        case
            when
                sg.key_row_count > 1
                and sg.max_in_one_season = 1
                and not sg.has_split_dismissal
                and sg.distinct_manual_targets <= 1
                and not pk.is_intra_group_manual_target
                and (
                    pk.direct_manual_target_id is null
                    or pk.player_id = sg.oldest_player_id
                )
                then sg.oldest_player_id
            else pk.player_id
        end as auto_canonical_id,
        coalesce(
            (
                sg.key_row_count > 1
                and sg.max_in_one_season = 1
                and not sg.has_split_dismissal
                and sg.distinct_manual_targets <= 1
                and not pk.is_intra_group_manual_target
                and (
                    pk.direct_manual_target_id is null
                    or pk.player_id = sg.oldest_player_id
                )
                and sg.oldest_player_id <> pk.player_id
            ),
            false
        ) as is_auto_stitched
    from player_keys as pk
    left join stitch_groups as sg
        on
            pk.gender = sg.gender
            and pk.sorted_tokens = sg.sorted_tokens
            and pk.country_code = sg.country_code
            and pk.birth_year = sg.birth_year
),

manual_merges_resolved as (
    select
        mm.source_player_id,
        coalesce(tgt.auto_canonical_id, mm.target_player_id) as target_canonical_id
    from manual_merges as mm
    left join stage1_auto as tgt
        on mm.target_player_id = tgt.player_id
),

resolved as (
    select
        s1.player_id,
        case
            when
                m_raw.target_canonical_id is not null
                and m_raw.target_canonical_id <> s1.player_id
                then m_raw.target_canonical_id
            when
                m_grp.target_canonical_id is not null
                and m_grp.target_canonical_id <> s1.player_id
                then m_grp.target_canonical_id
            else s1.auto_canonical_id
        end as canonical_pl_superliga_player_id,
        case
            when
                (
                    m_raw.target_canonical_id is not null
                    and m_raw.target_canonical_id <> s1.player_id
                )
                or (
                    m_grp.target_canonical_id is not null
                    and m_grp.target_canonical_id <> s1.player_id
                )
                then 'manual_override'
            when s1.is_auto_stitched then 'auto_cross_season'
            else 'direct'
        end as resolution_method
    from stage1_auto as s1
    left join manual_merges_resolved as m_raw
        on s1.player_id = m_raw.source_player_id
    left join manual_merges_resolved as m_grp
        on
            s1.auto_canonical_id = m_grp.source_player_id
            and s1.auto_canonical_id <> s1.player_id
)

select
    player_id,
    canonical_pl_superliga_player_id,
    {{ source_player_sk("'pl_superliga'", 'canonical_pl_superliga_player_id') }}
        as pl_superliga_player_sk,
    (canonical_pl_superliga_player_id <> player_id) as is_merged_player_id,
    resolution_method
from resolved
