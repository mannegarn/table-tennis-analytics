{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Russian competitions players built STRICTLY from Finished same-gender
-- singles appearances in stg_russia__rubbers (never roster-only or doubles-only
-- players). Enriched with fntr_players_raw bio profiles and PLNT birth_date
-- fallback.
--
-- Key identity rules (verified live):
--   1. name_ru retains raw Cyrillic "Given Family"; player_name,
--      player_given_name, and player_family_name use ICAO Doc 9303 clean
--      transliteration (passing Latin names through untouched).
--   2. country_code = 'RUS' iff fntr_players_raw.region IS NOT NULL AND
--      federal_district IS NOT NULL; NULL otherwise (never parsing city or
--      sport_title for foreign players).
--   3. gender prefers match division gender over bio gender; mismatches are
--      flagged by warn_stg_russia_players_bio_gender_mismatch.
with singles_appearances as (
    select
        home_player_1_id as player_id,
        gender as division_gender,
        home_player_1_given_raw as app_given_raw,
        home_player_1_family_raw as app_family_raw,
        home_player_1_dob as app_dob,
        home_team_name as team_name,
        match_date_local,
        upstream_source,
        fetched_at
    from {{ ref('stg_russia__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        gender as division_gender,
        away_player_1_given_raw as app_given_raw,
        away_player_1_family_raw as app_family_raw,
        away_player_1_dob as app_dob,
        away_team_name as team_name,
        match_date_local,
        upstream_source,
        fetched_at
    from {{ ref('stg_russia__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null
),

appearance_summary as (
    select
        player_id,
        min(match_date_local) as first_match_date,
        max(match_date_local) as latest_match_date,
        max(fetched_at) as app_fetched_at
    from singles_appearances
    group by player_id
),

latest_appearance as (
    select distinct on (player_id)
        player_id,
        division_gender,
        app_given_raw,
        app_family_raw
    from singles_appearances
    order by
        player_id asc,
        (app_given_raw is not null and app_family_raw is not null) desc,
        (upstream_source = 'fntr') desc,
        match_date_local desc nulls last,
        division_gender asc
),

latest_team as (
    select distinct on (player_id)
        player_id,
        team_name as latest_team_name
    from singles_appearances
    where team_name is not null
    order by
        player_id asc,
        match_date_local desc nulls last,
        (upstream_source = 'plnt') desc,
        team_name asc
),

plnt_dob_fallback as (
    select distinct on (player_id)
        player_id,
        app_dob as plnt_dob
    from singles_appearances
    where app_dob is not null
    order by
        player_id asc,
        match_date_local desc nulls last,
        app_dob asc
),

fntr_bios as (
    select
        player_id::text as player_id,
        nullif(btrim(payload ->> 'first_name'), '') as bio_given_raw,
        nullif(btrim(payload ->> 'last_name'), '') as bio_family_raw,
        {{ jsonb_safe_iso_date('payload', 'birthday', allow_timestamp_prefix=true) }}
            as bio_dob,
        case lower(nullif(btrim(payload ->> 'gender'), ''))
            when 'male' then 'M'::text
            when 'm' then 'M'::text
            when 'female' then 'F'::text
            when 'f' then 'F'::text
        end as bio_gender,
        nullif(btrim(payload ->> 'region'), '') as region_ru,
        nullif(btrim(payload ->> 'federal_district'), '') as federal_district_ru,
        nullif(btrim(payload ->> 'city'), '') as city_ru,
        nullif(btrim(payload ->> 'sport_title'), '') as sport_title,
        case {{ normalize_cyrillic_match_key("payload ->> 'playing_hand'") }}
            when 'right' then 'Right'::text
            when 'правая' then 'Right'::text
            when 'правша' then 'Right'::text
            when 'left' then 'Left'::text
            when 'левая' then 'Left'::text
            when 'левша' then 'Left'::text
        end as hand,
        fetched_at as bio_fetched_at
    from {{ source('russia', 'fntr_players_raw') }}
),

merged as (
    select
        s.player_id,
        coalesce(b.bio_given_raw, la.app_given_raw) as given_raw,
        coalesce(b.bio_family_raw, la.app_family_raw) as family_raw,
        coalesce(la.division_gender, b.bio_gender) as gender,
        b.bio_gender,
        coalesce(b.bio_dob, pd.plnt_dob) as dob,
        b.region_ru,
        b.federal_district_ru,
        b.city_ru,
        b.sport_title,
        b.hand,
        (b.player_id is not null) as has_fntr_profile,
        case
            when b.region_ru is not null and b.federal_district_ru is not null
                then 'RUS'::text
        end as country_code,
        lt.latest_team_name,
        s.first_match_date,
        s.latest_match_date,
        coalesce(b.bio_fetched_at, s.app_fetched_at) as fetched_at
    from appearance_summary as s
    inner join latest_appearance as la
        on s.player_id = la.player_id
    left join fntr_bios as b
        on s.player_id = b.player_id
    left join plnt_dob_fallback as pd
        on s.player_id = pd.player_id
    left join latest_team as lt
        on s.player_id = lt.player_id
),

transliterated as (
    select
        m.*,
        nullif(concat_ws(' ', m.given_raw, m.family_raw), '') as name_ru,
        {{ transliterate_cyrillic_ru('m.given_raw') }} as player_given_name,
        {{ transliterate_cyrillic_ru('m.family_raw') }} as player_family_name
    from merged as m
)

select
    player_id,
    coalesce(
        nullif(concat_ws(' ', player_given_name, player_family_name), ''),
        'FNTR Player ' || player_id
    ) as player_name,
    player_given_name,
    player_family_name,
    name_ru,
    gender,
    bio_gender,
    country_code,
    dob,
    extract(year from dob)::smallint as birth_year,
    hand,
    sport_title,
    city_ru,
    region_ru,
    federal_district_ru,
    has_fntr_profile,
    latest_team_name,
    first_match_date,
    latest_match_date,
    fetched_at
from transliterated
