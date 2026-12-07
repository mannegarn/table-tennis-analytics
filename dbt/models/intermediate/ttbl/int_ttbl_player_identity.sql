{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Cross-source identity reconciliation mapping every compiled intra-TTBL player
-- to marts_wtt.dim_players (ittf_id + canonical player_sk) using the hierarchy
-- from docs/database-design.md:
--   1. manual_override (seeds.player_identity_overrides target_ittf_id <> 'NONE')
--   2. manual_block    (seeds.player_identity_overrides target_ittf_id = 'NONE')
--   3. ittf_id (direct upstream wtt_id when populated and valid in WTT)
--   4. exact_name_country_dob (unique male match on folded tokens + DOB + IOC code)
--   5. source_only (TTBL-only player with deterministic source_player_sk)
with ttbl_players as (
    select
        p.canonical_ttbl_player_id,
        p.ttbl_player_sk,
        p.full_name,
        p.dob,
        p.nationality as ttbl_nationality_iso3,
        coalesce(iso.ioc_code, p.nationality) as ttbl_country_code_ioc,
        p.wtt_id,
        {{ normalize_player_name_tokens('p.full_name') }} as sorted_tokens
    from {{ ref('int_ttbl_players') }} as p
    left join {{ ref('iso3_to_ioc_country_codes') }} as iso
        on p.nationality = iso.iso3_code
),

manual_ittf_overrides as (
    select
        nullif(btrim(source_player_id), '') as canonical_ttbl_player_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl'
        and nullif(btrim(target_ittf_id), '') is not null
        and nullif(btrim(source_player_id), '') is not null
        and upper(btrim(target_ittf_id)) <> 'NONE'
),

manual_blocks as (
    select distinct nullif(btrim(source_player_id), '') as canonical_ttbl_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl'
        and nullif(btrim(source_player_id), '') is not null
        and upper(coalesce(btrim(target_ittf_id), '')) = 'NONE'
),

wtt_male as (
    select
        w.ittf_id,
        w.player_name,
        w.dob,
        w.country_code,
        w.organization_code,
        {{ normalize_player_name_tokens('w.player_name') }} as sorted_tokens_name,
        case
            when
                nullif(
                    btrim(
                        coalesce(w.player_given_name, '')
                        || ' '
                        || coalesce(w.player_family_name, '')
                    ),
                    ''
                ) is not null
                then
                    {{ normalize_player_name_tokens(
                        "coalesce(w.player_given_name, '') || ' ' || coalesce(w.player_family_name, '')"
                    ) }}
        end as sorted_tokens_gf
    from {{ ref('wtt__dim_players') }} as w
    where w.gender = 'M'
),

direct_ittf_matches as (
    select
        t.canonical_ttbl_player_id,
        w.ittf_id
    from ttbl_players as t
    inner join {{ ref('wtt__dim_players') }} as w
        on
            t.wtt_id = w.ittf_id
            and coalesce(w.gender, 'M') = 'M'
),

exact_auto_matches as (
    select
        t.canonical_ttbl_player_id,
        min(w.ittf_id) as ittf_id
    from ttbl_players as t
    inner join wtt_male as w
        on
            t.dob is not null
            and t.dob = w.dob
            and t.ttbl_country_code_ioc in (w.country_code, w.organization_code)
            and (
                t.sorted_tokens = w.sorted_tokens_name
                or t.sorted_tokens = w.sorted_tokens_gf
            )
    group by t.canonical_ttbl_player_id
    having count(distinct w.ittf_id) = 1
),

resolved as (
    select
        t.canonical_ttbl_player_id,
        t.ttbl_player_sk as source_player_sk,
        t.full_name as ttbl_full_name,
        t.dob as ttbl_dob,
        t.ttbl_nationality_iso3,
        t.ttbl_country_code_ioc,
        case
            when mo.target_ittf_id is not null then mo.target_ittf_id
            when mb.canonical_ttbl_player_id is not null then null::text
            when di.ittf_id is not null then di.ittf_id
            else ea.ittf_id
        end as ittf_id,
        case
            when mo.target_ittf_id is not null then 'manual_override'
            when mb.canonical_ttbl_player_id is not null then 'manual_block'
            when di.ittf_id is not null then 'ittf_id'
            when ea.ittf_id is not null then 'exact_name_country_dob'
            else 'source_only'
        end as match_method
    from ttbl_players as t
    left join manual_ittf_overrides as mo
        on t.canonical_ttbl_player_id = mo.canonical_ttbl_player_id
    left join manual_blocks as mb
        on t.canonical_ttbl_player_id = mb.canonical_ttbl_player_id
    left join direct_ittf_matches as di
        on t.canonical_ttbl_player_id = di.canonical_ttbl_player_id
    left join exact_auto_matches as ea
        on t.canonical_ttbl_player_id = ea.canonical_ttbl_player_id
)

select
    r.canonical_ttbl_player_id,
    r.source_player_sk,
    {{ player_sk('r.ittf_id', "'ttbl'", 'r.canonical_ttbl_player_id') }} as player_sk,
    r.ittf_id,
    r.match_method,
    (r.ittf_id is not null) as is_wtt_matched,
    r.ttbl_full_name,
    r.ttbl_dob,
    r.ttbl_nationality_iso3,
    r.ttbl_country_code_ioc,
    w.player_name as wtt_player_name,
    w.dob as wtt_dob,
    w.country_code as wtt_country_code,
    w.organization_code as wtt_organization_code
from resolved as r
left join {{ ref('wtt__dim_players') }} as w
    on r.ittf_id = w.ittf_id
