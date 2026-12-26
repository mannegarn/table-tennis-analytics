{{ config(severity='warn') }}

-- Surface domestic-league players who carry a non-null upstream direct WTT/ITTF
-- ID (ttbl.wtt_id or ettu.ittf_id) that did not resolve in int_player_identity
-- (for example because the ID is missing from int_wtt_player_catalog or WTT
-- reports the opposite gender, such as SOARES Caetana). Excludes rows with an
-- explicit manual override or WTT block.
with direct_ids as (
    select
        'ttbl'::text as source_system,
        canonical_ttbl_player_id as canonical_source_player_id,
        full_name,
        gender,
        nullif(btrim(wtt_id), '') as direct_wtt_id
    from {{ ref('int_ttbl_players') }}
    where nullif(btrim(wtt_id), '') is not null

    union all

    select
        'ettu'::text as source_system,
        canonical_ettu_player_id as canonical_source_player_id,
        full_name,
        gender,
        nullif(btrim(ittf_id), '') as direct_wtt_id
    from {{ ref('int_ettu_players') }}
    where nullif(btrim(ittf_id), '') is not null

    union all

    select
        'results_ittf'::text as source_system,
        canonical_results_ittf_player_id as canonical_source_player_id,
        full_name,
        gender,
        nullif(btrim(ittf_id), '') as direct_wtt_id
    from {{ ref('int_results_ittf_players') }}
    where nullif(btrim(ittf_id), '') is not null

    union all

    select
        'ukraine'::text as source_system,
        canonical_ukraine_player_id as canonical_source_player_id,
        full_name,
        gender,
        nullif(btrim(ittf_id), '') as direct_wtt_id
    from {{ ref('int_ukraine_players') }}
    where nullif(btrim(ittf_id), '') is not null
)

select
    d.source_system,
    d.canonical_source_player_id,
    d.full_name,
    d.gender as source_gender,
    d.direct_wtt_id,
    w.player_name as wtt_player_name,
    w.gender as wtt_gender,
    case
        when w.ittf_id is null then 'missing_from_wtt_catalog'
        when coalesce(w.gender, d.gender) <> d.gender then 'wtt_gender_mismatch'
        else 'unlinked_other'
    end as rejection_reason
from direct_ids as d
inner join {{ ref('int_player_identity') }} as i
    on
        d.source_system = i.source_system
        and d.canonical_source_player_id = i.canonical_source_player_id
left join {{ ref('int_wtt_player_catalog') }} as w
    on d.direct_wtt_id = w.ittf_id
where
    i.ittf_id is null
    and not i.own_is_wtt_blocked
    and i.match_method not in ('manual_override', 'manual_block')
