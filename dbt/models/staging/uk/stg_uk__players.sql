-- Staged British Clubs League Premier players (1 row per unique TTLeagues
-- player userId GUID across all landed match cards).
-- Derives gender from competition participation: any player who appeared in
-- Women's Premier Division is 'F', otherwise 'M'. Because Senior Premier is
-- open-gender, verified female players who appeared only in Senior Premier
-- (currently Eva Toth, Urban TTC coach / former Serbian women's national team
-- player, 2 rubbers on 2021-10-02) are tagged 'F' explicitly so their rubbers
-- against male opponents are flagged is_cross_gender and excluded from Men's
-- Glicko-2 ratings. Nationality is NOT exposed by british.ttleagues.com, so
-- country_code stays NULL here until resolved via int_player_identity.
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

all_entries as (
    select * from card_roster_entries
    union all
    select * from rubber_player_entries
),

latest_team as (
    select distinct on (player_id)
        player_id,
        team_id as latest_team_id,
        team_name as latest_team_name
    from all_entries
    where team_name is not null
    order by
        player_id asc,
        season_start_year desc,
        match_date_local desc nulls last,
        match_id desc,
        team_name asc
)

select
    e.player_id,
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
    lt.latest_team_id,
    lt.latest_team_name,
    bool_or(e.competition_group = 'senior_premier') as appeared_in_senior_premier,
    bool_or(e.competition_group = 'women_premier') as appeared_in_women_premier,
    min(e.season_start_year)::integer as first_season_start_year,
    max(e.season_start_year)::integer as latest_season_start_year,
    max(e.match_date_local) as latest_match_date
from all_entries as e
left join latest_team as lt
    on e.player_id = lt.player_id
group by
    e.player_id,
    lt.latest_team_id,
    lt.latest_team_name
