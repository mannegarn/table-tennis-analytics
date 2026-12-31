{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Shared cross-source player identity crosswalk mapping every compiled domestic
-- league player (1 row per source_system, canonical_source_player_id) onto one
-- unified player_sk across WTT and all national leagues.
--
-- Anchor priority order comes from macros/player_identity.sql (lower number =
-- higher priority; WTT is rank 0):
--   1. ttbl
--   2. ttbl_damen
--   3. tleague
--   4. ettu
--   5. pl_superliga
--   6. mltt
--   7. jtta
--   8. uk
--   9. china
--   10. sweden
--   11. results_ittf
--   12. utt
--   13. ukraine
--   14. russia
--   15. korea
--   16. spain
--   17. multisport
--   18. germany_dm
--   19. usa
--
-- Resolution order per player:
--   A. Explicit/direct links from staging_corrections.player_identity_overrides & upstream IDs:
--      - manual_override           (target_ittf_id <> 'NONE', found in int_wtt_player_catalog)
--      - manual_block              (target_ittf_id = 'NONE'; blocks WTT only; also
--                                   used while a manual target_ittf_id is not fetched yet)
--      - manual_cross_league       (target_source_system <> source_system, <> 'NONE')
--      - manual_cross_league_block (target_source_system/player_id = 'NONE')
--      - ittf_id                   (direct upstream wtt_id valid in int_wtt_player_catalog)
--   B. Shared exact-key safety gate across WTT and all domestic leagues:
--      An exact (gender, sorted_tokens, IOC country, DOB) tuple is eligible for
--      automatic matching (WTT or cross-league) ONLY when it has <= 1 WTT player,
--      <= 1 player per domestic league, and zero proven homonym conflicts across
--      WTT, explicit overrides, direct IDs, and blocks on that tuple.
--   C. Priority-layered resolution (driven by player_identity_sources() in
--      macros/player_identity.sql, no recursive CTEs needed):
--      For each league in priority order (ttbl -> ttbl_damen -> tleague -> ...):
--        1. Resolve manual_cross_league links against already-finalized higher
--           priority leagues (inheriting their final root anchor and ittf_id).
--        2. Resolve own automatic WTT matches (exact_name_country_dob) on safe
--           tuples, requiring 1-to-1 per (source_system, ittf_id) and yielding
--           to any explicit or manual_cross_league-inherited ittf_id claim in
--           that league.
--        3. Resolve automatic cross-league links (exact_cross_league_name_country_dob)
--           against already-finalized higher-priority leagues, enforcing
--           WTT-block safety and 1-to-1 anchor/ittf_id uniqueness per league.
{%- set identity_sources = player_identity_sources() %}
with source_ranks as (
    {{ player_identity_source_ranks() }}
),

league_players_raw as (
    select
        'ttbl'::text as source_system,
        p.canonical_ttbl_player_id as canonical_source_player_id,
        p.ttbl_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        p.dob as source_dob,
        extract(year from p.dob)::smallint as source_birth_year,
        p.nationality as source_nationality_raw,
        coalesce(iso.ioc_code, p.nationality) as source_country_code_ioc,
        p.wtt_id as direct_wtt_id
    from {{ ref('int_ttbl_players') }} as p
    left join {{ ref('iso3_to_ioc_country_codes') }} as iso
        on p.nationality = iso.iso3_code

    union all

    select
        'ttbl_damen'::text as source_system,
        p.canonical_ttbl_damen_player_id as canonical_source_player_id,
        p.ttbl_damen_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        p.nationality as source_nationality_raw,
        coalesce(iso.ioc_code, p.nationality) as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_ttbl_damen_players') }} as p
    left join {{ ref('iso3_to_ioc_country_codes') }} as iso
        on p.nationality = iso.iso3_code

    union all

    select
        'tleague'::text as source_system,
        p.canonical_tleague_player_id as canonical_source_player_id,
        p.tleague_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.name_en as source_match_name,
        p.name_ja as source_name_ja,
        p.gender,
        p.dob as source_dob,
        extract(year from p.dob)::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_tleague_players') }} as p

    union all

    select
        'ettu'::text as source_system,
        p.canonical_ettu_player_id as canonical_source_player_id,
        p.ettu_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        p.ittf_id as direct_wtt_id
    from {{ ref('int_ettu_players') }} as p

    union all

    select
        'pl_superliga'::text as source_system,
        p.canonical_pl_superliga_player_id as canonical_source_player_id,
        p.pl_superliga_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        p.birth_year as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_pl_superliga_players') }} as p

    union all

    select
        'mltt'::text as source_system,
        p.canonical_mltt_player_id as canonical_source_player_id,
        p.mltt_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_mltt_players') }} as p

    union all

    select
        'jtta'::text as source_system,
        p.canonical_jtta_player_id as canonical_source_player_id,
        p.jtta_player_sk as source_player_sk,
        p.full_name as source_full_name,
        null::text as source_match_name,
        p.name_ja as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        null::text as source_nationality_raw,
        null::text as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_jtta_players') }} as p

    union all

    select
        'uk'::text as source_system,
        p.canonical_uk_player_id as canonical_source_player_id,
        p.uk_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        null::text as source_nationality_raw,
        null::text as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_uk_players') }} as p

    union all

    select
        'china'::text as source_system,
        p.canonical_china_player_id as canonical_source_player_id,
        p.china_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.name_en as source_match_name,
        null::text as source_name_ja,
        p.gender,
        p.dob as source_dob,
        extract(year from p.dob)::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_china_players') }} as p

    union all

    select
        'sweden'::text as source_system,
        p.canonical_sweden_player_id as canonical_source_player_id,
        p.sweden_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        p.dob as source_dob,
        extract(year from p.dob)::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_sweden_players') }} as p

    union all

    select
        'results_ittf'::text as source_system,
        p.canonical_results_ittf_player_id as canonical_source_player_id,
        p.results_ittf_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        p.ittf_id as direct_wtt_id
    from {{ ref('int_results_ittf_players') }} as p

    union all

    select
        'utt'::text as source_system,
        p.canonical_utt_player_id as canonical_source_player_id,
        p.utt_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        null::text as source_nationality_raw,
        null::text as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_utt_players') }} as p

    union all

    select
        'ukraine'::text as source_system,
        p.canonical_ukraine_player_id as canonical_source_player_id,
        p.ukraine_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        p.birth_year as source_birth_year,
        null::text as source_nationality_raw,
        null::text as source_country_code_ioc,
        p.ittf_id as direct_wtt_id
    from {{ ref('int_ukraine_players') }} as p

    union all

    select
        'russia'::text as source_system,
        p.canonical_russia_player_id as canonical_source_player_id,
        p.russia_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        p.dob as source_dob,
        extract(year from p.dob)::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_russia_players') }} as p

    union all

    select
        'korea'::text as source_system,
        p.canonical_korea_player_id as canonical_source_player_id,
        p.korea_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        p.dob as source_dob,
        p.birth_year as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_korea_players') }} as p

    union all

    select
        'spain'::text as source_system,
        p.canonical_spain_player_id as canonical_source_player_id,
        p.spain_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_spain_players') }} as p

    union all

    select
        'multisport'::text as source_system,
        p.canonical_multisport_player_id as canonical_source_player_id,
        p.multisport_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        p.country_code as source_nationality_raw,
        p.country_code as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_multisport_players') }} as p

    union all

    select
        'germany_dm'::text as source_system,
        p.canonical_germany_dm_player_id as canonical_source_player_id,
        p.germany_dm_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        null::text as source_nationality_raw,
        null::text as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_germany_dm_players') }} as p

    union all

    select
        'usa'::text as source_system,
        p.canonical_usa_player_id as canonical_source_player_id,
        p.usa_player_sk as source_player_sk,
        p.full_name as source_full_name,
        p.full_name as source_match_name,
        null::text as source_name_ja,
        p.gender,
        null::date as source_dob,
        null::smallint as source_birth_year,
        null::text as source_nationality_raw,
        null::text as source_country_code_ioc,
        null::text as direct_wtt_id
    from {{ ref('int_usa_players') }} as p
),

league_players as materialized (
    select
        lp.source_system,
        sr.source_priority,
        lp.canonical_source_player_id,
        lp.source_player_sk,
        lp.source_full_name,
        lp.source_match_name,
        lp.source_name_ja,
        lp.gender,
        lp.source_dob,
        lp.source_birth_year,
        nullif(btrim(lp.source_nationality_raw), '') as source_nationality_raw,
        nullif(btrim(lp.source_country_code_ioc), '') as source_country_code_ioc,
        nullif(btrim(lp.direct_wtt_id), '') as direct_wtt_id,
        case
            when nullif(btrim(lp.source_match_name), '') is not null
                then nullif({{ normalize_player_name_tokens('lp.source_match_name') }}, '')
        end as sorted_tokens
    from league_players_raw as lp
    inner join source_ranks as sr
        on lp.source_system = sr.source_system
),

overrides_clean as (
    select
        nullif(btrim(source_system), '') as source_system,
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id,
        nullif(btrim(target_source_system), '') as target_source_system,
        nullif(btrim(target_source_player_id), '') as target_source_player_id
    from {{ ref('player_identity_overrides') }}
),

manual_ittf_overrides_all as (
    select
        o.source_system,
        o.source_player_id as canonical_source_player_id,
        coalesce(wa.canonical_ittf_id::text, o.target_ittf_id) as target_ittf_id,
        exists(
            select 1
            from {{ ref('int_wtt_player_catalog') }} as w
            where w.ittf_id = coalesce(wa.canonical_ittf_id::text, o.target_ittf_id)
        ) as is_target_known
    from overrides_clean as o
    left join {{ ref('wtt_player_alias_overrides') }} as wa
        on o.target_ittf_id = wa.alias_ittf_id::text
    where
        o.source_system is not null
        and o.source_player_id is not null
        and o.target_ittf_id is not null
        and upper(o.target_ittf_id) <> 'NONE'
        and o.target_source_system is null
        and o.target_source_player_id is null
),

manual_ittf_overrides as (
    select
        source_system,
        canonical_source_player_id,
        target_ittf_id
    from manual_ittf_overrides_all
    where is_target_known
),

-- A manual ITTF ID that is not in int_wtt_player_catalog yet (saved in the review UI,
-- waiting for the next player-details fetch) acts as a temporary WTT block, so
-- the player can never be auto-linked to a different WTT player meanwhile.
-- warn_int_player_overrides_unfetched_ittf_ids lists these rows.
manual_wtt_blocks as (
    select
        source_system,
        source_player_id as canonical_source_player_id
    from overrides_clean
    where
        source_system is not null
        and source_player_id is not null
        and upper(coalesce(target_ittf_id, '')) = 'NONE'
        and (
            (target_source_system is null and target_source_player_id is null)
            or (
                upper(coalesce(target_source_system, '')) = 'NONE'
                and upper(coalesce(target_source_player_id, '')) = 'NONE'
            )
        )

    union

    select
        source_system,
        canonical_source_player_id
    from manual_ittf_overrides_all
    where not is_target_known
),

manual_cross_league_blocks as (
    select distinct
        source_system,
        source_player_id as canonical_source_player_id
    from overrides_clean
    where
        source_system is not null
        and source_player_id is not null
        and (
            target_ittf_id is null
            or upper(target_ittf_id) = 'NONE'
        )
        and upper(coalesce(target_source_system, '')) = 'NONE'
        and upper(coalesce(target_source_player_id, '')) = 'NONE'
),

manual_cross_league_overrides as (
    select
        o.source_system,
        o.source_player_id as canonical_source_player_id,
        o.target_source_system,
        o.target_source_player_id
    from overrides_clean as o
    inner join league_players as src
        on
            o.source_system = src.source_system
            and o.source_player_id = src.canonical_source_player_id
    inner join league_players as tgt
        on
            o.target_source_system = tgt.source_system
            and o.target_source_player_id = tgt.canonical_source_player_id
    where
        o.target_ittf_id is null
        and upper(coalesce(o.target_source_system, '')) <> 'NONE'
        and upper(coalesce(o.target_source_player_id, '')) <> 'NONE'
        and o.target_source_system <> o.source_system
        and src.source_priority > tgt.source_priority
        and src.gender = tgt.gender
),

-- Keep both canonical and active aliased WTT rows as searchable match keys
-- (mapping every hit on either ID to canonical_ittf_id) so league players can
-- match by name/DOB/country against either ITTF ID. wtt_players stays 1 row per
-- canonical ittf_id for 1:1 direct-ID joins.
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
),

wtt_players as materialized (
    select
        ittf_id,
        player_name,
        gender,
        dob,
        country_code,
        organization_code,
        sorted_tokens_name,
        sorted_tokens_gf
    from wtt_players_searchable
    where not is_alias
),

wtt_exact_keys as materialized (
    select
        ittf_id,
        gender,
        dob,
        country_code as match_country_code,
        sorted_tokens_name as sorted_tokens
    from wtt_players_searchable
    where
        gender in ('M', 'F')
        and dob is not null
        and country_code is not null
        and sorted_tokens_name is not null

    union

    select
        ittf_id,
        gender,
        dob,
        organization_code as match_country_code,
        sorted_tokens_name as sorted_tokens
    from wtt_players_searchable
    where
        gender in ('M', 'F')
        and dob is not null
        and organization_code is not null
        and sorted_tokens_name is not null

    union

    select
        ittf_id,
        gender,
        dob,
        country_code as match_country_code,
        sorted_tokens_gf as sorted_tokens
    from wtt_players_searchable
    where
        gender in ('M', 'F')
        and dob is not null
        and country_code is not null
        and sorted_tokens_gf is not null

    union

    select
        ittf_id,
        gender,
        dob,
        organization_code as match_country_code,
        sorted_tokens_gf as sorted_tokens
    from wtt_players_searchable
    where
        gender in ('M', 'F')
        and dob is not null
        and organization_code is not null
        and sorted_tokens_gf is not null
),

wtt_exact_key_counts as (
    select
        gender,
        sorted_tokens,
        match_country_code,
        dob,
        count(distinct ittf_id) as wtt_ittf_count,
        min(ittf_id) as wtt_single_ittf_id
    from wtt_exact_keys
    group by
        gender,
        sorted_tokens,
        match_country_code,
        dob
),

direct_ittf_matches as (
    select
        lp.source_system,
        lp.canonical_source_player_id,
        w.ittf_id
    from league_players as lp
    left join {{ ref('wtt_player_alias_overrides') }} as wa
        on lp.direct_wtt_id = wa.alias_ittf_id::text
    inner join wtt_players as w
        on
            coalesce(wa.canonical_ittf_id::text, lp.direct_wtt_id) = w.ittf_id
            and coalesce(w.gender, lp.gender) = lp.gender
),

-- Explicit (manual or direct upstream ID) state before any automatic matching.
explicit_state as (
    select
        lp.source_system,
        lp.source_priority,
        lp.canonical_source_player_id,
        lp.gender,
        lp.source_dob,
        lp.source_country_code_ioc,
        lp.sorted_tokens,
        (mb.canonical_source_player_id is not null) as own_is_wtt_blocked,
        (mcb.canonical_source_player_id is not null) as is_cross_league_blocked,
        case
            when mo.target_ittf_id is not null then mo.target_ittf_id
            when mb.canonical_source_player_id is not null then null::text
            when di.ittf_id is not null then di.ittf_id
        end as explicit_ittf_id,
        mcl.target_source_system as manual_target_source_system,
        mcl.target_source_player_id as manual_target_source_player_id
    from league_players as lp
    left join manual_ittf_overrides as mo
        on
            lp.source_system = mo.source_system
            and lp.canonical_source_player_id = mo.canonical_source_player_id
    left join manual_wtt_blocks as mb
        on
            lp.source_system = mb.source_system
            and lp.canonical_source_player_id = mb.canonical_source_player_id
    left join manual_cross_league_blocks as mcb
        on
            lp.source_system = mcb.source_system
            and lp.canonical_source_player_id = mcb.canonical_source_player_id
    left join direct_ittf_matches as di
        on
            lp.source_system = di.source_system
            and lp.canonical_source_player_id = di.canonical_source_player_id
    left join manual_cross_league_overrides as mcl
        on
            lp.source_system = mcl.source_system
            and lp.canonical_source_player_id = mcl.canonical_source_player_id
),

-- Effective explicit ITTF ID, WTT block, and cross-league block including
-- one-hop manual cross-league targets (manual chains are rejected by override
-- validation).
explicit_with_manual_anchor as (
    select
        e.*,
        case
            when e.manual_target_source_system is not null then tgt.explicit_ittf_id
            else e.explicit_ittf_id
        end as effective_explicit_ittf_id,
        (e.own_is_wtt_blocked or coalesce(tgt.own_is_wtt_blocked, false))
            as effective_is_wtt_blocked,
        (e.is_cross_league_blocked or coalesce(tgt.is_cross_league_blocked, false))
            as effective_is_cross_league_blocked,
        (
            e.manual_target_source_system is not null
            and exists (
                select 1
                from explicit_state as same_key_row
                where
                    same_key_row.gender = e.gender
                    and same_key_row.sorted_tokens = e.sorted_tokens
                    and same_key_row.source_country_code_ioc = e.source_country_code_ioc
                    and same_key_row.source_dob = e.source_dob
                    and (
                        same_key_row.source_system <> e.source_system
                        or same_key_row.canonical_source_player_id
                        <> e.canonical_source_player_id
                    )
                    and (
                        same_key_row.source_system <> e.manual_target_source_system
                        or same_key_row.canonical_source_player_id
                        <> e.manual_target_source_player_id
                    )
                    and (
                        same_key_row.source_priority <= tgt.source_priority
                        or (
                            (
                                tgt.gender is distinct from e.gender
                                or tgt.sorted_tokens is distinct from e.sorted_tokens
                                or tgt.source_country_code_ioc
                                is distinct from e.source_country_code_ioc
                                or tgt.source_dob is distinct from e.source_dob
                            )
                            and (
                                same_key_row.manual_target_source_system
                                is distinct from e.manual_target_source_system
                                or same_key_row.manual_target_source_player_id
                                is distinct from e.manual_target_source_player_id
                            )
                        )
                    )
            )
        ) as has_conflicting_manual_anchor
    from explicit_state as e
    left join explicit_state as tgt
        on
            e.manual_target_source_system = tgt.source_system
            and e.manual_target_source_player_id = tgt.canonical_source_player_id
),

-- Explicit (source_system, ittf_id) claims so auto-matching can never assign an
-- already-claimed ittf_id to a second player in the same league.
explicit_claimed_ittf_per_source as (
    select distinct
        source_system,
        effective_explicit_ittf_id as ittf_id
    from explicit_with_manual_anchor
    where effective_explicit_ittf_id is not null
),

exact_key_per_league as (
    select
        source_system,
        gender,
        sorted_tokens,
        source_country_code_ioc,
        source_dob,
        count(*) as league_row_count
    from explicit_state
    where
        sorted_tokens is not null
        and source_country_code_ioc is not null
        and source_dob is not null
    group by
        source_system,
        gender,
        sorted_tokens,
        source_country_code_ioc,
        source_dob
),

exact_key_explicit_summary as (
    select
        gender,
        sorted_tokens,
        source_country_code_ioc,
        source_dob,
        count(*) as total_rows_on_key,
        count(distinct effective_explicit_ittf_id) as distinct_explicit_ittf_count,
        min(effective_explicit_ittf_id) as explicit_single_ittf_id,
        bool_or(effective_is_wtt_blocked) as any_effective_wtt_blocked,
        bool_or(effective_is_cross_league_blocked) as any_cross_league_blocked,
        count(
            distinct manual_target_source_system || '|' || manual_target_source_player_id
        ) as distinct_manual_target_count,
        bool_or(has_conflicting_manual_anchor) as any_conflicting_manual_anchor
    from explicit_with_manual_anchor
    where
        sorted_tokens is not null
        and source_country_code_ioc is not null
        and source_dob is not null
    group by
        gender,
        sorted_tokens,
        source_country_code_ioc,
        source_dob
),

-- Shared safety gate for BOTH WTT auto-matching and cross-league auto-matching.
exact_key_safety as (
    select
        pl.gender,
        pl.sorted_tokens,
        pl.source_country_code_ioc,
        pl.source_dob,
        (
            max(pl.league_row_count) = 1
            and coalesce(wk.wtt_ittf_count, 0) <= 1
            and ks.distinct_explicit_ittf_count <= 1
            and not (
                coalesce(wk.wtt_ittf_count, 0) = 1
                and ks.distinct_explicit_ittf_count = 1
                and wk.wtt_single_ittf_id <> ks.explicit_single_ittf_id
            )
            and not (
                (
                    ks.distinct_explicit_ittf_count >= 1
                    or coalesce(wk.wtt_ittf_count, 0) >= 1
                )
                and ks.any_effective_wtt_blocked
            )
            and not (ks.total_rows_on_key > 1 and ks.any_cross_league_blocked)
            and ks.distinct_manual_target_count <= 1
            and not ks.any_conflicting_manual_anchor
        ) as is_safe_for_auto_match
    from exact_key_per_league as pl
    inner join exact_key_explicit_summary as ks
        on
            pl.gender = ks.gender
            and pl.sorted_tokens = ks.sorted_tokens
            and pl.source_country_code_ioc = ks.source_country_code_ioc
            and pl.source_dob = ks.source_dob
    left join wtt_exact_key_counts as wk
        on
            pl.gender = wk.gender
            and pl.sorted_tokens = wk.sorted_tokens
            and pl.source_country_code_ioc = wk.match_country_code
            and pl.source_dob = wk.dob
    group by
        pl.gender,
        pl.sorted_tokens,
        pl.source_country_code_ioc,
        pl.source_dob,
        wk.wtt_ittf_count,
        wk.wtt_single_ittf_id,
        ks.total_rows_on_key,
        ks.distinct_explicit_ittf_count,
        ks.explicit_single_ittf_id,
        ks.any_effective_wtt_blocked,
        ks.any_cross_league_blocked,
        ks.distinct_manual_target_count,
        ks.any_conflicting_manual_anchor
),

-- WTT exact auto-match candidates before enforcing 1-to-1 per (source_system,
-- ittf_id) across dual WTT country/org or name aliases and explicit claims.
exact_wtt_candidates as (
    select
        lp.source_system,
        lp.canonical_source_player_id,
        min(w.ittf_id) as ittf_id
    from league_players as lp
    inner join exact_key_safety as ek
        on
            lp.gender = ek.gender
            and lp.sorted_tokens = ek.sorted_tokens
            and lp.source_country_code_ioc = ek.source_country_code_ioc
            and lp.source_dob = ek.source_dob
    inner join wtt_exact_keys as w
        on
            lp.gender = w.gender
            and lp.source_dob = w.dob
            and lp.source_country_code_ioc = w.match_country_code
            and lp.sorted_tokens = w.sorted_tokens
    where
        ek.is_safe_for_auto_match
        and lp.source_dob is not null
        and lp.source_country_code_ioc is not null
        and lp.sorted_tokens is not null
    group by
        lp.source_system,
        lp.canonical_source_player_id
    having count(distinct w.ittf_id) = 1
),

exact_wtt_candidate_counts as (
    select
        source_system,
        ittf_id,
        count(*) as source_match_count
    from exact_wtt_candidates
    group by
        source_system,
        ittf_id
),

exact_wtt_raw_matches as (
    select
        c.source_system,
        c.canonical_source_player_id,
        c.ittf_id
    from exact_wtt_candidates as c
    inner join exact_wtt_candidate_counts as cnt
        on
            c.source_system = cnt.source_system
            and c.ittf_id = cnt.ittf_id
    left join explicit_claimed_ittf_per_source as claimed
        on
            c.source_system = claimed.source_system
            and c.ittf_id = claimed.ittf_id
    where
        cnt.source_match_count = 1
        and claimed.ittf_id is null
),

-- Pre-layer player attributes, explicit links, and candidate auto-WTT matches
-- before priority-layered cross-league resolution.
player_base as materialized (
    select
        lp.source_system,
        lp.source_priority,
        lp.canonical_source_player_id,
        lp.source_player_sk,
        lp.source_full_name,
        lp.source_match_name,
        lp.source_name_ja,
        lp.gender,
        lp.source_dob,
        lp.source_birth_year,
        lp.source_nationality_raw,
        lp.source_country_code_ioc,
        lp.sorted_tokens,
        (mb.canonical_source_player_id is not null) as own_is_wtt_blocked,
        (mcb.canonical_source_player_id is not null) as is_cross_league_blocked,
        ewa.effective_is_cross_league_blocked,
        case
            when mo.target_ittf_id is not null then mo.target_ittf_id
            when mb.canonical_source_player_id is not null then null::text
            when di.ittf_id is not null then di.ittf_id
        end as explicit_ittf_id,
        case
            when mo.target_ittf_id is not null then 'manual_override'
            when mb.canonical_source_player_id is not null then 'manual_block'
            when di.ittf_id is not null then 'ittf_id'
            when mcb.canonical_source_player_id is not null then 'manual_cross_league_block'
            else 'source_only'
        end as explicit_match_method,
        case
            when
                mo.target_ittf_id is null
                and mb.canonical_source_player_id is null
                and di.ittf_id is null
                then rw.ittf_id
        end as raw_auto_wtt_ittf_id,
        coalesce(ek.is_safe_for_auto_match, false) as is_key_safe,
        (coalesce(wk.wtt_ittf_count, 0) >= 1) as has_wtt_exact_key,
        mcl.target_source_system as manual_target_source_system,
        mcl.target_source_player_id as manual_target_source_player_id
    from league_players as lp
    inner join explicit_with_manual_anchor as ewa
        on
            lp.source_system = ewa.source_system
            and lp.canonical_source_player_id = ewa.canonical_source_player_id
    left join manual_ittf_overrides as mo
        on
            lp.source_system = mo.source_system
            and lp.canonical_source_player_id = mo.canonical_source_player_id
    left join manual_wtt_blocks as mb
        on
            lp.source_system = mb.source_system
            and lp.canonical_source_player_id = mb.canonical_source_player_id
    left join manual_cross_league_blocks as mcb
        on
            lp.source_system = mcb.source_system
            and lp.canonical_source_player_id = mcb.canonical_source_player_id
    left join direct_ittf_matches as di
        on
            lp.source_system = di.source_system
            and lp.canonical_source_player_id = di.canonical_source_player_id
    left join exact_wtt_raw_matches as rw
        on
            lp.source_system = rw.source_system
            and lp.canonical_source_player_id = rw.canonical_source_player_id
    left join exact_key_safety as ek
        on
            lp.gender = ek.gender
            and lp.sorted_tokens = ek.sorted_tokens
            and lp.source_country_code_ioc = ek.source_country_code_ioc
            and lp.source_dob = ek.source_dob
    left join wtt_exact_key_counts as wk
        on
            lp.gender = wk.gender
            and lp.sorted_tokens = wk.sorted_tokens
            and lp.source_country_code_ioc = wk.match_country_code
            and lp.source_dob = wk.dob
    left join manual_cross_league_overrides as mcl
        on
            lp.source_system = mcl.source_system
            and lp.canonical_source_player_id = mcl.canonical_source_player_id
),

-- Layer 1 (highest-priority league): cannot link upward, so resolution is final.
resolved_layer_1 as (
    select
        b.source_system,
        b.source_priority,
        b.canonical_source_player_id,
        b.source_player_sk,
        b.source_system as anchor_source_system,
        b.canonical_source_player_id as anchor_source_player_id,
        coalesce(b.explicit_ittf_id, b.raw_auto_wtt_ittf_id) as ittf_id,
        coalesce(b.explicit_ittf_id, b.raw_auto_wtt_ittf_id) as own_ittf_id,
        b.own_is_wtt_blocked,
        b.is_cross_league_blocked,
        b.effective_is_cross_league_blocked,
        case
            when b.explicit_match_method in ('manual_override', 'manual_block', 'ittf_id')
                then b.explicit_match_method
            when b.raw_auto_wtt_ittf_id is not null
                then 'exact_name_country_dob'
            else b.explicit_match_method
        end as match_method,
        false as is_cross_league_linked,
        b.source_full_name,
        b.source_match_name,
        b.source_name_ja,
        b.gender,
        b.source_dob,
        b.source_birth_year,
        b.source_nationality_raw,
        b.source_country_code_ioc,
        b.sorted_tokens,
        b.source_full_name as anchor_full_name,
        b.source_country_code_ioc as anchor_country_code_ioc
    from player_base as b
    where b.source_priority = 1
),
{% for src in identity_sources[1:] %}
    {%- set k = loop.index + 1 %}
    {%- set prev = loop.index %}
    layer_{{ k }}_mcl as (
        select
            b.canonical_source_player_id,
            tgt.anchor_source_system,
            tgt.anchor_source_player_id,
            tgt.ittf_id as anchor_ittf_id,
            tgt.effective_is_cross_league_blocked as tgt_cross_league_blocked,
            tgt.anchor_full_name,
            tgt.anchor_country_code_ioc,
            exists(
                select 1
                from resolved_layer_{{ prev }} as cl
                where
                    cl.anchor_source_system = tgt.anchor_source_system
                    and cl.anchor_source_player_id = tgt.anchor_source_player_id
                    and cl.own_is_wtt_blocked
            ) as anchor_cluster_is_wtt_blocked
        from player_base as b
        inner join resolved_layer_{{ prev }} as tgt
            on
                b.manual_target_source_system = tgt.source_system
                and b.manual_target_source_player_id = tgt.canonical_source_player_id
        where b.source_priority = {{ k }}
    ),

    layer_{{ k }}_mcl_claimed_ittf as (
        select distinct anchor_ittf_id as ittf_id
        from layer_{{ k }}_mcl
        where anchor_ittf_id is not null
    ),

    layer_{{ k }}_prev_wtt_blocked_keys as (
        select distinct
            prev_k.gender,
            prev_k.sorted_tokens,
            prev_k.source_country_code_ioc,
            prev_k.source_dob
        from resolved_layer_{{ prev }} as prev_k
        inner join resolved_layer_{{ prev }} as cl
            on
                prev_k.anchor_source_system = cl.anchor_source_system
                and prev_k.anchor_source_player_id = cl.anchor_source_player_id
        where
            cl.own_is_wtt_blocked
            and prev_k.sorted_tokens is not null
            and prev_k.source_country_code_ioc is not null
            and prev_k.source_dob is not null
    ),

    layer_{{ k }}_own_wtt as (
        select
            b.source_system,
            b.source_priority,
            b.canonical_source_player_id,
            b.source_player_sk,
            b.source_full_name,
            b.source_match_name,
            b.source_name_ja,
            b.gender,
            b.source_dob,
            b.source_birth_year,
            b.source_nationality_raw,
            b.source_country_code_ioc,
            b.sorted_tokens,
            b.own_is_wtt_blocked,
            b.is_cross_league_blocked,
            b.effective_is_cross_league_blocked,
            b.is_key_safe,
            (b.has_wtt_exact_key and pwb.gender is not null)
                as key_blocked_by_prev_wtt_cluster,
            b.manual_target_source_system,
            case
                when b.explicit_ittf_id is not null then b.explicit_ittf_id
                when b.own_is_wtt_blocked then null::text
                when
                    b.raw_auto_wtt_ittf_id is not null
                    and not (b.has_wtt_exact_key and pwb.gender is not null)
                    and (
                        (
                            mcl.canonical_source_player_id is null
                            and mcl_ittf.ittf_id is null
                        )
                        or (
                            mcl.canonical_source_player_id is not null
                            and not mcl.anchor_cluster_is_wtt_blocked
                        )
                    )
                    then b.raw_auto_wtt_ittf_id
            end as own_ittf_id,
            case
                when b.explicit_match_method in ('manual_override', 'manual_block', 'ittf_id')
                    then b.explicit_match_method
                when
                    b.raw_auto_wtt_ittf_id is not null
                    and not (b.has_wtt_exact_key and pwb.gender is not null)
                    and (
                        (
                            mcl.canonical_source_player_id is null
                            and mcl_ittf.ittf_id is null
                        )
                        or (
                            mcl.canonical_source_player_id is not null
                            and not mcl.anchor_cluster_is_wtt_blocked
                        )
                    )
                    then 'exact_name_country_dob'
                else b.explicit_match_method
            end as own_match_method
        from player_base as b
        left join layer_{{ k }}_mcl as mcl
            on b.canonical_source_player_id = mcl.canonical_source_player_id
        left join layer_{{ k }}_mcl_claimed_ittf as mcl_ittf
            on b.raw_auto_wtt_ittf_id = mcl_ittf.ittf_id
        left join layer_{{ k }}_prev_wtt_blocked_keys as pwb
            on
                b.gender = pwb.gender
                and b.sorted_tokens = pwb.sorted_tokens
                and b.source_country_code_ioc = pwb.source_country_code_ioc
                and b.source_dob = pwb.source_dob
        where b.source_priority = {{ k }}
    ),

    layer_{{ k }}_ecc_matches as (
        select
            src.canonical_source_player_id,
            tgt.source_priority as tgt_source_priority,
            tgt.anchor_source_system,
            tgt.anchor_source_player_id,
            tgt.ittf_id as anchor_ittf_id,
            tgt.anchor_full_name,
            tgt.anchor_country_code_ioc,
            tgt.effective_is_cross_league_blocked as tgt_cross_league_blocked
        from layer_{{ k }}_own_wtt as src
        inner join resolved_layer_{{ prev }} as tgt
            on
                src.gender = tgt.gender
                and src.sorted_tokens = tgt.sorted_tokens
                and src.source_country_code_ioc = tgt.source_country_code_ioc
                and src.source_dob = tgt.source_dob
        where
            src.manual_target_source_system is null
            and src.own_ittf_id is null
            and src.is_key_safe
            and not src.key_blocked_by_prev_wtt_cluster
            and not src.effective_is_cross_league_blocked
    ),

    layer_{{ k }}_ecc_safe as (
        select canonical_source_player_id
        from layer_{{ k }}_ecc_matches
        group by canonical_source_player_id
        having
            count(
                distinct coalesce(
                    'ittf|' || anchor_ittf_id,
                    anchor_source_system || '|' || anchor_source_player_id
                )
            ) = 1
            and not bool_or(tgt_cross_league_blocked)
    ),

    layer_{{ k }}_ecc_candidates as (
        select distinct on (m.canonical_source_player_id)
            m.canonical_source_player_id,
            m.anchor_source_system,
            m.anchor_source_player_id,
            m.anchor_ittf_id,
            m.anchor_full_name,
            m.anchor_country_code_ioc
        from layer_{{ k }}_ecc_matches as m
        inner join layer_{{ k }}_ecc_safe as s
            on m.canonical_source_player_id = s.canonical_source_player_id
        order by
            m.canonical_source_player_id asc,
            m.tgt_source_priority asc
    ),

    layer_{{ k }}_ecc_eligible as (
        select
            c.canonical_source_player_id,
            c.anchor_source_system,
            c.anchor_source_player_id,
            c.anchor_ittf_id,
            c.anchor_full_name,
            c.anchor_country_code_ioc,
            count(*) over (
                partition by c.anchor_source_system, c.anchor_source_player_id
            ) as same_league_anchor_matches,
            case
                when c.anchor_ittf_id is not null
                    then count(*) over (partition by c.anchor_ittf_id)
                else 1
            end as same_league_ittf_matches
        from layer_{{ k }}_ecc_candidates as c
        inner join layer_{{ k }}_own_wtt as src
            on c.canonical_source_player_id = src.canonical_source_player_id
        where not src.own_is_wtt_blocked or c.anchor_ittf_id is null
    ),

    layer_{{ k }}_ecc as (
        select
            e.canonical_source_player_id,
            e.anchor_source_system,
            e.anchor_source_player_id,
            e.anchor_ittf_id,
            e.anchor_full_name,
            e.anchor_country_code_ioc
        from layer_{{ k }}_ecc_eligible as e
        where
            e.same_league_anchor_matches = 1
            and e.same_league_ittf_matches = 1
            and not exists (
                select 1
                from exact_wtt_candidate_counts as wcnt
                where
                    wcnt.source_system = '{{ src }}'
                    and wcnt.ittf_id = e.anchor_ittf_id
                    and wcnt.source_match_count > 1
            )
            and not exists (
                select 1
                from layer_{{ k }}_mcl as mcl
                where
                    mcl.anchor_source_system = e.anchor_source_system
                    and mcl.anchor_source_player_id = e.anchor_source_player_id
            )
            and not exists (
                select 1
                from layer_{{ k }}_mcl_claimed_ittf as mcl_ittf
                where mcl_ittf.ittf_id = e.anchor_ittf_id
            )
            and not exists (
                select 1
                from layer_{{ k }}_own_wtt as w
                where
                    w.own_ittf_id = e.anchor_ittf_id
                    and w.manual_target_source_system is null
            )
    ),

    resolved_layer_{{ k }} as (
        select
            source_system,
            source_priority,
            canonical_source_player_id,
            source_player_sk,
            anchor_source_system,
            anchor_source_player_id,
            ittf_id,
            own_ittf_id,
            own_is_wtt_blocked,
            is_cross_league_blocked,
            effective_is_cross_league_blocked,
            match_method,
            is_cross_league_linked,
            source_full_name,
            source_match_name,
            source_name_ja,
            gender,
            source_dob,
            source_birth_year,
            source_nationality_raw,
            source_country_code_ioc,
            sorted_tokens,
            anchor_full_name,
            anchor_country_code_ioc
        from resolved_layer_{{ prev }}

        union all

        select
            s.source_system,
            s.source_priority,
            s.canonical_source_player_id,
            s.source_player_sk,
            coalesce(
                mcl.anchor_source_system,
                ecc.anchor_source_system,
                s.source_system
            ) as anchor_source_system,
            coalesce(
                mcl.anchor_source_player_id,
                ecc.anchor_source_player_id,
                s.canonical_source_player_id
            ) as anchor_source_player_id,
            case
                when mcl.canonical_source_player_id is not null then mcl.anchor_ittf_id
                when ecc.canonical_source_player_id is not null then ecc.anchor_ittf_id
                else s.own_ittf_id
            end as ittf_id,
            s.own_ittf_id,
            s.own_is_wtt_blocked,
            s.is_cross_league_blocked,
            (
                s.effective_is_cross_league_blocked
                or coalesce(mcl.tgt_cross_league_blocked, false)
            ) as effective_is_cross_league_blocked,
            case
                when mcl.canonical_source_player_id is not null then 'manual_cross_league'
                when ecc.canonical_source_player_id is not null
                    then 'exact_cross_league_name_country_dob'
                else s.own_match_method
            end as match_method,
            (
                mcl.canonical_source_player_id is not null
                or ecc.canonical_source_player_id is not null
            ) as is_cross_league_linked,
            s.source_full_name,
            s.source_match_name,
            s.source_name_ja,
            s.gender,
            s.source_dob,
            s.source_birth_year,
            s.source_nationality_raw,
            s.source_country_code_ioc,
            s.sorted_tokens,
            case
                when mcl.canonical_source_player_id is not null then mcl.anchor_full_name
                when ecc.canonical_source_player_id is not null then ecc.anchor_full_name
                else s.source_full_name
            end as anchor_full_name,
            case
                when mcl.canonical_source_player_id is not null
                    then mcl.anchor_country_code_ioc
                when ecc.canonical_source_player_id is not null
                    then ecc.anchor_country_code_ioc
                else s.source_country_code_ioc
            end as anchor_country_code_ioc
        from layer_{{ k }}_own_wtt as s
        left join layer_{{ k }}_mcl as mcl
            on s.canonical_source_player_id = mcl.canonical_source_player_id
        left join layer_{{ k }}_ecc as ecc
            on s.canonical_source_player_id = ecc.canonical_source_player_id
    ),
{% endfor %}
-- Share is_wtt_blocked and is_cross_league_blocked uniformly across all members
-- of a cluster so candidate warnings and conflict assertions stay consistent
-- whether the block sits on the anchor or a linked member.
resolved as (
    select
        rc.*,
        bool_or(rc.own_is_wtt_blocked) over (
            partition by rc.anchor_source_system, rc.anchor_source_player_id
        ) as is_wtt_blocked,
        bool_or(rc.is_cross_league_blocked) over (
            partition by rc.anchor_source_system, rc.anchor_source_player_id
        ) as cluster_is_cross_league_blocked
    from resolved_layer_{{ identity_sources | length }} as rc
),

source_mart_exclusions as (
    select
        'jtta'::text as source_system,
        p.canonical_jtta_player_id as canonical_source_player_id,
        p.is_mart_excluded
    from {{ ref('int_jtta_players') }} as p

    union all

    select
        'uk'::text as source_system,
        p.canonical_uk_player_id as canonical_source_player_id,
        p.is_mart_excluded
    from {{ ref('int_uk_players') }} as p

    union all

    select
        'ukraine'::text as source_system,
        p.canonical_ukraine_player_id as canonical_source_player_id,
        p.is_mart_excluded
    from {{ ref('int_ukraine_players') }} as p

    union all

    select
        'russia'::text as source_system,
        p.canonical_russia_player_id as canonical_source_player_id,
        p.is_mart_excluded
    from {{ ref('int_russia_players') }} as p

    union all

    select
        'korea'::text as source_system,
        p.canonical_korea_player_id as canonical_source_player_id,
        p.is_mart_excluded
    from {{ ref('int_korea_players') }} as p

    union all

    select
        'usa'::text as source_system,
        p.canonical_usa_player_id as canonical_source_player_id,
        p.is_mart_excluded
    from {{ ref('int_usa_players') }} as p
)

select
    r.source_system,
    r.source_priority,
    r.canonical_source_player_id,
    r.source_player_sk,
    {{ player_sk('r.ittf_id', 'r.anchor_source_system', 'r.anchor_source_player_id') }}
        as player_sk,
    r.ittf_id,
    r.own_ittf_id,
    r.own_is_wtt_blocked,
    r.anchor_source_system,
    r.anchor_source_player_id,
    r.match_method,
    (r.ittf_id is not null) as is_wtt_matched,
    r.is_wtt_blocked,
    r.cluster_is_cross_league_blocked as is_cross_league_blocked,
    r.is_cross_league_linked,
    r.source_full_name,
    r.source_match_name,
    r.source_name_ja,
    r.gender,
    r.source_dob,
    r.source_birth_year,
    r.source_nationality_raw,
    r.source_country_code_ioc,
    r.sorted_tokens,
    r.anchor_full_name,
    r.anchor_country_code_ioc,
    w.player_name as wtt_player_name,
    w.dob as wtt_dob,
    w.country_code as wtt_country_code,
    w.organization_code as wtt_organization_code,
    coalesce(me.is_mart_excluded, false) as is_mart_excluded
from resolved as r
left join {{ ref('int_wtt_player_catalog') }} as w
    on r.ittf_id = w.ittf_id
left join source_mart_exclusions as me
    on
        r.source_system = me.source_system
        and r.canonical_source_player_id = me.canonical_source_player_id
