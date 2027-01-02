{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Chinese domestic matches and team rubbers (1 row per source_match_id).
-- Named stg_china__rubbers so shared match_score_overrides_valid and Review UI
-- score discovery work uniformly across all non-WTT sources.
with source_payloads as (
    select
        r.event_key,
        r.upstream_source,
        r.fetched_at,
        e.competition_type,
        e.season,
        e.start_date as event_start_date,
        e.stage_dates,
        case
            when jsonb_typeof(r.payload -> 'matches') = 'array'
                then r.payload -> 'matches'
            else '[]'::jsonb
        end as matches_json
    from {{ source('china', 'events_raw') }} as r
    inner join {{ ref('stg_china__events') }} as e
        on r.event_key = e.event_key
),

unpacked as materialized (
    select
        sp.event_key,
        sp.upstream_source,
        sp.competition_type,
        sp.season,
        sp.event_start_date,
        sp.stage_dates,
        sp.fetched_at,
        {{ jsonb_text('m.value', 'source_match_id') }} as rubber_id,
        {{ jsonb_text('m.value', 'tie_key') }} as parent_tie_id,
        {{ jsonb_safe_bool('m.value', 'is_team_rubber') }} as is_team_rubber,
        {{ jsonb_safe_int('m.value', 'rubber_number', sql_type='smallint', positive_only=true) }}
            as raw_rubber_number,
        {{ jsonb_text('m.value', 'discipline') }} as discipline,
        {{ jsonb_text('m.value', 'gender_category') }} as gender,
        {{ jsonb_text('m.value', 'round_code') }} as round_code,
        {{ jsonb_text('m.value', 'round_label') }} as round_label,
        {{ jsonb_safe_int('m.value', 'round_number', sql_type='smallint', positive_only=true) }}
            as round_number,
        {{ jsonb_safe_iso_date('m.value', 'match_date') }} as explicit_match_date,
        {{ jsonb_text('m.value', 'match_format') }} as match_format,
        {{ jsonb_safe_int('m.value', 'best_of', sql_type='smallint', positive_only=true) }}
            as best_of,
        {{ jsonb_safe_int('m.value', 'scheduled_games', sql_type='smallint', positive_only=true) }}
            as scheduled_games,
        {{ jsonb_text('m.value', 'p1_source_player_id') }} as home_player_1_id,
        {{ jsonb_text('m.value', 'p1_player_name') }} as home_player_1_name,
        {{ jsonb_text('m.value', 'p1_player_slug') }} as home_player_1_slug,
        {{ jsonb_text('m.value', 'p1_country_code') }} as home_player_1_country_code,
        {{ jsonb_text('m.value', 'p1_team_name') }} as home_player_1_team_name,
        {{ jsonb_text('m.value', 'p2_source_player_id') }} as away_player_1_id,
        {{ jsonb_text('m.value', 'p2_player_name') }} as away_player_1_name,
        {{ jsonb_text('m.value', 'p2_player_slug') }} as away_player_1_slug,
        {{ jsonb_text('m.value', 'p2_country_code') }} as away_player_1_country_code,
        {{ jsonb_text('m.value', 'p2_team_name') }} as away_player_1_team_name,
        {{ jsonb_text('m.value', 'p1_partner_name') }} as home_partner_name,
        {{ jsonb_text('m.value', 'p2_partner_name') }} as away_partner_name,
        {{ jsonb_safe_int('m.value', 'games_won_p1', sql_type='smallint') }}
            as home_games_won,
        {{ jsonb_safe_int('m.value', 'games_won_p2', sql_type='smallint') }}
            as away_games_won,
        {{ jsonb_text('m.value', 'overall_score_raw') }} as overall_score_raw,
        upper({{ jsonb_text('m.value', 'result_suffix') }}) as result_suffix,
        case
            when jsonb_typeof(m.value -> 'games') = 'array'
                then m.value -> 'games'
            else '[]'::jsonb
        end as games_json
    from source_payloads as sp
    cross join
        lateral jsonb_array_elements(sp.matches_json) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

game_stats as (
    select
        u.rubber_id,
        count(*)::smallint as games_count,
        count(*) filter (
            where
            {{ jsonb_safe_int('g.value', 'p1_points', sql_type='smallint') }}
            > {{ jsonb_safe_int('g.value', 'p2_points', sql_type='smallint') }}
        )::smallint as derived_home_games_won,
        count(*) filter (
            where
            {{ jsonb_safe_int('g.value', 'p2_points', sql_type='smallint') }}
            > {{ jsonb_safe_int('g.value', 'p1_points', sql_type='smallint') }}
        )::smallint as derived_away_games_won,
        string_agg(
            (g.value ->> 'p1_points') || '-' || (g.value ->> 'p2_points'),
            ','
            order by g.ord asc
        ) as results_game_scores_raw
    from unpacked as u
    cross join
        lateral jsonb_array_elements(u.games_json)
        with ordinality as g (value, ord)
    where
        u.rubber_id is not null
        and not coalesce(
            u.result_suffix in ('WO', 'INJ', 'RET', 'DSQ', 'DNS'),
            false
        )
        and jsonb_typeof(g.value) = 'object'
        and {{ jsonb_safe_int('g.value', 'p1_points', sql_type='smallint') }} is not null
        and {{ jsonb_safe_int('g.value', 'p2_points', sql_type='smallint') }} is not null
    group by u.rubber_id
),

stage_dates_valid as (
    select
        e.event_key,
        kv.key as stage_key,
        case
            when
                kv.value
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
                then null::date
            when
                substring(kv.value from 6 for 2) in ('04', '06', '09', '11')
                and substring(kv.value from 9 for 2)::integer > 30
                then null::date
            when
                substring(kv.value from 6 for 2) = '02'
                and substring(kv.value from 9 for 2)::integer > 29
                then null::date
            when
                substring(kv.value from 6 for 2) = '02'
                and substring(kv.value from 9 for 2) = '29'
                and not (
                    (
                        substring(kv.value from 1 for 4)::integer % 4 = 0
                        and substring(kv.value from 1 for 4)::integer % 100 <> 0
                    )
                    or substring(kv.value from 1 for 4)::integer % 400 = 0
                )
                then null::date
            else kv.value::date
        end as stage_date
    from {{ ref('stg_china__events') }} as e
    cross join
        lateral jsonb_each_text(
            case
                when jsonb_typeof(e.stage_dates) = 'object'
                    then e.stage_dates
                else '{}'::jsonb
            end
        ) as kv (key, value)
),

enriched as (
    select
        u.rubber_id,
        coalesce(u.parent_tie_id, u.rubber_id) as tie_id,
        u.parent_tie_id,
        coalesce(u.raw_rubber_number, 1::smallint) as rubber_number,
        u.is_team_rubber,
        u.event_key,
        u.event_key as source_event_id,
        u.upstream_source,
        u.competition_type,
        u.season,
        u.discipline,
        u.gender,
        case u.gender
            when 'M' then 'men'
            when 'F' then 'women'
        end as gender_category,
        'Finished'::text as game_state,
        case
            when u.round_code = 'RR' then 'LEAGUE'
            else coalesce(u.round_code, 'LEAGUE')
        end as round_code,
        u.round_label,
        u.round_number,
        case u.round_code
            when 'RR' then 'league'
            when 'GROUP' then 'group'
            when 'R128' then 'knockout'
            when 'R64' then 'knockout'
            when 'R32' then 'knockout'
            when 'R16' then 'knockout'
            when 'QF' then 'knockout'
            when 'SF' then 'knockout'
            when 'BRONZE' then 'knockout'
            when 'F' then 'knockout'
            else 'league'
        end as round_stage,
        case u.round_code
            when 'RR' then least(10 + coalesce(u.round_number, 0), 39)::smallint
            when 'GROUP' then least(10 + coalesce(u.round_number, 0), 29)::smallint
            when 'R128' then 30::smallint
            when 'R64' then 40::smallint
            when 'R32' then 50::smallint
            when 'R16' then 60::smallint
            when 'QF' then 70::smallint
            when 'SF' then 80::smallint
            when 'BRONZE' then 85::smallint
            when 'F' then 90::smallint
            else 20::smallint
        end as round_order,
        u.match_format,
        u.best_of,
        u.scheduled_games,
        'games_won'::text as scoring_rule,
        11::smallint as max_points_per_game,
        2::smallint as advantage_per_game,
        null::smallint as sudden_death_point,
        'standard'::text as decider_game_rule,
        u.home_player_1_id,
        u.home_player_1_name,
        u.home_player_1_slug,
        u.home_player_1_country_code,
        u.home_player_1_team_name,
        u.away_player_1_id,
        u.away_player_1_name,
        u.away_player_1_slug,
        u.away_player_1_country_code,
        u.away_player_1_team_name,
        u.home_partner_name,
        u.away_partner_name,
        u.overall_score_raw,
        u.result_suffix,
        coalesce(
            u.result_suffix in ('WO', 'INJ', 'RET', 'DSQ', 'DNS'),
            false
        ) as is_default_upstream,
        u.home_games_won,
        u.away_games_won,
        coalesce(gs.games_count, 0::smallint) as games_count,
        gs.derived_home_games_won,
        gs.derived_away_games_won,
        gs.results_game_scores_raw,
        coalesce(
            u.explicit_match_date,
            sd_rr.stage_date,
            sd_round.stage_date,
            u.event_start_date
        ) as match_date_local,
        u.fetched_at
    from unpacked as u
    left join game_stats as gs
        on u.rubber_id = gs.rubber_id
    left join stage_dates_valid as sd_rr
        on
            u.event_key = sd_rr.event_key
            and u.round_code = 'RR'
            and u.round_number is not null
            and sd_rr.stage_key = ('RR-R' || lpad(u.round_number::text, 2, '0'))
    left join stage_dates_valid as sd_round
        on
            u.event_key = sd_round.event_key
            and u.round_code = sd_round.stage_key
    where u.rubber_id is not null
)

select
    e.*,
    -- Anchor date-only Chinese domestic matches at 12:00 Asia/Shanghai
    -- (04:00 UTC same calendar day) so UTC date derivation in Glicko-2 and
    -- exports matches match_date_local rather than shifting back one UTC day.
    (e.match_date_local::timestamp + interval '12 hours') as start_date_local,
    (
        (e.match_date_local::timestamp + interval '12 hours')
        at time zone 'Asia/Shanghai'
    ) as start_date_utc,
    case
        when e.home_games_won is null or e.away_games_won is null
            then null::smallint
        when e.home_games_won > e.away_games_won then 1::smallint
        when e.away_games_won > e.home_games_won then 2::smallint
    end as winner_side,
    coalesce(
        e.match_format = 'fixed_3_games'
        and not e.is_default_upstream
        and e.home_games_won is not null
        and e.away_games_won is not null
        and (e.home_games_won + e.away_games_won) = 1,
        false
    ) as is_truncated_single_game
from enriched as e
