{{ config(
    meta={
        'review_ui_fix': {
            'kind': 'correction',
            'table': 'wtt_player_alias',
            'hint': 'Fix or undo the invalid WTT player merge on Saved fixes.',
        }
    }
) }}

-- Assert every active row in corrections.wtt_player_alias references two real,
-- distinct, same-gender WTT catalog players, has no chains, and creates no
-- self-matches in int_wtt_senior_singles.
with aliases as (
    select
        alias_ittf_id,
        canonical_ittf_id,
        notes
    from {{ ref('wtt_player_alias_overrides') }}
),

alias_errors as (
    select
        a.alias_ittf_id,
        a.canonical_ittf_id,
        case
            when a.alias_ittf_id = a.canonical_ittf_id
                then 'alias_equals_canonical'
            when p_alias.ittf_id is null
                then 'unknown_alias_ittf_id'
            when p_canon.ittf_id is null
                then 'unknown_canonical_ittf_id'
            when
                p_alias.gender in ('M', 'F')
                and p_canon.gender in ('M', 'F')
                and p_alias.gender <> p_canon.gender
                then 'gender_mismatch'
            when chain.alias_ittf_id is not null
                then 'chained_alias_target'
            when
                not coalesce(p_canon.in_wtt_dim_players, false)
                and exists (
                    select 1
                    from {{ ref('int_wtt_senior_singles') }} as s
                    where
                        s.p1_player_id = a.canonical_ittf_id
                        or s.p2_player_id = a.canonical_ittf_id
                )
                then 'canonical_missing_from_wtt_dim_players'
        end as error_reason
    from aliases as a
    left join {{ ref('int_wtt_player_catalog') }} as p_alias
        on a.alias_ittf_id::text = p_alias.ittf_id
    left join {{ ref('int_wtt_player_catalog') }} as p_canon
        on a.canonical_ittf_id::text = p_canon.ittf_id
    left join aliases as chain
        on a.canonical_ittf_id = chain.alias_ittf_id
),

self_matches as (
    select
        p1_player_id as alias_ittf_id,
        p2_player_id as canonical_ittf_id,
        'creates_self_match:' || event_id::text || ':' || document_code as error_reason
    from {{ ref('int_wtt_senior_singles') }}
    where
        p1_player_id is not null
        and p1_player_id = p2_player_id
)

select
    alias_ittf_id,
    canonical_ittf_id,
    error_reason
from alias_errors
where error_reason is not null

union all

select
    alias_ittf_id,
    canonical_ittf_id,
    error_reason
from self_matches
