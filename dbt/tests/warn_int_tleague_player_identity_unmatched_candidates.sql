{{ config(severity='warn') }}

-- Surface any source_only T.League player whose romanized name tokens match a
-- same-gender player in marts_wtt.dim_players (e.g. missing DOB in WTT or
-- country-code difference) so they can be verified and added to
-- seeds.player_identity_overrides.
with unmatched_tleague as (
    select
        canonical_tleague_player_id,
        tleague_name_en,
        tleague_name_ja,
        tleague_gender,
        tleague_dob,
        tleague_country_code,
        {{ normalize_player_name_tokens('tleague_name_en') }} as sorted_tokens
    from {{ ref('int_tleague_player_identity') }}
    where
        match_method = 'source_only'
        and tleague_name_en is not null
),

wtt_players as (
    select
        ittf_id,
        player_name,
        gender,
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
    where gender in ('M', 'F')
)

select
    t.canonical_tleague_player_id,
    t.tleague_name_en,
    t.tleague_name_ja,
    t.tleague_gender,
    t.tleague_dob,
    t.tleague_country_code,
    w.ittf_id as candidate_ittf_id,
    w.player_name as candidate_wtt_name,
    w.dob as candidate_wtt_dob,
    w.organization_code as candidate_wtt_org
from unmatched_tleague as t
inner join wtt_players as w
    on
        t.tleague_gender = w.gender
        and (
            t.sorted_tokens = w.sorted_tokens_name
            or t.sorted_tokens = w.sorted_tokens_gf
            or (
                t.tleague_dob is not null
                and t.tleague_dob = w.dob
                and t.tleague_country_code in (w.country_code, w.organization_code)
            )
        )
