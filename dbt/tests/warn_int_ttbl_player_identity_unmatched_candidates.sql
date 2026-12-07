{{ config(severity='warn') }}

-- Surface any source_only TTBL player whose folded sorted-token name matches a
-- male player in marts_wtt.dim_players so new missing-DOB or country-mismatch
-- stars can be verified and added to seeds.player_identity_overrides.
with unmatched_ttbl as materialized (
    select
        canonical_ttbl_player_id,
        ttbl_full_name,
        ttbl_dob,
        ttbl_country_code_ioc,
        {{ normalize_player_name_tokens('ttbl_full_name') }} as sorted_tokens
    from {{ ref('int_ttbl_player_identity') }}
    where match_method = 'source_only'
),

wtt_male as materialized (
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
    where gender = 'M'
),

wtt_male_tokens as materialized (
    select
        ittf_id,
        player_name,
        dob,
        organization_code,
        sorted_tokens_name as sorted_tokens
    from wtt_male
    where sorted_tokens_name is not null

    union

    select
        ittf_id,
        player_name,
        dob,
        organization_code,
        sorted_tokens_gf as sorted_tokens
    from wtt_male
    where sorted_tokens_gf is not null
)

select
    t.canonical_ttbl_player_id,
    t.ttbl_full_name,
    t.ttbl_dob,
    t.ttbl_country_code_ioc,
    w.ittf_id as candidate_ittf_id,
    w.player_name as candidate_wtt_name,
    w.dob as candidate_wtt_dob,
    w.organization_code as candidate_wtt_org
from unmatched_ttbl as t
inner join wtt_male_tokens as w
    on t.sorted_tokens = w.sorted_tokens
