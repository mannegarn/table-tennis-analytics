-- Staged UK table tennis players across British Clubs League Premier Division
-- (lowercased TTLeagues userId GUIDs) and English Senior National Championships
-- senior able-bodied singles (namespaced 'tte:<tte_membership_no>').
--
-- Namespaces stay strictly disjoint in staging so raw IDs from both sub-sources
-- remain traceable; guarded exact 1:1 same-gender tte_membership_no linking
-- runs in int_uk_player_id_map.
--
-- British League gender comes from competition participation (any player who
-- appeared in Women's Premier is 'F', plus explicit female-only Senior Premier
-- players such as Eva Toth). Nationals gender comes strictly from senior
-- singles draw category (men -> 'M', women -> 'F'). Nationality is NOT exposed
-- by either upstream API (Nationals competitiorOrg is an English county code),
-- so country_code stays NULL until resolved via int_player_identity.
with card_roster_entries as (
    select
        lower(btrim(p.value ->> 'userId')) as player_id,
        nullif(
            btrim(
                coalesce(
                    nullif(btrim(p.value ->> 'printoutName'), ''),
                    regexp_replace(
                        btrim(coalesce(p.value ->> 'name', '')),
                        '\s*\([^)]*\)\s*$',
                        ''
                    )
                )
            ),
            ''
        ) as player_name,
        {{ jsonb_safe_int('p.value', 'membershipNo') }} as tte_membership_no,
        {{ jsonb_safe_int('p.value', 'teamId') }} as team_id,
        case
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = t.home_entrant_id
                then t.home_team_name
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = t.away_entrant_id
                then t.away_team_name
        end as team_name,
        mr.competition_group,
        mr.season_start_year,
        t.match_date_local,
        mr.match_id
    from {{ source('uk', 'matches_raw') }} as mr
    inner join {{ ref('stg_uk__ties') }} as t
        on mr.match_id = t.upstream_match_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(mr.payload -> 'players') = 'array'
                    then mr.payload -> 'players'
                else '[]'::jsonb
            end
        ) as p (value)
    where
        jsonb_typeof(p.value) = 'object'
        and nullif(btrim(p.value ->> 'userId'), '') is not null
),

rubber_player_entries as (
    select
        lower(btrim(p.value ->> 'userId')) as player_id,
        nullif(
            btrim(
                coalesce(
                    nullif(btrim(p.value ->> 'printoutName'), ''),
                    regexp_replace(
                        btrim(coalesce(p.value ->> 'name', '')),
                        '\s*\([^)]*\)\s*$',
                        ''
                    )
                )
            ),
            ''
        ) as player_name,
        {{ jsonb_safe_int('p.value', 'membershipNo') }} as tte_membership_no,
        case
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = t.home_entrant_id
                then t.home_team_id
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = t.away_entrant_id
                then t.away_team_id
        end as team_id,
        case
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = t.home_entrant_id
                then t.home_team_name
            when {{ jsonb_safe_int('p.value', 'entrantId') }} = t.away_entrant_id
                then t.away_team_name
        end as team_name,
        mr.competition_group,
        mr.season_start_year,
        t.match_date_local,
        mr.match_id
    from {{ source('uk', 'matches_raw') }} as mr
    inner join {{ ref('stg_uk__ties') }} as t
        on mr.match_id = t.upstream_match_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(mr.payload -> 'sets') = 'array'
                    then mr.payload -> 'sets'
                else '[]'::jsonb
            end
        ) as s (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(s.value) = 'object'
                    and jsonb_typeof(s.value -> 'players') = 'array'
                    then s.value -> 'players'
                else '[]'::jsonb
            end
        ) as p (value)
    where
        jsonb_typeof(p.value) = 'object'
        and nullif(btrim(p.value ->> 'userId'), '') is not null
),

bl_entries as (
    select * from card_roster_entries
    union all
    select * from rubber_player_entries
),

bl_latest_team as (
    select distinct on (player_id)
        player_id,
        team_id as latest_team_id,
        team_name as latest_team_name
    from bl_entries
    where team_name is not null
    order by
        player_id asc,
        season_start_year desc,
        match_date_local desc nulls last,
        match_id desc,
        team_name asc
),

bl_players as (
    select
        e.player_id,
        'british_league'::text as player_source,
        (
            array_agg(
                e.player_name
                order by
                    e.season_start_year desc,
                    e.match_date_local desc nulls last,
                    e.match_id desc,
                    e.player_name asc
            ) filter (where e.player_name is not null)
        )[1] as player_name,
        case
            when
                bool_or(e.competition_group = 'women_premier')
                or e.player_id = '48ce8408-dc70-4f89-af52-4041c6717499'
                then 'F'::text
            else 'M'::text
        end as gender,
        (
            array_agg(
                e.tte_membership_no
                order by
                    e.season_start_year desc,
                    e.match_date_local desc nulls last,
                    e.match_id desc,
                    e.tte_membership_no asc
            ) filter (where e.tte_membership_no is not null)
        )[1] as tte_membership_no,
        null::text as latest_county_code,
        lt.latest_team_id,
        lt.latest_team_name,
        bool_or(e.competition_group = 'senior_premier') as appeared_in_senior_premier,
        bool_or(e.competition_group = 'women_premier') as appeared_in_women_premier,
        false as appeared_in_nationals,
        min(e.season_start_year)::integer as first_season_start_year,
        max(e.season_start_year)::integer as latest_season_start_year,
        max(e.match_date_local) as latest_match_date
    from bl_entries as e
    left join bl_latest_team as lt
        on e.player_id = lt.player_id
    group by
        e.player_id,
        lt.latest_team_id,
        lt.latest_team_name
),

nationals_entries as (
    select
        comp_1_player_id as player_id,
        comp_1_name as player_name,
        case gender_category
            when 'men' then 'M'::text
            when 'women' then 'F'::text
        end as gender,
        comp_1_tte_membership_no as tte_membership_no,
        comp_1_county_code as county_code,
        event_year,
        match_date_local,
        document_code
    from {{ ref('stg_uk__nationals_cards') }}
    where
        is_senior_singles
        and result_status = 'OFFICIAL'
        and comp_1_player_id is not null

    union all

    select
        comp_2_player_id as player_id,
        comp_2_name as player_name,
        case gender_category
            when 'men' then 'M'::text
            when 'women' then 'F'::text
        end as gender,
        comp_2_tte_membership_no as tte_membership_no,
        comp_2_county_code as county_code,
        event_year,
        match_date_local,
        document_code
    from {{ ref('stg_uk__nationals_cards') }}
    where
        is_senior_singles
        and result_status = 'OFFICIAL'
        and comp_2_player_id is not null
),

nationals_players as (
    select
        ne.player_id,
        'nationals'::text as player_source,
        (
            array_agg(
                ne.player_name
                order by
                    ne.event_year desc,
                    ne.match_date_local desc nulls last,
                    ne.document_code desc,
                    ne.player_name asc
            ) filter (where ne.player_name is not null)
        )[1] as player_name,
        case
            when bool_or(ne.gender = 'F') and not bool_or(ne.gender = 'M')
                then 'F'::text
            when bool_or(ne.gender = 'M') and not bool_or(ne.gender = 'F')
                then 'M'::text
        end as gender,
        (
            array_agg(
                ne.tte_membership_no
                order by
                    ne.event_year desc,
                    ne.match_date_local desc nulls last,
                    ne.document_code desc,
                    ne.tte_membership_no asc
            ) filter (where ne.tte_membership_no is not null)
        )[1] as tte_membership_no,
        (
            array_agg(
                ne.county_code
                order by
                    ne.event_year desc,
                    ne.match_date_local desc nulls last,
                    ne.document_code desc,
                    ne.county_code asc
            ) filter (where ne.county_code is not null)
        )[1] as latest_county_code,
        null::integer as latest_team_id,
        null::text as latest_team_name,
        false as appeared_in_senior_premier,
        false as appeared_in_women_premier,
        true as appeared_in_nationals,
        min(ne.event_year)::integer as first_season_start_year,
        max(ne.event_year)::integer as latest_season_start_year,
        max(ne.match_date_local) as latest_match_date
    from nationals_entries as ne
    group by ne.player_id
)

select * from bl_players
union all
select * from nationals_players
