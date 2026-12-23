{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per per-season PZTS player_id combining players_raw (birth_year,
-- structured surname/given_name, country_name_pl), teams_raw rosters
-- (license_number, roster stats), and Finished stg_pl_superliga__rubbers
-- appearances. Keeps (team_id, team_name) and (full_name_raw, surname,
-- given_name) coupled from a single chosen source, restricts team_id to
-- in-scope stg_pl_superliga__teams (so 1. liga reserve players playing up
-- attach to their Superliga/Ekstraklasa club), and maps Polish country names
-- to 3-letter IOC codes in the outer query.
with valid_teams as (
    select
        team_id,
        team_name
    from {{ ref('stg_pl_superliga__teams') }}
),

profile_rows as (
    select
        p.player_id,
        p.league_id,
        p.season,
        p.season_start_year::smallint as season_start_year,
        p.division,
        nullif(btrim(p.payload ->> 'full_name'), '') as full_name_raw,
        nullif(btrim(p.payload ->> 'surname'), '') as surname,
        nullif(btrim(p.payload ->> 'given_name'), '') as given_name,
        {{ jsonb_safe_int('p.payload', 'birth_year', 'smallint', positive_only=true) }}
            as raw_birth_year,
        nullif(btrim(p.payload ->> 'country_name_pl'), '') as country_name_pl,
        {{ jsonb_safe_int('p.payload', 'team_id', 'bigint', positive_only=true) }}
            as profile_team_id,
        nullif(btrim(p.payload ->> 'team_name'), '') as profile_team_name,
        p.fetched_at
    from {{ source('pl_superliga', 'players_raw') }} as p
    where p.received_count > 0
),

roster_raw as (
    select
        {{ jsonb_safe_int('rp.value', 'player_id', 'bigint', positive_only=true) }} as player_id,
        t.league_id,
        t.season,
        t.season_start_year::smallint as season_start_year,
        t.division,
        t.team_id,
        nullif(btrim(t.payload ->> 'team_name'), '') as team_name,
        nullif(btrim(rp.value ->> 'full_name'), '') as full_name_raw,
        nullif(btrim(rp.value ->> 'surname'), '') as surname,
        nullif(btrim(rp.value ->> 'given_name'), '') as given_name,
        nullif(btrim(rp.value ->> 'country_name_pl'), '') as country_name_pl,
        nullif(btrim(rp.value ->> 'license_number'), '') as license_number,
        {{ jsonb_safe_int('rp.value', 'matches_played', 'smallint') }} as roster_matches_played,
        {{ jsonb_safe_int('rp.value', 'wins', 'smallint') }} as roster_wins,
        {{ jsonb_safe_int('rp.value', 'losses', 'smallint') }} as roster_losses,
        {{ jsonb_safe_int('rp.value', 'win_rate_pct', 'smallint') }} as roster_win_rate_pct,
        rp.ord as row_ord,
        t.fetched_at
    from {{ source('pl_superliga', 'teams_raw') }} as t
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(t.payload -> 'roster') = 'array'
                    then t.payload -> 'roster'
                else '[]'::jsonb
            end
        ) with ordinality as rp (value, ord)
    where jsonb_typeof(rp.value) = 'object'
),

roster_rows as (
    select distinct on (player_id)
        player_id,
        league_id,
        season,
        season_start_year,
        division,
        team_id,
        team_name,
        full_name_raw,
        surname,
        given_name,
        country_name_pl,
        license_number,
        roster_matches_played,
        roster_wins,
        roster_losses,
        roster_win_rate_pct,
        fetched_at
    from roster_raw
    where player_id is not null
    order by
        player_id asc,
        season_start_year desc,
        team_id desc,
        row_ord asc
),

rubber_player_appearances as (
    select
        r.home_player_1_id::bigint as player_id,
        r.league_id,
        r.season,
        r.season_start_year,
        r.division,
        r.home_team_id as team_id,
        r.home_team_name as team_name,
        r.home_player_1_name as full_name_raw,
        r.discipline,
        r.game_state,
        r.match_id,
        r.rubber_number,
        1::smallint as slot_ord,
        r.fetched_at
    from {{ ref('stg_pl_superliga__rubbers') }} as r
    where r.home_player_1_id is not null

    union all

    select
        r.home_player_2_id::bigint as player_id,
        r.league_id,
        r.season,
        r.season_start_year,
        r.division,
        r.home_team_id as team_id,
        r.home_team_name as team_name,
        r.home_player_2_name as full_name_raw,
        r.discipline,
        r.game_state,
        r.match_id,
        r.rubber_number,
        2::smallint as slot_ord,
        r.fetched_at
    from {{ ref('stg_pl_superliga__rubbers') }} as r
    where r.home_player_2_id is not null

    union all

    select
        r.away_player_1_id::bigint as player_id,
        r.league_id,
        r.season,
        r.season_start_year,
        r.division,
        r.away_team_id as team_id,
        r.away_team_name as team_name,
        r.away_player_1_name as full_name_raw,
        r.discipline,
        r.game_state,
        r.match_id,
        r.rubber_number,
        3::smallint as slot_ord,
        r.fetched_at
    from {{ ref('stg_pl_superliga__rubbers') }} as r
    where r.away_player_1_id is not null

    union all

    select
        r.away_player_2_id::bigint as player_id,
        r.league_id,
        r.season,
        r.season_start_year,
        r.division,
        r.away_team_id as team_id,
        r.away_team_name as team_name,
        r.away_player_2_name as full_name_raw,
        r.discipline,
        r.game_state,
        r.match_id,
        r.rubber_number,
        4::smallint as slot_ord,
        r.fetched_at
    from {{ ref('stg_pl_superliga__rubbers') }} as r
    where r.away_player_2_id is not null
),

match_player_stats as (
    select
        player_id,
        count(*) filter (
            where game_state = 'Finished' and discipline = 'singles'
        )::integer as singles_rubbers_played,
        count(*) filter (
            where game_state = 'Finished' and discipline = 'doubles'
        )::integer as doubles_rubbers_played
    from rubber_player_appearances
    group by player_id
),

match_player_fallback as (
    select distinct on (player_id)
        player_id,
        league_id,
        season,
        season_start_year,
        division,
        team_id,
        team_name,
        full_name_raw,
        fetched_at
    from rubber_player_appearances
    order by
        player_id asc,
        season_start_year desc,
        (team_id is null) asc,
        match_id desc,
        rubber_number desc,
        slot_ord asc
),

all_player_ids as (
    select player_id from profile_rows
    union
    select player_id
    from roster_rows
    where player_id is not null
    union
    select player_id
    from match_player_fallback
    where player_id is not null
),

compiled as (
    select
        ids.player_id as player_id_num,
        ids.player_id::text as player_id,
        coalesce(pr.league_id, rr.league_id, mf.league_id) as league_id,
        coalesce(pr.season, rr.season, mf.season) as season,
        coalesce(
            pr.season_start_year, rr.season_start_year, mf.season_start_year
        ) as season_start_year,
        coalesce(pr.division, rr.division, mf.division) as division,
        -- Pick (team_id, team_name) together from the first in-scope club so
        -- 1. liga reserve players playing up attach to their top-flight club
        -- and never emit an out-of-scope FK or decoupled team_name.
        case
            when rr.team_id is not null then rr.team_id
            when mf.team_id is not null then mf.team_id
            when pvt.team_id is not null then pvt.team_id
        end as team_id,
        case
            when rr.team_id is not null then rr.team_name
            when mf.team_id is not null then mf.team_name
            when pvt.team_id is not null then coalesce(pr.profile_team_name, pvt.team_name)
        end as team_name,
        pr.profile_team_id,
        pr.profile_team_name,
        -- Keep (full_name_raw, surname, given_name) coupled from a single source.
        case
            when pr.full_name_raw is not null then pr.full_name_raw
            when rr.full_name_raw is not null then rr.full_name_raw
            else mf.full_name_raw
        end as full_name_raw,
        case
            when pr.full_name_raw is not null then pr.surname
            when rr.full_name_raw is not null then rr.surname
        end as surname,
        case
            when pr.full_name_raw is not null then pr.given_name
            when rr.full_name_raw is not null then rr.given_name
        end as given_name,
        case
            when pr.raw_birth_year between 1900 and 2100 then pr.raw_birth_year
        end as birth_year,
        coalesce(pr.country_name_pl, rr.country_name_pl) as country_name_pl,
        lower(
            btrim(
                regexp_replace(
                    translate(
                        coalesce(pr.country_name_pl, rr.country_name_pl),
                        'ĄĆĘŁŃÓŚŹŻ',
                        'ąćęłńóśźż'
                    ),
                    '\s+',
                    ' ',
                    'g'
                )
            )
        ) as country_name_key,
        rr.license_number,
        rr.roster_matches_played,
        rr.roster_wins,
        rr.roster_losses,
        rr.roster_win_rate_pct,
        coalesce(ms.singles_rubbers_played, 0) as singles_rubbers_played,
        coalesce(ms.doubles_rubbers_played, 0) as doubles_rubbers_played,
        coalesce(pr.fetched_at, rr.fetched_at, mf.fetched_at) as fetched_at
    from all_player_ids as ids
    left join profile_rows as pr
        on ids.player_id = pr.player_id
    left join valid_teams as pvt
        on pr.profile_team_id = pvt.team_id
    left join roster_rows as rr
        on ids.player_id = rr.player_id
    left join match_player_fallback as mf
        on ids.player_id = mf.player_id
    left join match_player_stats as ms
        on ids.player_id = ms.player_id
)

select
    c.player_id,
    c.player_id_num,
    c.league_id,
    c.league_id::text as source_event_id,
    c.season,
    c.season_start_year,
    c.division,
    case c.division
        when 'men_superliga' then 'men'
        when 'women_ekstraklasa' then 'women'
    end as gender,
    c.team_id,
    c.team_name,
    c.profile_team_id,
    c.profile_team_name,
    c.full_name_raw,
    c.surname,
    c.given_name,
    case
        when c.given_name is not null and c.surname is not null
            then c.given_name || ' ' || upper(c.surname)
        else c.full_name_raw
    end as player_name,
    c.birth_year,
    c.country_name_pl,
    case c.country_name_key
        when 'albania' then 'ALB'
        when 'algieria' then 'ALG'
        when 'anglia' then 'ENG'
        when 'arabia saudyjska' then 'KSA'
        when 'argentyna' then 'ARG'
        when 'armenia' then 'ARM'
        when 'australia' then 'AUS'
        when 'austria' then 'AUT'
        when 'azerbejdżan' then 'AZE'
        when 'bahrajn' then 'BRN'
        when 'belgia' then 'BEL'
        when 'białoruś' then 'BLR'
        when 'bośnia i hercegowina' then 'BIH'
        when 'brazylia' then 'BRA'
        when 'bułgaria' then 'BUL'
        when 'chile' then 'CHI'
        when 'chiny' then 'CHN'
        when 'chorwacja' then 'CRO'
        when 'cypr' then 'CYP'
        when 'czarnogóra' then 'MNE'
        when 'czechy' then 'CZE'
        when 'dania' then 'DEN'
        when 'egipt' then 'EGY'
        when 'ekwador' then 'ECU'
        when 'estonia' then 'EST'
        when 'filipiny' then 'PHI'
        when 'finlandia' then 'FIN'
        when 'francja' then 'FRA'
        when 'grecja' then 'GRE'
        when 'gruzja' then 'GEO'
        when 'hiszpania' then 'ESP'
        when 'holandia' then 'NED'
        when 'hongkong' then 'HKG'
        when 'indie' then 'IND'
        when 'indonezja' then 'INA'
        when 'iran' then 'IRI'
        when 'irlandia' then 'IRL'
        when 'islandia' then 'ISL'
        when 'izrael' then 'ISR'
        when 'japonia' then 'JPN'
        when 'jordania' then 'JOR'
        when 'kamerun' then 'CMR'
        when 'kanada' then 'CAN'
        when 'katar' then 'QAT'
        when 'kazachstan' then 'KAZ'
        when 'kolumbia' then 'COL'
        when 'korea południowa' then 'KOR'
        when 'korea północna' then 'PRK'
        when 'kosowo' then 'KOS'
        when 'kuba' then 'CUB'
        when 'liban' then 'LBN'
        when 'litwa' then 'LTU'
        when 'luksemburg' then 'LUX'
        when 'łotwa' then 'LAT'
        when 'macedonia północna' then 'MKD'
        when 'makau' then 'MAC'
        when 'malezja' then 'MAS'
        when 'malta' then 'MLT'
        when 'maroko' then 'MAR'
        when 'meksyk' then 'MEX'
        when 'mołdawia' then 'MDA'
        when 'monako' then 'MON'
        when 'niderlandy' then 'NED'
        when 'niemcy' then 'GER'
        when 'nigeria' then 'NGR'
        when 'norwegia' then 'NOR'
        when 'nowa zelandia' then 'NZL'
        when 'paragwaj' then 'PAR'
        when 'peru' then 'PER'
        when 'polska' then 'POL'
        when 'portoryko' then 'PUR'
        when 'portugalia' then 'POR'
        when 'republika południowej afryki' then 'RSA'
        when 'rosja' then 'RUS'
        when 'rumunia' then 'ROU'
        when 'senegal' then 'SEN'
        when 'serbia' then 'SRB'
        when 'singapur' then 'SGP'
        when 'słowacja' then 'SVK'
        when 'słowenia' then 'SLO'
        when 'stany zjednoczone' then 'USA'
        when 'szkocja' then 'SCO'
        when 'szwajcaria' then 'SUI'
        when 'szwecja' then 'SWE'
        when 'tajlandia' then 'THA'
        when 'tajwan' then 'TPE'
        when 'tunezja' then 'TUN'
        when 'turcja' then 'TUR'
        when 'ukraina' then 'UKR'
        when 'urugwaj' then 'URU'
        when 'uzbekistan' then 'UZB'
        when 'walia' then 'WAL'
        when 'wenezuela' then 'VEN'
        when 'węgry' then 'HUN'
        when 'wielka brytania' then 'GBR'
        when 'wietnam' then 'VIE'
        when 'włochy' then 'ITA'
        when 'zjednoczone emiraty arabskie' then 'UAE'
    end as country_code,
    c.license_number,
    c.roster_matches_played,
    c.roster_wins,
    c.roster_losses,
    c.roster_win_rate_pct,
    c.singles_rubbers_played,
    c.doubles_rubbers_played,
    c.fetched_at
from compiled as c
