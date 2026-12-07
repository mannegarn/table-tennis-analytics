{{ config(severity='warn') }}

-- Surface EVERY possible female WTT match for any source_only TTBL Damen player
-- whose folded sorted-token name matches a female player in marts_wtt.dim_players.
-- Players with manual_override or manual_block ('NONE') are excluded so verified
-- links and confirmed non-matches stay silent on future builds.
with unmatched_ttbl_damen as materialized (
    select
        canonical_ttbl_damen_player_id,
        ttbl_damen_full_name,
        ttbl_damen_country_code_ioc,
        {{ normalize_player_name_tokens('ttbl_damen_full_name') }} as sorted_tokens
    from {{ ref('int_ttbl_damen_player_identity') }}
    where match_method = 'source_only'
),

wtt_female as materialized (
    select
        ittf_id,
        player_name,
        dob,
        country_code,
        organization_code,
        {{ normalize_player_name_tokens('player_name') }} as sorted_tokens_name,
        case
            when
                nullif(
                    btrim(
                        coalesce(player_given_name, '')
                        || ' '
                        || coalesce(player_family_name, '')
                    ),
                    ''
                ) is not null
                then
                    {{ normalize_player_name_tokens(
                        "coalesce(player_given_name, '') || ' ' || coalesce(player_family_name, '')"
                    ) }}
        end as sorted_tokens_gf
    from {{ ref('wtt__dim_players') }}
    where gender = 'F'
),

wtt_female_tokens as materialized (
    select
        ittf_id,
        player_name,
        dob,
        country_code,
        organization_code,
        sorted_tokens_name as sorted_tokens
    from wtt_female
    where sorted_tokens_name is not null

    union

    select
        ittf_id,
        player_name,
        dob,
        country_code,
        organization_code,
        sorted_tokens_gf as sorted_tokens
    from wtt_female
    where sorted_tokens_gf is not null
)

select
    t.canonical_ttbl_damen_player_id,
    t.ttbl_damen_full_name,
    t.ttbl_damen_country_code_ioc,
    w.ittf_id as candidate_ittf_id,
    w.player_name as candidate_wtt_name,
    w.dob as candidate_wtt_dob,
    w.country_code as candidate_wtt_country,
    w.organization_code as candidate_wtt_org,
    coalesce(
        t.ttbl_damen_country_code_ioc is not null
        and t.ttbl_damen_country_code_ioc in (w.country_code, w.organization_code),
        false
    ) as same_country
from unmatched_ttbl_damen as t
inner join wtt_female_tokens as w
    on t.sorted_tokens = w.sorted_tokens
