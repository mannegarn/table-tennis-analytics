{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Swedish players across Pingisligan Herrar & Damer (ttstat:<id> with
-- exact DOB and mapped IOC country_code from ttstat_players_raw) and
-- Bordtennis-SM senior singles (sbtf:<user_role_id> from SBTF Stupa matches;
-- sbtf_event_participants_raw is archived in ingest_sweden for club/audit context).
--
-- Country mapping normalizes non-standard ttstat.se 3-letter codes (e.g.
-- MLD -> MDA, DEU -> GER, DNK -> DEN, CHE -> SUI) to canonical IOC codes;
-- warn_stg_sweden_players_unmapped_country catches any future unmapped code.
with rubber_appearances as (
    select
        home_player_1_id as source_player_id,
        upstream_source,
        home_player_1_name as player_name,
        gender,
        home_team_name as club_name,
        season,
        season_start_year,
        fetched_at
    from {{ ref('stg_sweden__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null

    union all

    select
        away_player_1_id as source_player_id,
        upstream_source,
        away_player_1_name as player_name,
        gender,
        away_team_name as club_name,
        season,
        season_start_year,
        fetched_at
    from {{ ref('stg_sweden__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and away_player_1_id is not null
),

appearance_summary as (
    select
        source_player_id,
        min(upstream_source) as upstream_source,
        min(season) as first_season,
        max(season) as latest_season,
        max(season_start_year)::smallint as latest_season_start_year,
        max(fetched_at) as appearance_fetched_at
    from rubber_appearances
    group by source_player_id
),

latest_appearance as (
    select distinct on (source_player_id)
        source_player_id,
        player_name,
        gender,
        club_name
    from rubber_appearances
    order by
        source_player_id asc,
        season_start_year desc,
        (club_name is not null) desc,
        (player_name is not null) desc
),

ttstat_bios as (
    select
        'ttstat:' || player_id::text as source_player_id,
        {{ jsonb_text('payload', 'full_name') }} as full_name,
        {{ jsonb_text('payload', 'gender') }} as bio_gender,
        upper({{ jsonb_text('payload', 'country_raw') }}) as country_raw,
        {{ jsonb_safe_iso_date('payload', 'dob') }} as dob,
        {{ jsonb_text('payload', 'first_club') }} as first_club,
        fetched_at as bio_fetched_at
    from {{ source('sweden', 'ttstat_players_raw') }}
),

sbtf_licenses as (
    select distinct on (user_role_id)
        'sbtf:' || user_role_id as source_player_id,
        license_id,
        club_name
    from (
        select
            btrim(pd.value ->> 'user_role_id') as user_role_id,
            nullif(btrim(pd.value -> 'meta_data' ->> 'license_id'), '') as license_id,
            nullif(
                btrim(
                    regexp_replace(
                        coalesce(pd.value ->> 'parent_name', ''), '\s+', ' ', 'g'
                    )
                ),
                ''
            ) as club_name,
            e.event_year
        from {{ source('sweden', 'sbtf_category_matches_raw') }} as r
        inner join {{ source('sweden', 'sbtf_event_targets') }} as e
            on r.event_id = e.event_id
        cross join
            lateral jsonb_array_elements(
                case
                    when jsonb_typeof(r.payload) = 'array' then r.payload
                    else '[]'::jsonb
                end
            ) as m (value)
        cross join
            lateral jsonb_array_elements(
                case
                    when jsonb_typeof(m.value -> 'participants') = 'array'
                        then m.value -> 'participants'
                    else '[]'::jsonb
                end
            ) as side (value)
        cross join
            lateral jsonb_array_elements(
                case
                    when jsonb_typeof(side.value -> 'participant_details') = 'array'
                        then side.value -> 'participant_details'
                    else '[]'::jsonb
                end
            ) as pd (value)
        where
            jsonb_typeof(m.value) = 'object'
            and jsonb_typeof(side.value) = 'object'
            and jsonb_typeof(pd.value) = 'object'
            and btrim(coalesce(pd.value ->> 'user_role_id', '')) ~ '^[1-9][0-9]*$'
    ) as sub
    order by
        user_role_id asc,
        event_year desc,
        (license_id is not null) desc,
        (club_name is not null) desc
),

-- Explicit overrides for non-IOC 3-letter codes observed on ttstat.se
-- (plus ISO3 -> IOC lookup fallback from seeds.iso3_to_ioc_country_codes).
country_overrides (raw_code, ioc_code) as (
    values
        ('MLD', 'MDA'),
        ('DEU', 'GER'),
        ('CHE', 'SUI'),
        ('DNK', 'DEN'),
        ('HRV', 'CRO'),
        ('GRC', 'GRE'),
        ('NLD', 'NED'),
        ('PRT', 'POR'),
        ('BGR', 'BUL'),
        ('SVN', 'SLO'),
        ('TWN', 'TPE'),
        ('IRN', 'IRI'),
        ('NGA', 'NGR'),
        ('ZAF', 'RSA'),
        ('VNM', 'VIE'),
        ('PHL', 'PHI'),
        ('MYS', 'MAS'),
        ('IDN', 'INA'),
        ('LVA', 'LAT'),
        ('CHL', 'CHI'),
        ('URY', 'URU'),
        ('PRY', 'PAR'),
        ('GTM', 'GUA'),
        ('ZWE', 'ZIM'),
        ('SLV', 'ESA'),
        ('DZA', 'ALG'),
        ('AGO', 'ANG'),
        ('BGD', 'BAN'),
        ('BRB', 'BAR'),
        ('BWA', 'BOT'),
        ('KHM', 'CAM'),
        ('CRI', 'CRC'),
        ('SLB', 'SOL'),
        ('KWT', 'KUW'),
        ('LBN', 'LBN'),
        ('LBY', 'LBA'),
        ('MDG', 'MAD'),
        ('MWI', 'MAW'),
        ('MRT', 'MTN'),
        ('MUS', 'MRI'),
        ('MCO', 'MON'),
        ('MNG', 'MGL'),
        ('MMR', 'MYA'),
        ('NPL', 'NEP'),
        ('NIC', 'NCA'),
        ('NER', 'NIG'),
        ('OMN', 'OMA'),
        ('PRI', 'PUR'),
        ('SAU', 'KSA'),
        ('SYC', 'SEY'),
        ('SGP', 'SGP'),
        ('LKA', 'SRI'),
        ('SDN', 'SUD'),
        ('TGO', 'TOG'),
        ('TTO', 'TTO'),
        ('ARE', 'UAE'),
        ('ZMB', 'ZAM')
)

select
    a.source_player_id,
    a.upstream_source,
    coalesce(b.full_name, la.player_name) as player_name,
    coalesce(la.gender, b.bio_gender) as gender,
    b.country_raw,
    coalesce(co.ioc_code, iso.ioc_code, b.country_raw) as country_code,
    b.dob,
    coalesce(la.club_name, sl.club_name, b.first_club) as club_name,
    sl.license_id,
    a.first_season,
    a.latest_season,
    a.latest_season_start_year,
    coalesce(b.bio_fetched_at, a.appearance_fetched_at) as fetched_at
from appearance_summary as a
inner join latest_appearance as la
    on a.source_player_id = la.source_player_id
left join ttstat_bios as b
    on a.source_player_id = b.source_player_id
left join sbtf_licenses as sl
    on a.source_player_id = sl.source_player_id
left join country_overrides as co
    on b.country_raw = co.raw_code
left join {{ ref('iso3_to_ioc_country_codes') }} as iso
    on b.country_raw = iso.iso3_code
