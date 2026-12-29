{{ config(severity='warn') }}

-- Surface unmerged cross-league player clusters sharing the same gender and
-- either folded sorted name tokens, space-stripped Japanese kanji name
-- (source_name_ja), (dob, IOC country), warn-only (gender, dob) when either
-- side has source_country_code_ioc IS NULL, or same-country fuzzy/subset name
-- across any member, rolled up strictly to root anchors (1 row per cluster
-- pair, ordered by root anchor priority). Excludes:
--   - clusters that already share a league (cannot merge without intra-league collision),
--   - clusters where either cluster has a cross-league NONE/NONE block,
--   - pairs where both clusters already have an ittf_id, or one has an ittf_id
--     and the other is WTT-blocked ('NONE').
-- Review each pair and add either a cross-league anchor link (pointing
-- lower_player_id -> higher_player_id), a target_ittf_id on the anchor, or a
-- cross-league block (target_source_system = 'NONE', target_source_player_id =
-- 'NONE'; combinable with target_ittf_id = 'NONE' if also WTT-blocked).
with identity_rows as materialized (
    select
        source_system,
        source_priority,
        canonical_source_player_id,
        player_sk,
        ittf_id,
        is_wtt_blocked,
        is_cross_league_blocked,
        source_full_name,
        source_name_ja,
        gender,
        source_dob,
        source_birth_year,
        source_country_code_ioc,
        sorted_tokens
    from {{ ref('int_player_identity') }}
    where not is_mart_excluded
),

clusters as materialized (
    select
        player_sk,
        min(source_priority) as cluster_priority,
        (array_agg(source_system order by source_priority asc))[1]
            as anchor_source_system,
        (array_agg(canonical_source_player_id order by source_priority asc))[1]
            as anchor_player_id,
        (array_agg(source_full_name order by source_priority asc))[1]
            as anchor_full_name,
        (
            array_agg(source_dob order by source_priority asc)
            filter (where source_dob is not null)
        )[1] as cluster_dob,
        (
            array_agg(source_birth_year order by source_priority asc)
            filter (where source_birth_year is not null)
        )[1] as cluster_birth_year,
        (
            array_agg(source_country_code_ioc order by source_priority asc)
            filter (where source_country_code_ioc is not null)
        )[1] as cluster_country_ioc,
        min(gender) as gender,
        max(ittf_id) as cluster_ittf_id,
        bool_or(is_wtt_blocked) as cluster_is_wtt_blocked,
        bool_or(is_cross_league_blocked) as cluster_is_cross_league_blocked,
        count(*)::integer as cluster_member_count,
        array_agg(distinct source_system) as cluster_sources
    from identity_rows
    group by player_sk
),

eligible_members as materialized (
    select
        r.player_sk,
        c.cluster_priority,
        r.gender,
        r.sorted_tokens,
        nullif(
            regexp_replace(btrim(r.source_name_ja), '[[:space:]　]+', '', 'g'),
            ''
        ) as compact_name_ja,
        {{ distinct_name_tokens('r.sorted_tokens') }} as distinct_tokens,
        r.source_dob,
        r.source_country_code_ioc
    from identity_rows as r
    inner join clusters as c
        on r.player_sk = c.player_sk
    where not c.cluster_is_cross_league_blocked
),

token_pairs as (
    select distinct
        m1.player_sk as higher_player_sk,
        m2.player_sk as lower_player_sk,
        true as matched_by_name,
        false as matched_by_name_ja,
        false as matched_by_dob_country,
        false as matched_by_dob_only,
        false as matched_by_name_subset,
        false as matched_by_fuzzy_name
    from eligible_members as m1
    inner join eligible_members as m2
        on
            m1.cluster_priority < m2.cluster_priority
            and m1.gender = m2.gender
            and m1.sorted_tokens = m2.sorted_tokens
    where
        m1.sorted_tokens is not null
        and m1.player_sk <> m2.player_sk
),

name_ja_pairs as (
    select distinct
        m1.player_sk as higher_player_sk,
        m2.player_sk as lower_player_sk,
        false as matched_by_name,
        true as matched_by_name_ja,
        false as matched_by_dob_country,
        false as matched_by_dob_only,
        false as matched_by_name_subset,
        false as matched_by_fuzzy_name
    from eligible_members as m1
    inner join eligible_members as m2
        on
            m1.cluster_priority < m2.cluster_priority
            and m1.gender = m2.gender
            and m1.compact_name_ja = m2.compact_name_ja
    where
        m1.compact_name_ja is not null
        and m1.player_sk <> m2.player_sk
),

dob_country_pairs as (
    select distinct
        m1.player_sk as higher_player_sk,
        m2.player_sk as lower_player_sk,
        false as matched_by_name,
        false as matched_by_name_ja,
        true as matched_by_dob_country,
        false as matched_by_dob_only,
        false as matched_by_name_subset,
        false as matched_by_fuzzy_name
    from eligible_members as m1
    inner join eligible_members as m2
        on
            m1.cluster_priority < m2.cluster_priority
            and m1.gender = m2.gender
            and m1.source_dob = m2.source_dob
            and m1.source_country_code_ioc = m2.source_country_code_ioc
    where
        m1.source_dob is not null
        and m1.source_country_code_ioc is not null
        and m1.player_sk <> m2.player_sk
),

dob_only_pairs as (
    select distinct
        m1.player_sk as higher_player_sk,
        m2.player_sk as lower_player_sk,
        false as matched_by_name,
        false as matched_by_name_ja,
        false as matched_by_dob_country,
        true as matched_by_dob_only,
        false as matched_by_name_subset,
        false as matched_by_fuzzy_name
    from eligible_members as m1
    inner join eligible_members as m2
        on
            m1.cluster_priority < m2.cluster_priority
            and m1.gender = m2.gender
            and m1.source_dob = m2.source_dob
    where
        m1.source_dob is not null
        and (
            m1.source_country_code_ioc is null
            or m2.source_country_code_ioc is null
        )
        and m1.player_sk <> m2.player_sk
),

fuzzy_pair_candidates as (
    select
        m1.player_sk as higher_player_sk,
        m2.player_sk as lower_player_sk,
        {{ fuzzy_name_match_reason('m1.distinct_tokens', 'm2.distinct_tokens') }}
            as fuzzy_reason
    from eligible_members as m1
    inner join eligible_members as m2
        on
            m1.cluster_priority < m2.cluster_priority
            and m1.gender = m2.gender
            and m1.source_country_code_ioc = m2.source_country_code_ioc
            and m1.distinct_tokens && m2.distinct_tokens
            and m1.distinct_tokens <> m2.distinct_tokens
    where
        m1.sorted_tokens is not null
        and m1.source_country_code_ioc is not null
        and m1.player_sk <> m2.player_sk
),

fuzzy_pairs as (
    select distinct
        higher_player_sk,
        lower_player_sk,
        false as matched_by_name,
        false as matched_by_name_ja,
        false as matched_by_dob_country,
        false as matched_by_dob_only,
        fuzzy_reason = 'name_subset' as matched_by_name_subset,
        fuzzy_reason = 'fuzzy_name' as matched_by_fuzzy_name
    from fuzzy_pair_candidates
    where fuzzy_reason is not null
),

all_pairs as (
    select
        higher_player_sk,
        lower_player_sk,
        matched_by_name,
        matched_by_name_ja,
        matched_by_dob_country,
        matched_by_dob_only,
        matched_by_name_subset,
        matched_by_fuzzy_name
    from token_pairs

    union all

    select
        higher_player_sk,
        lower_player_sk,
        matched_by_name,
        matched_by_name_ja,
        matched_by_dob_country,
        matched_by_dob_only,
        matched_by_name_subset,
        matched_by_fuzzy_name
    from name_ja_pairs

    union all

    select
        higher_player_sk,
        lower_player_sk,
        matched_by_name,
        matched_by_name_ja,
        matched_by_dob_country,
        matched_by_dob_only,
        matched_by_name_subset,
        matched_by_fuzzy_name
    from dob_country_pairs

    union all

    select
        higher_player_sk,
        lower_player_sk,
        matched_by_name,
        matched_by_name_ja,
        matched_by_dob_country,
        matched_by_dob_only,
        matched_by_name_subset,
        matched_by_fuzzy_name
    from dob_only_pairs

    union all

    select
        higher_player_sk,
        lower_player_sk,
        matched_by_name,
        matched_by_name_ja,
        matched_by_dob_country,
        matched_by_dob_only,
        matched_by_name_subset,
        matched_by_fuzzy_name
    from fuzzy_pairs
),

combined_pairs as (
    select
        higher_player_sk,
        lower_player_sk,
        bool_or(matched_by_name) as matched_by_name,
        bool_or(matched_by_name_ja) as matched_by_name_ja,
        bool_or(matched_by_dob_country) as matched_by_dob_country,
        bool_or(matched_by_dob_only) as matched_by_dob_only,
        bool_or(matched_by_name_subset) as matched_by_name_subset,
        bool_or(matched_by_fuzzy_name) as matched_by_fuzzy_name
    from all_pairs
    group by
        higher_player_sk,
        lower_player_sk
)

select
    hi.anchor_source_system as higher_source_system,
    hi.anchor_player_id as higher_player_id,
    hi.anchor_full_name as higher_full_name,
    hi.cluster_dob as higher_dob,
    hi.cluster_birth_year as higher_birth_year,
    hi.cluster_country_ioc as higher_country_ioc,
    hi.cluster_ittf_id as higher_ittf_id,
    lo.anchor_source_system as lower_source_system,
    lo.anchor_player_id as lower_player_id,
    lo.anchor_full_name as lower_full_name,
    lo.cluster_dob as lower_dob,
    lo.cluster_birth_year as lower_birth_year,
    lo.cluster_country_ioc as lower_country_ioc,
    lo.cluster_ittf_id as lower_ittf_id,
    lo.cluster_member_count as lower_cluster_size,
    hi.gender,
    case
        when cp.matched_by_name and cp.matched_by_dob_country then 'name_and_dob_country'
        when cp.matched_by_name and cp.matched_by_dob_only then 'name_and_dob'
        when cp.matched_by_name then 'name_tokens'
        when cp.matched_by_name_ja then 'name_ja'
        when cp.matched_by_dob_country then 'dob_country'
        when cp.matched_by_dob_only then 'dob'
        when cp.matched_by_name_subset then 'name_subset'
        else 'fuzzy_name'
    end as match_reason,
    case
        when hi.cluster_ittf_id is null and lo.cluster_ittf_id is not null
            then 'set_target_ittf_id_on_higher'
        when hi.cluster_ittf_id is not null and lo.cluster_ittf_id is null
            then 'set_target_ittf_id_on_lower'
        when lo.cluster_member_count > 1
            then 'repoint_lower_cluster_members_to_higher'
        else 'link_lower_to_higher'
    end as suggested_action
from combined_pairs as cp
inner join clusters as hi
    on cp.higher_player_sk = hi.player_sk
inner join clusters as lo
    on cp.lower_player_sk = lo.player_sk
where
    not (hi.cluster_sources && lo.cluster_sources)
    and (hi.cluster_ittf_id is null or lo.cluster_ittf_id is null)
    and not (hi.cluster_ittf_id is not null and lo.cluster_is_wtt_blocked)
    and not (lo.cluster_ittf_id is not null and hi.cluster_is_wtt_blocked)
order by
    hi.cluster_priority asc,
    lo.cluster_priority asc,
    hi.anchor_full_name asc
