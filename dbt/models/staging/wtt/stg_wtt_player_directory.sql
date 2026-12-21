{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Full WTT/ITTF player directory unpacked from ingest_wtt.player_directory_raw
-- (1 row per player_id). Feeds intermediate_wtt.int_wtt_player_catalog for
-- cross-source identity matching and local Review UI lookup, without inflating
-- marts_wtt.dim_players or marts.dim_players with unplayed profiles.
select
    r.player_id,
    r.player_id::text as ittf_id,
    nullif(btrim(r.payload ->> 'PlayerName'), '') as player_name,
    nullif(btrim(r.payload ->> 'PlayerGivenName'), '') as player_given_name,
    nullif(btrim(r.payload ->> 'PlayerFamilyName'), '') as player_family_name,
    nullif(btrim(r.payload ->> 'CountryCode'), '') as country_code,
    nullif(btrim(r.payload ->> 'CountryName'), '') as country_name,
    nullif(btrim(r.payload ->> 'OrganizationCode'), '') as organization_code,
    nullif(btrim(r.payload ->> 'OrganizationName'), '') as organization_name,
    nullif(btrim(r.payload ->> 'Gender'), '') as gender,
    case
        when nullif(btrim(r.payload ->> 'DOB'), '') ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4} 00:00:00$'
            then to_date(nullif(btrim(r.payload ->> 'DOB'), ''), 'MM/DD/YYYY 00:00:00')
    end as dob,
    nullif(btrim(r.payload ->> 'Handedness'), '') as handedness,
    nullif(btrim(r.payload ->> 'Grip'), '') as grip,
    case
        when nullif(btrim(r.payload ->> 'Handedness'), '') ~* '^right' then 'Right'
        when nullif(btrim(r.payload ->> 'Handedness'), '') ~* '^left' then 'Left'
    end as normalized_hand,
    case
        when nullif(btrim(r.payload ->> 'Grip'), '') ~* '^(shake|handshake|clássico|fl$|st$)'
            then 'Shakehand'
        when nullif(btrim(r.payload ->> 'Grip'), '') ~* '^penhold'
            then 'Penhold'
    end as normalized_grip,
    nullif(btrim(r.payload ->> 'HeadShot'), '') as head_shot
from {{ source('wtt', 'player_directory_raw') }} as r
