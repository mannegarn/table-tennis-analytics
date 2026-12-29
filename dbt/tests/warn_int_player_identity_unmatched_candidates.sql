{{ config(severity='warn') }}

-- Surface WTT/ITTF candidate matches for any non-WTT, non-WTT-blocked domestic
-- league cluster whose members match a same-gender player in
-- marts_wtt.dim_players on folded sorted-token name, (gender, dob, country),
-- warn-only (gender, dob) when source_country_code_ioc IS NULL, or
-- same-country fuzzy/subset name (1-char typo, letter transposition, or
-- double-surname/middle-name subset).
-- Checks all members of each cluster (so a linked secondary league's DOB or
-- romanization still surfaces candidates for a no-DOB anchor), backfills
-- cluster-level display metadata from highest-priority non-null members, and
-- deduplicates output by (anchor_source_system, anchor_source_player_id,
-- candidate_ittf_id).
with identity_source as materialized (
    select
        source_system,
        source_priority,
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        is_wtt_blocked,
        is_cross_league_linked,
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

claimed_ittf_by_source as materialized (
    select distinct
        source_system,
        ittf_id
    from identity_source
    where ittf_id is not null
),

unmatched_members as materialized (
    select
        source_system,
        source_priority,
        anchor_source_system,
        anchor_source_player_id,
        is_cross_league_linked,
        source_full_name,
        source_name_ja,
        gender,
        source_dob,
        source_birth_year,
        source_country_code_ioc,
        sorted_tokens,
        {{ distinct_name_tokens('sorted_tokens') }} as distinct_tokens
    from identity_source
    where
        ittf_id is null
        and not is_wtt_blocked
),

cluster_profiles as materialized (
    select
        anchor_source_system,
        anchor_source_player_id,
        array_agg(distinct source_system) as cluster_sources,
        (
            array_agg(source_full_name order by is_cross_league_linked asc, source_priority asc)
        )[1] as anchor_full_name,
        (
            array_agg(source_name_ja order by source_priority asc)
            filter (where source_name_ja is not null)
        )[1] as cluster_name_ja,
        min(gender) as gender,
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
        )[1] as cluster_country_code_ioc
    from unmatched_members
    group by
        anchor_source_system,
        anchor_source_player_id
),

wtt_players_searchable as materialized (
    select
        coalesce(wa.canonical_ittf_id::text, w.ittf_id) as ittf_id,
        (wa.alias_ittf_id is not null) as is_alias,
        w.player_name,
        w.gender,
        w.dob,
        w.country_code,
        w.organization_code,
        nullif({{ normalize_player_name_tokens('w.player_name') }}, '')
            as sorted_tokens_name,
        case
            when
                nullif(btrim(w.player_given_name), '') is not null
                and nullif(btrim(w.player_family_name), '') is not null
                then
                    nullif(
                        {{ normalize_player_name_tokens(
                            "w.player_given_name || ' ' || w.player_family_name"
                        ) }},
                        ''
                    )
        end as sorted_tokens_gf
    from {{ ref('int_wtt_player_catalog') }} as w
    left join {{ ref('wtt_player_alias_overrides') }} as wa
        on w.ittf_id = wa.alias_ittf_id::text
    where w.gender in ('M', 'F')
),

wtt_players as materialized (
    select
        ittf_id,
        player_name,
        gender,
        dob,
        country_code,
        organization_code
    from wtt_players_searchable
    where not is_alias
),

wtt_tokens as materialized (
    select
        gender,
        sorted_tokens_name as sorted_tokens,
        ittf_id
    from wtt_players_searchable
    where sorted_tokens_name is not null

    union

    select
        gender,
        sorted_tokens_gf as sorted_tokens,
        ittf_id
    from wtt_players_searchable
    where sorted_tokens_gf is not null
),

wtt_dob_country as materialized (
    select
        gender,
        dob,
        country_code as match_country_code,
        ittf_id
    from wtt_players_searchable
    where
        dob is not null
        and country_code is not null

    union

    select
        gender,
        dob,
        organization_code as match_country_code,
        ittf_id
    from wtt_players_searchable
    where
        dob is not null
        and organization_code is not null
),

wtt_dob_only as materialized (
    select distinct
        gender,
        dob,
        ittf_id
    from wtt_players_searchable
    where dob is not null
),

wtt_countries as materialized (
    select
        ittf_id,
        country_code as match_country_code
    from wtt_players_searchable
    where country_code is not null

    union

    select
        ittf_id,
        organization_code as match_country_code
    from wtt_players_searchable
    where organization_code is not null
),

wtt_country_tokens as materialized (
    select distinct
        t.gender,
        c.match_country_code,
        t.ittf_id,
        {{ distinct_name_tokens('t.sorted_tokens') }} as distinct_tokens
    from wtt_tokens as t
    inner join wtt_countries as c
        on t.ittf_id = c.ittf_id
),

token_matches as (
    select distinct
        m.anchor_source_system,
        m.anchor_source_player_id,
        w.ittf_id
    from unmatched_members as m
    inner join wtt_tokens as w
        on
            m.gender = w.gender
            and m.sorted_tokens = w.sorted_tokens
    where m.sorted_tokens is not null
),

dob_country_matches as (
    select distinct
        m.anchor_source_system,
        m.anchor_source_player_id,
        w.ittf_id
    from unmatched_members as m
    inner join wtt_dob_country as w
        on
            m.gender = w.gender
            and m.source_dob = w.dob
            and m.source_country_code_ioc = w.match_country_code
    where
        m.source_dob is not null
        and m.source_country_code_ioc is not null
),

dob_only_matches as (
    select distinct
        m.anchor_source_system,
        m.anchor_source_player_id,
        w.ittf_id
    from unmatched_members as m
    inner join wtt_dob_only as w
        on
            m.gender = w.gender
            and m.source_dob = w.dob
    where
        m.source_dob is not null
        and m.source_country_code_ioc is null
),

fuzzy_name_candidates as (
    select
        m.anchor_source_system,
        m.anchor_source_player_id,
        w.ittf_id,
        {{ fuzzy_name_match_reason('m.distinct_tokens', 'w.distinct_tokens') }}
            as fuzzy_reason
    from unmatched_members as m
    inner join wtt_country_tokens as w
        on
            m.gender = w.gender
            and m.source_country_code_ioc = w.match_country_code
            and m.distinct_tokens && w.distinct_tokens
            and m.distinct_tokens <> w.distinct_tokens
    where
        m.sorted_tokens is not null
        and m.source_country_code_ioc is not null
),

fuzzy_name_matches as (
    select distinct
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        fuzzy_reason
    from fuzzy_name_candidates
    where fuzzy_reason is not null
),

raw_matches as (
    select
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        true as is_token_match,
        false as is_dob_country_match,
        false as is_dob_only_match,
        false as is_name_subset,
        false as is_fuzzy_name
    from token_matches

    union all

    select
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        false as is_token_match,
        true as is_dob_country_match,
        false as is_dob_only_match,
        false as is_name_subset,
        false as is_fuzzy_name
    from dob_country_matches

    union all

    select
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        false as is_token_match,
        false as is_dob_country_match,
        true as is_dob_only_match,
        false as is_name_subset,
        false as is_fuzzy_name
    from dob_only_matches

    union all

    select
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        false as is_token_match,
        false as is_dob_country_match,
        false as is_dob_only_match,
        fuzzy_reason = 'name_subset' as is_name_subset,
        fuzzy_reason = 'fuzzy_name' as is_fuzzy_name
    from fuzzy_name_matches
),

candidate_pairs as (
    select
        anchor_source_system,
        anchor_source_player_id,
        ittf_id,
        bool_or(is_token_match) as matched_by_name,
        bool_or(is_dob_country_match) as matched_by_dob_country,
        bool_or(is_dob_only_match) as matched_by_dob_only,
        bool_or(is_name_subset) as matched_by_name_subset,
        bool_or(is_fuzzy_name) as matched_by_fuzzy_name
    from raw_matches
    group by
        anchor_source_system,
        anchor_source_player_id,
        ittf_id
)

select
    a.anchor_source_system as source_system,
    a.anchor_source_player_id as canonical_source_player_id,
    a.anchor_full_name as source_full_name,
    a.cluster_name_ja as source_name_ja,
    a.gender,
    a.cluster_dob as source_dob,
    a.cluster_birth_year as source_birth_year,
    a.cluster_country_code_ioc as source_country_code_ioc,
    w.ittf_id as candidate_ittf_id,
    w.player_name as candidate_wtt_name,
    w.dob as candidate_wtt_dob,
    w.country_code as candidate_wtt_country,
    w.organization_code as candidate_wtt_org,
    case
        when a.cluster_country_code_ioc is null then null::boolean
        when w.country_code is null and w.organization_code is null then null::boolean
        else coalesce(
            a.cluster_country_code_ioc in (w.country_code, w.organization_code),
            false
        )
    end as same_country,
    case
        when cp.matched_by_name and cp.matched_by_dob_country then 'name_and_dob_country'
        when cp.matched_by_name and cp.matched_by_dob_only then 'name_and_dob'
        when cp.matched_by_name then 'name_tokens'
        when cp.matched_by_dob_country then 'dob_country'
        when cp.matched_by_dob_only then 'dob'
        when cp.matched_by_name_subset then 'name_subset'
        else 'fuzzy_name'
    end as match_reason
from candidate_pairs as cp
inner join cluster_profiles as a
    on
        cp.anchor_source_system = a.anchor_source_system
        and cp.anchor_source_player_id = a.anchor_source_player_id
inner join wtt_players as w
    on cp.ittf_id = w.ittf_id
where
    not exists (
        select 1
        from claimed_ittf_by_source as c
        where
            c.ittf_id = w.ittf_id
            and c.source_system = any(a.cluster_sources)
    )
order by
    a.anchor_source_system asc,
    a.anchor_full_name asc,
    w.ittf_id asc
