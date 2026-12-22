{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack top-level ETTU fixtures (both team ties and standalone individual/
-- doubles matches) from category_matches_raw.payload. Resolves venue timezones
-- and Golden Match timestamp fallbacks via source_match_id, scored_at, and
-- created_at so every scored fixture has accurate UTC and local timestamps.
-- Team sub_match_count and scored_sub_match_count roll up from stg_ettu__rubbers
-- so tie counts reconcile with deduplicated rubbers.
with raw_fixtures as (
    select
        btrim(m.value ->> 'id') as tie_id,
        (btrim(m.value ->> 'id'))::bigint as tie_id_num,
        c.event_id,
        c.source_event_id,
        c.season,
        c.event_category_id,
        c.competition_family,
        c.is_club_competition,
        c.discipline,
        c.gender_category,
        e.start_date as event_start_date,
        m.value as match_json,
        nullif(btrim(m.value ->> 'status'), '') as status,
        case
            when jsonb_typeof(m.value -> 'is_golden_match') = 'boolean'
                then (m.value ->> 'is_golden_match')::boolean
            else false
        end as raw_is_golden_match,
        case
            when btrim(coalesce(m.value -> 'meta' ->> 'source_match_id', '')) ~ '^[1-9][0-9]*$'
                then btrim(m.value -> 'meta' ->> 'source_match_id')
        end as source_match_id,
        case
            when btrim(coalesce(m.value ->> 'group_id', '')) ~ '^[1-9][0-9]*$'
                then (btrim(m.value ->> 'group_id'))::bigint
        end as group_id,
        nullif(
            btrim(
                coalesce(
                    m.value -> 'group' ->> 'name',
                    m.value ->> 'group_name'
                )
            ),
            ''
        ) as group_name,
        case
            when btrim(coalesce(m.value ->> 'round_id', '')) ~ '^[1-9][0-9]*$'
                then (btrim(m.value ->> 'round_id'))::bigint
        end as round_id,
        nullif(btrim(m.value -> 'round' ->> 'name'), '') as round_name,
        nullif(btrim(m.value -> 'round' -> 'meta' ->> 'round_notation'), '')
            as round_notation,
        case
            when btrim(coalesce(m.value ->> 'leg', '')) ~ '^[0-9]+$'
                then (btrim(m.value ->> 'leg'))::smallint
        end as leg,
        case
            when btrim(coalesce(m.value ->> 'order', '')) ~ '^[0-9]+$'
                then (btrim(m.value ->> 'order'))::smallint
        end as tie_order,
        nullif(btrim(m.value -> 'venue' ->> 'name'), '') as venue_name,
        nullif(btrim(m.value -> 'venue' ->> 'timezone'), '') as venue_timezone,
        case
            when
                btrim(coalesce(m.value ->> 'start_time', ''))
                ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$'
                then (btrim(m.value ->> 'start_time'))::timestamp
        end as raw_start_time_local,
        case
            when
                btrim(coalesce(m.value ->> 'created_at', ''))
                ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})$'
                then (btrim(m.value ->> 'created_at'))::timestamptz
            when
                btrim(coalesce(m.value ->> 'created_at', ''))
                ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$'
                then ((btrim(m.value ->> 'created_at'))::timestamp at time zone 'UTC')
        end as created_at_utc,
        case
            when
                jsonb_typeof(m.value -> 'meta' -> 'live_score_officials') = 'array'
                and btrim(
                    coalesce(
                        m.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at',
                        ''
                    )
                ) ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})$'
                then (
                    btrim(
                        m.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at'
                    )
                )::timestamptz
            when
                jsonb_typeof(m.value -> 'meta' -> 'live_score_officials') = 'array'
                and btrim(
                    coalesce(
                        m.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at',
                        ''
                    )
                ) ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$'
                then (
                    (
                        btrim(
                            m.value -> 'meta' -> 'live_score_officials' -> 0 ->> 'scored_at'
                        )
                    )::timestamp at time zone 'UTC'
                )
        end as scored_at_utc,
        case
            when btrim(coalesce(m.value ->> 'winner', '')) ~ '^[1-9][0-9]*$'
                then (btrim(m.value ->> 'winner'))::bigint
        end as winner_participant_id,
        r.fetched_at
    from {{ source('ettu', 'category_matches_raw') }} as r
    inner join {{ ref('stg_ettu__categories') }} as c
        on r.event_category_id = c.event_category_id
    inner join {{ ref('stg_ettu__events') }} as e
        on c.event_id = e.event_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(r.payload) = 'array' then r.payload
                else '[]'::jsonb
            end
        ) as m (value)
    where
        jsonb_typeof(m.value) = 'object'
        and btrim(coalesce(m.value ->> 'id', '')) ~ '^[1-9][0-9]*$'
        and (
            m.value -> 'is_deleted' is null
            or jsonb_typeof(m.value -> 'is_deleted') = 'null'
            or (
                jsonb_typeof(m.value -> 'is_deleted') = 'boolean'
                and not (m.value ->> 'is_deleted')::boolean
            )
        )
),

ordered_sides as (
    select
        rf.tie_id,
        row_number() over (
            partition by rf.tie_id
            order by
                case
                    when btrim(coalesce(p.value ->> 'display_order', '')) ~ '^[0-9]+$'
                        then (btrim(p.value ->> 'display_order'))::integer
                end asc nulls last,
                p.ord asc
        ) as side_num,
        case
            when btrim(coalesce(p.value ->> 'participant_id', '')) ~ '^[1-9][0-9]*$'
                then (btrim(p.value ->> 'participant_id'))::bigint
        end as participant_id,
        nullif(
            btrim(regexp_replace(coalesce(p.value ->> 'participant_name', ''), '\s+', ' ', 'g')),
            ''
        ) as participant_name,
        case
            when jsonb_typeof(p.value -> 'walkover') = 'boolean'
                then (p.value ->> 'walkover')::boolean
            else false
        end as is_walkover
    from raw_fixtures as rf
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rf.match_json -> 'participants') = 'array'
                    then rf.match_json -> 'participants'
                else '[]'::jsonb
            end
        ) with ordinality as p (value, ord)
    where jsonb_typeof(p.value) = 'object'
),

side_pair as (
    select
        tie_id,
        max(participant_id) filter (where side_num = 1) as home_participant_id,
        max(participant_name) filter (where side_num = 1) as home_team_name,
        coalesce(bool_or(is_walkover) filter (where side_num = 1), false)
            as home_walkover,
        max(participant_id) filter (where side_num = 2) as away_participant_id,
        max(participant_name) filter (where side_num = 2) as away_team_name,
        coalesce(bool_or(is_walkover) filter (where side_num = 2), false)
            as away_walkover
    from ordered_sides
    group by tie_id
),

sub_match_stats as (
    select
        tie_id,
        count(*)::smallint as sub_match_count,
        count(*) filter (where game_state = 'Finished')::smallint
            as scored_sub_match_count,
        coalesce(bool_or(is_golden_match), false) as has_golden_sub_match
    from {{ ref('stg_ettu__rubbers') }}
    where is_team_rubber
    group by tie_id
),

with_tz as (
    select
        rf.tie_id,
        rf.tie_id_num,
        rf.event_id,
        rf.source_event_id,
        rf.season,
        rf.event_category_id,
        rf.competition_family,
        rf.is_club_competition,
        rf.discipline,
        rf.gender_category,
        (rf.discipline = 'team' or coalesce(sms.sub_match_count, 0) > 0)
            as is_team_tie,
        (rf.raw_is_golden_match or coalesce(sms.has_golden_sub_match, false))
            as is_golden_match_tie,
        rf.source_match_id,
        rf.status,
        rf.group_id,
        rf.group_name,
        rf.round_id,
        rf.round_name,
        rf.round_notation,
        rf.leg,
        rf.tie_order,
        rf.venue_name,
        rf.venue_timezone,
        case
            when rf.group_name ilike 'Group %' then 'GROUP'
            when
                lower(coalesce(rf.round_name, '')) ilike '%bronze%'
                or lower(coalesce(rf.round_name, '')) ilike '%3rd place%'
                then 'BRONZE'
            when lower(coalesce(rf.round_name, '')) in ('final', 'finals') then 'F'
            when
                lower(coalesce(rf.round_name, '')) in (
                    'semi finals',
                    'semi-finals',
                    'semi-final',
                    'semifinal',
                    'semifinals',
                    'final 4'
                )
                then 'SF'
            when
                lower(coalesce(rf.round_name, '')) in (
                    'quarter finals',
                    'quarter-finals',
                    'quarter-final',
                    'quarterfinal',
                    'quarterfinals'
                )
                then 'QF'
            when lower(coalesce(rf.round_name, '')) = 'round of 16' then 'R16'
            when lower(coalesce(rf.round_name, '')) = 'round of 32' then 'R32'
            when lower(coalesce(rf.round_name, '')) = 'round of 64' then 'R64'
            when lower(coalesce(rf.round_name, '')) = 'round of 128' then 'R128'
            when
                lower(coalesce(rf.round_name, '')) ilike 'play off%'
                or lower(coalesce(rf.round_name, '')) ilike 'playoff%'
                or lower(coalesce(rf.round_name, '')) ilike 'position%'
                then 'PLACEMENT'
            when
                rf.competition_family = 'europe_top_16'
                and lower(coalesce(rf.round_name, '')) in ('round 1', 'round 2')
                then 'QUAL'
            when lower(coalesce(rf.round_name, '')) ~ '^round [0-9]+$' then 'LEAGUE'
            when upper(coalesce(rf.round_notation, '')) in ('F', 'R2') then 'F'
            when upper(coalesce(rf.round_notation, '')) in ('SF', 'R4') then 'SF'
            when upper(coalesce(rf.round_notation, '')) in ('QF', 'R8') then 'QF'
            when upper(coalesce(rf.round_notation, '')) = 'R16' then 'R16'
            when upper(coalesce(rf.round_notation, '')) = 'R32' then 'R32'
            when upper(coalesce(rf.round_notation, '')) = 'R64' then 'R64'
            when upper(coalesce(rf.round_notation, '')) = 'R128' then 'R128'
        end as round_code,
        case
            when
                rf.competition_family = 'europe_top_16'
                and lower(coalesce(rf.round_name, '')) = 'round 1'
                then 1::smallint
            when
                rf.competition_family = 'europe_top_16'
                and lower(coalesce(rf.round_name, '')) = 'round 2'
                then 2::smallint
        end as qual_round_num,
        case
            when rf.venue_timezone ~* '(GMT\+0?1([^0-9]|$)|Central European)'
                then 'Europe/Berlin'
            when rf.venue_timezone ~* '(GMT\+0?2([^0-9]|$)|Eastern European)'
                then 'Europe/Bucharest'
            when rf.venue_timezone ~* '(GMT\+0?3([^0-9]|$)|Moscow)'
                then 'Europe/Moscow'
            when
                rf.venue_timezone
                ~* '(GMT\+0?0([^0-9]|$)|\(GMT\)|Greenwich|\yUTC\y|Western European)'
                then 'Europe/London'
        end as mapped_iana_timezone,
        rf.raw_start_time_local,
        rf.created_at_utc,
        rf.scored_at_utc,
        rf.event_start_date,
        sp.home_participant_id,
        sp.home_team_name,
        sp.away_participant_id,
        sp.away_team_name,
        rf.winner_participant_id,
        case
            when
                rf.status = 'SCORED'
                and rf.winner_participant_id is not null
                and rf.winner_participant_id = sp.home_participant_id
                and rf.winner_participant_id is distinct from sp.away_participant_id
                then 1::smallint
            when
                rf.status = 'SCORED'
                and rf.winner_participant_id is not null
                and rf.winner_participant_id = sp.away_participant_id
                and rf.winner_participant_id is distinct from sp.home_participant_id
                then 2::smallint
        end as winner_side,
        coalesce(sp.home_walkover, false) as home_walkover,
        coalesce(sp.away_walkover, false) as away_walkover,
        coalesce(sms.sub_match_count, 0)::smallint as sub_match_count,
        coalesce(sms.scored_sub_match_count, 0)::smallint as scored_sub_match_count,
        rf.fetched_at
    from raw_fixtures as rf
    left join side_pair as sp
        on rf.tie_id = sp.tie_id
    left join sub_match_stats as sms
        on rf.tie_id = sms.tie_id
),

resolved_tz as (
    select
        t.*,
        coalesce(t.venue_name, src.venue_name) as effective_venue_name,
        coalesce(t.venue_timezone, src.venue_timezone) as effective_venue_timezone,
        coalesce(
            t.mapped_iana_timezone,
            src.mapped_iana_timezone,
            'Europe/Berlin'
        ) as effective_iana_timezone,
        (
            coalesce(t.venue_timezone, src.venue_timezone) is null
            or coalesce(t.mapped_iana_timezone, src.mapped_iana_timezone) is not null
        ) as is_recognized_timezone,
        src.raw_start_time_local as src_start_time_local,
        coalesce(src.mapped_iana_timezone, 'Europe/Berlin') as src_iana_timezone
    from with_tz as t
    left join with_tz as src
        on t.source_match_id = src.tie_id
)

select
    r.tie_id,
    r.tie_id_num,
    r.event_id,
    r.source_event_id,
    r.season,
    r.event_category_id,
    r.competition_family,
    r.is_club_competition,
    r.discipline,
    r.gender_category,
    r.is_team_tie,
    r.is_golden_match_tie,
    r.source_match_id,
    r.status,
    r.group_id,
    r.group_name,
    r.round_id,
    r.round_name,
    r.round_notation,
    case
        when r.round_code = 'QUAL' and r.qual_round_num = 1 then 'RND1'
        when r.round_code = 'QUAL' and r.qual_round_num = 2 then 'RND2'
        when r.round_code = 'QUAL' then 'QER-'
        when r.round_code = 'GROUP' then 'GP##'
        when r.round_code = 'LEAGUE' then 'LEAG'
        when r.round_code = 'R128' then 'R128'
        when r.round_code = 'R64' then 'R64-'
        when r.round_code = 'R32' then 'R32-'
        when r.round_code = 'R16' then '8FNL'
        when r.round_code = 'QF' then 'QFNL'
        when r.round_code = 'SF' then 'SFNL'
        when r.round_code = 'BRONZE' then '34--'
        when r.round_code = 'F' then 'FNL-'
        when r.round_code = 'PLACEMENT' then '916-'
    end as raw_round_token,
    r.round_code,
    case r.round_code
        when 'QUAL' then 'qualifying'
        when 'GROUP' then 'group'
        when 'LEAGUE' then 'league'
        when 'PLACEMENT' then 'placement'
        when 'R128' then 'knockout'
        when 'R64' then 'knockout'
        when 'R32' then 'knockout'
        when 'R16' then 'knockout'
        when 'QF' then 'knockout'
        when 'SF' then 'knockout'
        when 'BRONZE' then 'knockout'
        when 'F' then 'knockout'
    end as round_stage,
    case
        when r.round_code = 'QUAL' and r.qual_round_num = 1 then 11::smallint
        when r.round_code = 'QUAL' and r.qual_round_num = 2 then 12::smallint
        when r.round_code = 'QUAL' then 10::smallint
        when r.round_code = 'GROUP' then 20::smallint
        when r.round_code = 'LEAGUE' then 20::smallint
        when r.round_code = 'R128' then 30::smallint
        when r.round_code = 'R64' then 40::smallint
        when r.round_code = 'R32' then 50::smallint
        when r.round_code = 'R16' then 60::smallint
        when r.round_code = 'QF' then 70::smallint
        when r.round_code = 'SF' then 80::smallint
        when r.round_code = 'BRONZE' then 85::smallint
        when r.round_code = 'F' then 90::smallint
        when r.round_code = 'PLACEMENT' then 110::smallint
    end as round_order,
    r.leg,
    r.tie_order,
    r.effective_venue_name as venue_name,
    r.effective_venue_timezone as venue_timezone,
    r.effective_iana_timezone as iana_timezone,
    r.is_recognized_timezone,
    r.raw_start_time_local,
    case
        when r.raw_start_time_local is not null then r.raw_start_time_local
        when r.scored_at_utc is not null
            then (r.scored_at_utc at time zone r.effective_iana_timezone)
        when r.is_golden_match_tie and r.created_at_utc is not null
            then (r.created_at_utc at time zone r.effective_iana_timezone)
        when r.src_start_time_local is not null then r.src_start_time_local
        else r.event_start_date::timestamp
    end as start_date_local,
    case
        when r.raw_start_time_local is not null
            then (r.raw_start_time_local at time zone r.effective_iana_timezone)
        when r.scored_at_utc is not null then r.scored_at_utc
        when r.is_golden_match_tie and r.created_at_utc is not null
            then r.created_at_utc
        when r.src_start_time_local is not null
            then (r.src_start_time_local at time zone r.src_iana_timezone)
        else (r.event_start_date::timestamp at time zone r.effective_iana_timezone)
    end as start_date_utc,
    r.home_participant_id,
    r.home_team_name,
    r.away_participant_id,
    r.away_team_name,
    r.winner_participant_id,
    r.winner_side,
    r.home_walkover,
    r.away_walkover,
    r.sub_match_count,
    r.scored_sub_match_count,
    r.fetched_at
from resolved_tz as r
