{{ config(
    materialized='table',
    pre_hook=[
        "set local jit = off",
        "set local enable_memoize = off",
        "set local enable_nestloop = off",
    ],
    post_hook=[
        "create unique index on {{ this }} (rubber_id)",
        "analyze {{ this }}",
    ],
) }}

-- Staged Multi-Sport Games and European majors singles matches and team rubbers
-- (1 row per rubber_id across singles and team doubles). Unpacks
-- ingest_multisport.pages_raw.parsed_payload -> 'matches' across active
-- non-superseded pages and computes per-rubber game statistics via materialized
-- CTEs (with enable_nestloop = off so Postgres hashes instead of O(N^2) loops).
-- Date-only rows anchor at local midday (12:00) before AT TIME ZONE e.timezone
-- so (start_date_utc AT TIME ZONE 'UTC')::date always equals match_date_local.
with active_pages as (
    select
        r.page_key,
        t.event_key,
        r.lang,
        r.parsed_payload,
        r.fetched_at,
        e.event_year,
        e.season,
        e.timezone
    from {{ source('multisport', 'pages_raw') }} as r
    inner join {{ source('multisport', 'event_targets') }} as t
        on r.page_key = t.page_key
    inner join {{ ref('stg_multisport__events') }} as e
        on t.event_key = e.event_key
    where
        t.is_active
        and t.superseded_by is null
),

matches_unpacked as materialized (
    select
        p.page_key,
        p.event_key,
        p.lang,
        p.event_year,
        p.season,
        p.timezone,
        p.fetched_at,
        m.ord as match_ord,
        {{ jsonb_text('m.value', 'rubber_id') }} as rubber_id,
        {{ jsonb_text('m.value', 'tie_id') }} as raw_tie_id,
        coalesce(
            {{ jsonb_safe_int('m.value', 'rubber_number', 'smallint', positive_only=true) }},
            1::smallint
        ) as rubber_number,
        {{ jsonb_safe_bool('m.value', 'is_team_rubber', 'false') }}
            as is_team_rubber,
        lower({{ jsonb_text('m.value', 'discipline') }}) as discipline,
        upper({{ jsonb_text('m.value', 'gender') }}) as gender,
        upper({{ jsonb_text('m.value', 'round_code') }}) as round_code,
        {{ jsonb_text('m.value', 'round_label_raw') }} as round_label_raw,
        {{ jsonb_text('m.value', 'group_label') }} as group_label,
        {{ jsonb_safe_iso_date('m.value', 'match_date_local') }}
            as match_date_local,
        case
            when
                jsonb_typeof(m.value -> 'match_time_local') = 'string'
                and btrim(m.value ->> 'match_time_local')
                ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
                then btrim(m.value ->> 'match_time_local')
        end as match_time_local,
        upper({{ jsonb_text('m.value', 'data_tier') }}) as raw_data_tier,
        {{ jsonb_safe_int('m.value', 'best_of', 'smallint', positive_only=true) }}
            as raw_best_of,
        case upper(btrim(coalesce(m.value ->> 'result_status', 'PLAYED')))
            when 'DQ' then 'DSQ'::text
            when 'PLAYED' then 'PLAYED'::text
            when 'WO' then 'WO'::text
            when 'RET' then 'RET'::text
            when 'DSQ' then 'DSQ'::text
            when 'INJ' then 'INJ'::text
            when 'DNS' then 'DNS'::text
            when 'NO_SCORE' then 'NO_SCORE'::text
            else 'PLAYED'::text
        end as result_status,
        {{ jsonb_safe_int('m.value', 'winner_side', 'smallint', positive_only=true) }}
            as raw_winner_side,
        {{ jsonb_safe_int('m.value', 'games_won_p1', 'smallint') }} as home_sets,
        {{ jsonb_safe_int('m.value', 'games_won_p2', 'smallint') }} as away_sets,
        {{ jsonb_safe_bool('m.value', 'has_score_mismatch', 'false') }}
            as parser_has_score_mismatch,
        {{ jsonb_text('m.value', 'p1_id') }} as home_player_1_id,
        {{ jsonb_text('m.value', 'p1_name') }} as home_player_1_name,
        upper({{ jsonb_text('m.value', 'p1_country_raw') }})
            as home_player_1_country_raw,
        {{ jsonb_text('m.value', 'p1_partner_id') }} as home_player_2_id,
        {{ jsonb_text('m.value', 'p1_partner_name') }} as home_player_2_name,
        {{ jsonb_text('m.value', 'p2_id') }} as away_player_1_id,
        {{ jsonb_text('m.value', 'p2_name') }} as away_player_1_name,
        upper({{ jsonb_text('m.value', 'p2_country_raw') }})
            as away_player_1_country_raw,
        {{ jsonb_text('m.value', 'p2_partner_id') }} as away_player_2_id,
        {{ jsonb_text('m.value', 'p2_partner_name') }} as away_player_2_name,
        case
            when jsonb_typeof(m.value -> 'games') = 'array'
                then m.value -> 'games'
            else '[]'::jsonb
        end as games_json
    from active_pages as p
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.parsed_payload -> 'matches') = 'array'
                    then p.parsed_payload -> 'matches'
                else '[]'::jsonb
            end
        ) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'
),

matches_ranked as (
    select
        u.*,
        row_number() over (
            partition by u.rubber_id
            order by
                (u.raw_data_tier = 'A') desc,
                u.fetched_at desc,
                u.page_key asc,
                u.match_ord asc
        ) as rn
    from matches_unpacked as u
    where u.rubber_id is not null
),

matches_deduped as materialized (
    select
        rubber_id,
        coalesce(raw_tie_id, rubber_id) as tie_id,
        case when is_team_rubber then coalesce(raw_tie_id, rubber_id) end
            as parent_tie_id,
        rubber_number,
        event_key,
        event_year,
        season,
        timezone,
        page_key,
        lang,
        is_team_rubber,
        discipline,
        gender,
        round_code,
        round_label_raw,
        group_label,
        match_date_local,
        match_time_local,
        raw_data_tier,
        case
            when raw_best_of in (5, 7) then raw_best_of
            when is_team_rubber then 5::smallint
            else 7::smallint
        end as best_of,
        result_status,
        raw_winner_side,
        home_sets,
        away_sets,
        parser_has_score_mismatch,
        home_player_1_id,
        home_player_1_name,
        home_player_1_country_raw,
        home_player_2_id,
        home_player_2_name,
        away_player_1_id,
        away_player_1_name,
        away_player_1_country_raw,
        away_player_2_id,
        away_player_2_name,
        games_json,
        fetched_at
    from matches_ranked
    where rn = 1
),

rubber_games_expanded as (
    select
        r.rubber_id,
        g.ord as g_ord,
        case
            when
                jsonb_typeof(g.value) = 'array'
                and jsonb_array_length(g.value) = 2
                and jsonb_typeof(g.value -> 0) in ('number', 'string')
                and btrim(coalesce(g.value ->> 0, '')) ~ '^[0-9]{1,4}$'
                then btrim(g.value ->> 0)::smallint
        end as g_p1,
        case
            when
                jsonb_typeof(g.value) = 'array'
                and jsonb_array_length(g.value) = 2
                and jsonb_typeof(g.value -> 1) in ('number', 'string')
                and btrim(coalesce(g.value ->> 1, '')) ~ '^[0-9]{1,4}$'
                then btrim(g.value ->> 1)::smallint
        end as g_p2
    from matches_deduped as r
    left join
        lateral jsonb_array_elements(r.games_json) with ordinality as g (value, ord)
        on true
),

rubber_game_stats as materialized (
    select
        rubber_id,
        count(*) filter (
            where g_p1 is not null and g_p2 is not null
        )::smallint as games_played_count,
        count(*) filter (
            where g_p1 is not null and g_p2 is not null and g_p1 > g_p2
        )::smallint as derived_home_games_won,
        count(*) filter (
            where g_p1 is not null and g_p2 is not null and g_p2 > g_p1
        )::smallint as derived_away_games_won,
        count(*) filter (
            where g_p1 is not null and g_p2 is not null and g_p1 = g_p2
        )::smallint as tied_games_count,
        max(g_ord)::smallint as max_game_ord,
        coalesce(
            bool_or(
                g_ord is not null
                and (
                    g_p1 is null
                    or g_p2 is null
                    or not (
                        (
                            greatest(g_p1, g_p2) = 11
                            and least(g_p1, g_p2) between 0 and 9
                        )
                        or (
                            greatest(g_p1, g_p2) > 11
                            and least(g_p1, g_p2) >= 10
                            and abs(g_p1 - g_p2) = 2
                        )
                    )
                )
            ),
            false
        ) as has_invalid_game_score,
        string_agg(
            g_p1::text || '-' || g_p2::text,
            ','
            order by g_ord asc
        ) filter (
            where g_p1 is not null and g_p2 is not null
        ) as results_game_scores_raw
    from rubber_games_expanded
    group by rubber_id
),

with_games as (
    select
        r.rubber_id,
        r.tie_id,
        r.parent_tie_id,
        r.rubber_number,
        r.event_key,
        r.event_key as source_event_id,
        r.event_year,
        r.season,
        r.timezone,
        r.page_key,
        r.lang,
        r.is_team_rubber,
        r.discipline,
        r.gender,
        case r.gender
            when 'M' then 'men'::text
            when 'F' then 'women'::text
        end as gender_category,
        r.round_code,
        r.round_label_raw,
        r.group_label,
        case r.round_code
            when 'QUAL' then 'qualifying'::text
            when 'GROUP' then 'group'::text
            when 'R128' then 'knockout'::text
            when 'R64' then 'knockout'::text
            when 'R32' then 'knockout'::text
            when 'R16' then 'knockout'::text
            when 'QF' then 'knockout'::text
            when 'SF' then 'knockout'::text
            when 'BRONZE' then 'knockout'::text
            when 'F' then 'knockout'::text
            else 'knockout'::text
        end as round_stage,
        case r.round_code
            when 'QUAL' then 10::smallint
            when 'GROUP' then 20::smallint
            when 'R128' then 30::smallint
            when 'R64' then 40::smallint
            when 'R32' then 50::smallint
            when 'R16' then 60::smallint
            when 'QF' then 70::smallint
            when 'SF' then 80::smallint
            when 'BRONZE' then 85::smallint
            when 'F' then 90::smallint
            else 50::smallint
        end as round_order,
        'Finished'::text as game_state,
        r.match_date_local,
        r.match_time_local,
        case
            when r.match_date_local is not null and r.match_time_local is not null
                then (
                    r.match_date_local::text || ' ' || r.match_time_local || ':00'
                )::timestamp
            when r.match_date_local is not null
                then r.match_date_local::timestamp + interval '12 hours'
        end as start_date_local,
        case
            when coalesce(gs.games_played_count, 0) > 0 then 'A'::text
            when r.raw_data_tier in ('A', 'B') then r.raw_data_tier
            else 'B'::text
        end as data_tier,
        r.best_of,
        null::smallint as scheduled_games,
        ('best_of_' || r.best_of::text) as match_format,
        'games_won'::text as scoring_rule,
        11::smallint as max_points_per_game,
        2::smallint as advantage_per_game,
        null::smallint as sudden_death_point,
        'standard'::text as decider_game_rule,
        r.result_status,
        case
            when r.raw_winner_side in (1, 2) then r.raw_winner_side
            when
                r.home_sets is not null
                and r.away_sets is not null
                and r.home_sets > r.away_sets
                then 1::smallint
            when
                r.home_sets is not null
                and r.away_sets is not null
                and r.away_sets > r.home_sets
                then 2::smallint
        end as winner_side,
        r.home_sets,
        r.away_sets,
        case
            when
                r.result_status in ('WO', 'RET', 'DSQ', 'INJ', 'DNS', 'NO_SCORE')
                and (
                    r.home_sets is null
                    or r.away_sets is null
                    or (r.home_sets = 0 and r.away_sets = 0)
                )
                then r.result_status
            when r.result_status in ('WO', 'RET', 'DSQ', 'INJ', 'DNS')
                then r.home_sets::text || '-' || r.away_sets::text || ' ' || r.result_status
            when r.home_sets is not null and r.away_sets is not null
                then r.home_sets::text || '-' || r.away_sets::text
            else '0-0'::text
        end as overall_score_raw,
        r.home_player_1_id,
        r.home_player_1_name,
        r.home_player_1_country_raw,
        r.home_player_2_id,
        r.home_player_2_name,
        r.away_player_1_id,
        r.away_player_1_name,
        r.away_player_1_country_raw,
        r.away_player_2_id,
        r.away_player_2_name,
        gs.results_game_scores_raw,
        coalesce(gs.games_played_count, 0::smallint) as games_played_count,
        coalesce(gs.derived_home_games_won, 0::smallint) as derived_home_games_won,
        coalesce(gs.derived_away_games_won, 0::smallint) as derived_away_games_won,
        coalesce(gs.tied_games_count, 0::smallint) as tied_games_count,
        coalesce(
            gs.has_invalid_game_score
            or coalesce(gs.max_game_ord, 0) > r.best_of,
            false
        ) as has_invalid_game_score,
        r.parser_has_score_mismatch,
        r.fetched_at
    from matches_deduped as r
    left join rubber_game_stats as gs
        on r.rubber_id = gs.rubber_id
)

select
    rubber_id,
    tie_id,
    parent_tie_id,
    rubber_number,
    event_key,
    source_event_id,
    event_year,
    season,
    page_key,
    lang,
    is_team_rubber,
    discipline,
    gender,
    gender_category,
    round_code,
    round_label_raw,
    group_label,
    round_stage,
    round_order,
    game_state,
    match_date_local,
    match_time_local,
    start_date_local,
    (start_date_local at time zone timezone) as start_date_utc,
    data_tier,
    best_of,
    scheduled_games,
    match_format,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    decider_game_rule,
    result_status,
    winner_side,
    home_sets,
    away_sets,
    overall_score_raw,
    home_player_1_id,
    home_player_1_name,
    home_player_1_country_raw,
    home_player_2_id,
    home_player_2_name,
    away_player_1_id,
    away_player_1_name,
    away_player_1_country_raw,
    away_player_2_id,
    away_player_2_name,
    results_game_scores_raw,
    games_played_count,
    derived_home_games_won,
    derived_away_games_won,
    tied_games_count,
    has_invalid_game_score,
    coalesce(
        parser_has_score_mismatch
        or (
            result_status = 'PLAYED'
            and (
                home_sets is null
                or away_sets is null
                or greatest(home_sets, away_sets) <> (best_of + 1) / 2
                or least(home_sets, away_sets) not between 0 and (best_of - 1) / 2
                or (
                    games_played_count > 0
                    and (
                        derived_home_games_won <> home_sets
                        or derived_away_games_won <> away_sets
                        or tied_games_count > 0
                        or has_invalid_game_score
                    )
                )
            )
        ),
        false
    ) as has_score_mismatch,
    fetched_at
from with_games
