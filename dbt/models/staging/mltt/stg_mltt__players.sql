{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per distinct MLTT player UUID appearing in stg_mltt__rubbers
-- (excluding unplayed combine/free-agent roster stubs and the 'Free Agent'
-- pseudo-team object). Aggregates attributes deterministically by latest tie
-- date and maps citizenship -> 3-letter IOC country_code in the outer query
-- so citizenship and country_code never decouple.
with rubber_player_ids as (
    select home_player_1_id as player_id from {{ ref('stg_mltt__rubbers') }}
    where home_player_1_id is not null
    union
    select home_player_2_id as player_id from {{ ref('stg_mltt__rubbers') }}
    where home_player_2_id is not null
    union
    select away_player_1_id as player_id from {{ ref('stg_mltt__rubbers') }}
    where away_player_1_id is not null
    union
    select away_player_2_id as player_id from {{ ref('stg_mltt__rubbers') }}
    where away_player_2_id is not null
),

finished_counts as (
    select
        pa.player_id,
        count(*) filter (where pa.discipline = 'singles')::integer as singles_rubbers_played,
        count(*) filter (where pa.discipline = 'doubles')::integer as doubles_rubbers_played
    from (
        select
            home_player_1_id as player_id,
            discipline
        from {{ ref('stg_mltt__rubbers') }}
        where game_state = 'Finished' and home_player_1_id is not null
        union all
        select
            home_player_2_id as player_id,
            discipline
        from {{ ref('stg_mltt__rubbers') }}
        where game_state = 'Finished' and home_player_2_id is not null
        union all
        select
            away_player_1_id as player_id,
            discipline
        from {{ ref('stg_mltt__rubbers') }}
        where game_state = 'Finished' and away_player_1_id is not null
        union all
        select
            away_player_2_id as player_id,
            discipline
        from {{ ref('stg_mltt__rubbers') }}
        where game_state = 'Finished' and away_player_2_id is not null
    ) as pa
    group by pa.player_id
),

matches_slim as materialized (
    select
        m.match_id as tie_id,
        case
            when jsonb_typeof(m.payload -> 'teamA') = 'object'
                then (m.payload -> 'teamA') - 'free_agents' - 'team_info'
        end as team_a_body,
        case
            when jsonb_typeof(m.payload -> 'teamB') = 'object'
                then (m.payload -> 'teamB') - 'free_agents' - 'team_info'
        end as team_b_body
    from {{ source('mltt', 'matches_raw') }} as m
),

rubber_player_objects as materialized (
    select
        t.tie_id,
        t.season_number,
        t.match_date_local,
        t.match_start_utc,
        t.match_datetime_local,
        slot.rubber_number::smallint as rubber_number,
        side.side_ord::smallint as side_ord,
        case side.side_key
            when 'teamA' then t.home_team_id
            when 'teamB' then t.away_team_id
        end as team_id,
        case side.side_key
            when 'teamA' then t.home_team_name
            when 'teamB' then t.away_team_name
        end as team_name,
        case side.side_key
            when 'teamA' then t.home_team_region
            when 'teamB' then t.away_team_region
        end as team_region,
        case
            when
                side.side_key = 'teamA'
                and jsonb_typeof(ms.team_a_body -> slot.slot_name) = 'object'
                and jsonb_typeof(
                    ms.team_a_body -> slot.slot_name -> slot.player_key
                ) = 'object'
                then ms.team_a_body -> slot.slot_name -> slot.player_key
            when
                side.side_key = 'teamB'
                and jsonb_typeof(ms.team_b_body -> slot.slot_name) = 'object'
                and jsonb_typeof(
                    ms.team_b_body -> slot.slot_name -> slot.player_key
                ) = 'object'
                then ms.team_b_body -> slot.slot_name -> slot.player_key
        end as player_json
    from matches_slim as ms
    inner join {{ ref('stg_mltt__ties') }} as t
        on ms.tie_id = t.tie_id
    cross join (
        values
            (1, 'teamA'),
            (2, 'teamB')
    ) as side (side_ord, side_key)
    cross join (
        values
            (1, 'singles_1', 'player'),
            (2, 'singles_2', 'player'),
            (3, 'doubles_1', 'playerA'),
            (3, 'doubles_1', 'playerB'),
            (4, 'singles_3', 'player'),
            (5, 'singles_4', 'player')
    ) as slot (rubber_number, slot_name, player_key)
),

observations as (
    select
        lower(btrim(rpo.player_json ->> 'id')) as player_id,
        rpo.tie_id,
        rpo.season_number,
        rpo.match_date_local,
        rpo.match_start_utc,
        rpo.match_datetime_local,
        rpo.rubber_number,
        rpo.side_ord,
        rpo.team_id,
        rpo.team_name,
        rpo.team_region,
        upper(nullif(btrim(rpo.player_json ->> 'spindexId'), '')) as spindex_id,
        nullif(
            btrim(regexp_replace(coalesce(rpo.player_json ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as player_name,
        case lower(btrim(coalesce(rpo.player_json ->> 'gender', '')))
            when 'male' then 'M'
            when 'female' then 'F'
        end as gender,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(rpo.player_json ->> 'citizenship', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as citizenship,
        nullif(
            btrim(
                regexp_replace(
                    coalesce(rpo.player_json ->> 'residence', ''), '\s+', ' ', 'g'
                )
            ),
            ''
        ) as residence,
        case lower(btrim(coalesce(rpo.player_json ->> 'playingHand', '')))
            when 'left' then 'Left'
            when 'right' then 'Right'
        end as playing_hand,
        {{ jsonb_safe_bool('rpo.player_json', 'usEligible', 'null::boolean') }} as us_eligible,
        {{ jsonb_safe_int('rpo.player_json', 'mlttRating', 'integer', positive_only=true) }}
            as mltt_rating
    from rubber_player_objects as rpo
    where
        rpo.player_json is not null
        and jsonb_typeof(rpo.player_json -> 'id') = 'string'
        and lower(btrim(rpo.player_json ->> 'id'))
        ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
),

scoped_observations as (
    select o.*
    from observations as o
    inner join rubber_player_ids as rpi
        on o.player_id = rpi.player_id
),

latest_team_per_player as (
    select distinct on (so.player_id)
        so.player_id,
        so.team_id as latest_team_id,
        so.team_name as latest_team_name,
        so.team_region as latest_team_region
    from scoped_observations as so
    where so.team_id is not null
    order by
        so.player_id asc,
        so.season_number desc nulls last,
        so.match_date_local desc nulls last,
        so.match_start_utc desc nulls last,
        so.match_datetime_local desc nulls last,
        so.tie_id desc,
        so.rubber_number desc,
        so.side_ord asc
),

compiled as (
    select
        so.player_id,
        (
            array_agg(
                so.spindex_id
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.spindex_id asc
            ) filter (where so.spindex_id is not null)
        )[1] as spindex_id,
        (
            array_agg(
                so.player_name
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.player_name asc
            ) filter (where so.player_name is not null)
        )[1] as player_name,
        (
            array_agg(
                so.gender
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.gender asc
            ) filter (where so.gender is not null)
        )[1] as gender,
        (
            array_agg(
                so.citizenship
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.citizenship asc
            ) filter (where so.citizenship is not null)
        )[1] as citizenship,
        (
            array_agg(
                so.residence
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.residence asc
            ) filter (where so.residence is not null)
        )[1] as residence,
        (
            array_agg(
                so.playing_hand
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.playing_hand asc
            ) filter (where so.playing_hand is not null)
        )[1] as playing_hand,
        (
            array_agg(
                so.us_eligible
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.us_eligible asc
            ) filter (where so.us_eligible is not null)
        )[1] as us_eligible,
        (
            array_agg(
                so.mltt_rating
                order by
                    so.season_number desc nulls last,
                    so.match_date_local desc nulls last,
                    so.match_start_utc desc nulls last,
                    so.match_datetime_local desc nulls last,
                    so.tie_id desc,
                    so.rubber_number desc,
                    so.side_ord asc,
                    so.mltt_rating asc
            ) filter (where so.mltt_rating is not null)
        )[1] as latest_mltt_rating,
        min(so.season_number)::integer as first_season_number,
        max(so.season_number)::integer as latest_season_number,
        max(so.match_date_local) as latest_match_date,
        (count(distinct so.gender) filter (where so.gender is not null) > 1)
            as has_gender_conflict,
        (count(distinct so.spindex_id) filter (where so.spindex_id is not null) > 1)
            as has_spindex_conflict
    from scoped_observations as so
    group by so.player_id
)

select
    c.player_id,
    c.spindex_id,
    c.player_name,
    c.gender,
    c.citizenship,
    case lower(c.citizenship)
        when 'albania' then 'ALB'
        when 'algeria' then 'ALG'
        when 'andorra' then 'AND'
        when 'argentina' then 'ARG'
        when 'armenia' then 'ARM'
        when 'australia' then 'AUS'
        when 'austria' then 'AUT'
        when 'azerbaijan' then 'AZE'
        when 'belarus' then 'BLR'
        when 'belgium' then 'BEL'
        when 'bosnia and herzegovina' then 'BIH'
        when 'brazil' then 'BRA'
        when 'bulgaria' then 'BUL'
        when 'canada' then 'CAN'
        when 'chile' then 'CHI'
        when 'china' then 'CHN'
        when 'chinese taipei' then 'TPE'
        when 'colombia' then 'COL'
        when 'croatia' then 'CRO'
        when 'cuba' then 'CUB'
        when 'cyprus' then 'CYP'
        when 'czech republic' then 'CZE'
        when 'czechia' then 'CZE'
        when 'denmark' then 'DEN'
        when 'dominican republic' then 'DOM'
        when 'ecuador' then 'ECU'
        when 'egypt' then 'EGY'
        when 'england' then 'ENG'
        when 'estonia' then 'EST'
        when 'faroe islands' then 'FRO'
        when 'finland' then 'FIN'
        when 'france' then 'FRA'
        when 'georgia' then 'GEO'
        when 'germany' then 'GER'
        when 'great britain' then 'GBR'
        when 'greece' then 'GRE'
        when 'hong kong' then 'HKG'
        when 'hong kong, china' then 'HKG'
        when 'hungary' then 'HUN'
        when 'iceland' then 'ISL'
        when 'india' then 'IND'
        when 'indonesia' then 'INA'
        when 'iran' then 'IRI'
        when 'iran, islamic republic of' then 'IRI'
        when 'ireland' then 'IRL'
        when 'israel' then 'ISR'
        when 'italy' then 'ITA'
        when 'japan' then 'JPN'
        when 'kazakhstan' then 'KAZ'
        when 'korea, republic of' then 'KOR'
        when 'kosovo' then 'KOS'
        when 'latvia' then 'LAT'
        when 'lithuania' then 'LTU'
        when 'luxembourg' then 'LUX'
        when 'macao' then 'MAC'
        when 'macau' then 'MAC'
        when 'malaysia' then 'MAS'
        when 'malta' then 'MLT'
        when 'mexico' then 'MEX'
        when 'moldova' then 'MDA'
        when 'moldova, republic of' then 'MDA'
        when 'monaco' then 'MON'
        when 'montenegro' then 'MNE'
        when 'morocco' then 'MAR'
        when 'netherlands' then 'NED'
        when 'new zealand' then 'NZL'
        when 'nigeria' then 'NGR'
        when 'north macedonia' then 'MKD'
        when 'northern ireland' then 'NIR'
        when 'norway' then 'NOR'
        when 'philippines' then 'PHI'
        when 'poland' then 'POL'
        when 'portugal' then 'POR'
        when 'puerto rico' then 'PUR'
        when 'republic of korea' then 'KOR'
        when 'romania' then 'ROU'
        when 'russia' then 'RUS'
        when 'russian federation' then 'RUS'
        when 'saudi arabia' then 'KSA'
        when 'scotland' then 'SCO'
        when 'serbia' then 'SRB'
        when 'singapore' then 'SGP'
        when 'slovak republic' then 'SVK'
        when 'slovakia' then 'SVK'
        when 'slovenia' then 'SLO'
        when 'south africa' then 'RSA'
        when 'south korea' then 'KOR'
        when 'spain' then 'ESP'
        when 'sweden' then 'SWE'
        when 'switzerland' then 'SUI'
        when 'taiwan' then 'TPE'
        when 'taiwan, province of china' then 'TPE'
        when 'thailand' then 'THA'
        when 'tunisia' then 'TUN'
        when 'turkey' then 'TUR'
        when 'turkiye' then 'TUR'
        when 'türkiye' then 'TUR'
        when 'ukraine' then 'UKR'
        when 'united arab emirates' then 'UAE'
        when 'united kingdom' then 'GBR'
        when 'united states' then 'USA'
        when 'usa' then 'USA'
        when 'uzbekistan' then 'UZB'
        when 'vietnam' then 'VIE'
        when 'wales' then 'WAL'
    end as country_code,
    c.residence,
    c.playing_hand,
    c.us_eligible,
    c.latest_mltt_rating,
    lt.latest_team_id,
    lt.latest_team_name,
    lt.latest_team_region,
    c.first_season_number,
    c.latest_season_number,
    c.latest_match_date,
    coalesce(fc.singles_rubbers_played, 0)::integer as singles_rubbers_played,
    coalesce(fc.doubles_rubbers_played, 0)::integer as doubles_rubbers_played,
    c.has_gender_conflict,
    c.has_spindex_conflict
from compiled as c
left join latest_team_per_player as lt
    on c.player_id = lt.player_id
left join finished_counts as fc
    on c.player_id = fc.player_id
