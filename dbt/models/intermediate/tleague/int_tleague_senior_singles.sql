{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready T.League senior singles rubbers (1 row per Finished
-- 2-player singles rubber), mirroring int_ttbl_senior_singles (ADR 0013).
-- Excludes unassigned-player walkovers (dummy slots 99997/99999 nulled in
-- stg_tleague__rubbers), resolves Home (p1) and Away (p2) players through
-- int_tleague_player_id_map -> int_player_identity, applies overrides
-- from staging_corrections.tleague_match_score_overrides, subtracts 6 points per side on
-- 6-6 deciding games for points_won_p1/p2, and sets is_rating_eligible = false
-- for Victory Matches (best_of = 1) and Tie 400 (2021-2022 Semifinal 1-game
-- handicap advantage).
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        case
            when bool_or(home_timeout) then 1::integer
            else 0::integer
        end as p1_timeout,
        case
            when bool_or(away_timeout) then 1::integer
            else 0::integer
        end as p2_timeout,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_tleague_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.gender,
        r.stage,
        t.round_label,
        r.rubber_number,
        true as is_team_rubber,
        case
            when r.gender = 'M' then 'men'::text
            else 'women'::text
        end as gender_category,
        case
            when r.stage = 'PlayOff' and t.round_label = 'SF' then 'SFNL'
            when r.stage = 'PlayOff' and t.round_label = 'F' then 'FNL-'
            else 'LEAG'
        end as raw_round_token,
        case
            when r.stage = 'PlayOff' and t.round_label = 'SF' then 'SF'
            when r.stage = 'PlayOff' and t.round_label = 'F' then 'F'
            else 'LEAGUE'
        end as round_code,
        case
            when r.stage = 'PlayOff' then 'knockout'
            else 'league'
        end as round_stage,
        case
            when r.stage = 'PlayOff' and t.round_label = 'SF' then 80::smallint
            when r.stage = 'PlayOff' and t.round_label = 'F' then 90::smallint
            else 20::smallint
        end as round_order,
        case
            when
                t.match_date_local is not null
                and t.start_time_local ~ '^[0-9]{2}:[0-9]{2}$'
                then (t.match_date_local::text || ' ' || t.start_time_local)::timestamp
            when t.match_date_local is not null
                then t.match_date_local::timestamp
        end as start_date_local,
        case
            when
                t.match_date_local is not null
                and t.start_time_local ~ '^[0-9]{2}:[0-9]{2}$'
                then (
                    (t.match_date_local::text || ' ' || t.start_time_local)::timestamp
                    at time zone 'Asia/Tokyo'
                )
            when t.match_date_local is not null
                then (t.match_date_local::timestamp at time zone 'Asia/Tokyo')
        end as start_date_utc,
        t.home_team_slug,
        t.home_team_name,
        t.away_team_slug,
        t.away_team_name,
        r.is_victory_match,
        (r.tie_id = '400') as has_handicap_advantage,
        r.match_format,
        r.best_of::integer as best_of,
        null::integer as scheduled_games,
        'games_won'::text as scoring_rule,
        11::integer as max_points_per_game,
        case
            when r.stage = 'PlayOff' or r.is_victory_match then 2::integer
            else 1::integer
        end as advantage_per_game,
        case
            when r.stage = 'PlayOff' or r.is_victory_match then 99::integer
            else 11::integer
        end as sudden_death_point,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_tleague_player_id as p1_canonical_tleague_player_id,
        p1i.source_player_sk as p1_source_player_sk,
        p1i.player_sk as p1_player_sk,
        p1i.ittf_id as p1_ittf_id,
        coalesce(p1i.wtt_player_name, p1i.anchor_full_name, p1i.source_full_name)
            as p1_player_name,
        coalesce(
            p1i.wtt_organization_code,
            p1i.anchor_country_code_ioc,
            p1i.source_country_code_ioc
        ) as p1_country_code,
        r.away_player_1_id as p2_source_player_id,
        p2m.canonical_tleague_player_id as p2_canonical_tleague_player_id,
        p2i.source_player_sk as p2_source_player_sk,
        p2i.player_sk as p2_player_sk,
        p2i.ittf_id as p2_ittf_id,
        coalesce(p2i.wtt_player_name, p2i.anchor_full_name, p2i.source_full_name)
            as p2_player_name,
        coalesce(
            p2i.wtt_organization_code,
            p2i.anchor_country_code_ioc,
            p2i.source_country_code_ioc
        ) as p2_country_code,
        upper(coalesce(nullif(btrim(o.result_code), ''), 'PLAYED')) as result_code,
        (upper(coalesce(nullif(btrim(o.results_game_scores), ''), '')) = 'OMIT')
            as is_game_scores_omitted,
        r.home_games_won::text || '-' || r.away_games_won::text as overall_score_raw,
        coalesce(
            case
                when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                    then split_part(btrim(o.overall_scores), '-', 1)::smallint
            end,
            r.home_games_won
        ) as resolved_games_p1,
        coalesce(
            case
                when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                    then split_part(btrim(o.overall_scores), '-', 2)::smallint
            end,
            r.away_games_won
        ) as resolved_games_p2,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        gt.p1_timeout,
        gt.p2_timeout,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count
    from {{ ref('stg_tleague__rubbers') }} as r
    inner join {{ ref('stg_tleague__ties') }} as t
        on r.tie_id = t.tie_id
    inner join {{ ref('int_tleague_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'tleague'
            and p1m.canonical_tleague_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_tleague_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'tleague'
            and p2m.canonical_tleague_player_id = p2i.canonical_source_player_id
    left join {{ ref('tleague_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

classified as (
    select
        b.*,
        rt.result_type,
        rt.is_default_result,
        rt.is_rating_eligible as result_type_rating_eligible,
        (rt.result_type <> 'no_score') as has_result,
        case
            when rt.result_type in ('draw', 'no_score') then null::smallint
            when b.resolved_games_p1 > b.resolved_games_p2 then 1::smallint
            when b.resolved_games_p2 > b.resolved_games_p1 then 2::smallint
        end as winner_side,
        case
            when rt.is_default_result and b.resolved_games_p1 > b.resolved_games_p2
                then 2::smallint
            when rt.is_default_result and b.resolved_games_p2 > b.resolved_games_p1
                then 1::smallint
        end as defaulting_side,
        (b.invalid_game_count > 0) as has_invalid_game_score,
        case
            when rt.result_type = 'played'
                then (
                    b.resolved_games_p1 is null
                    or b.resolved_games_p2 is null
                    or greatest(b.resolved_games_p1, b.resolved_games_p2)
                    <> (case when b.is_victory_match then 1 else 3 end)
                    or least(b.resolved_games_p1, b.resolved_games_p2)
                    not between 0 and (case when b.is_victory_match then 0 else 2 end)
                    or (
                        not b.is_game_scores_omitted
                        and (
                            b.derived_games_p1 is null
                            or b.derived_games_p2 is null
                            or b.derived_games_p1 <> b.resolved_games_p1
                            or b.derived_games_p2 <> b.resolved_games_p2
                        )
                    )
                    or b.invalid_game_count > 0
                )
            else false
        end as has_score_anomaly
    from base as b
    inner join {{ ref('result_types') }} as rt
        on b.result_code = rt.result_code
)

select
    rubber_id,
    tie_id,
    source_event_id,
    season,
    season_start_year,
    gender,
    stage,
    round_label,
    rubber_number,
    is_team_rubber,
    gender_category,
    raw_round_token,
    round_code,
    round_stage,
    round_order,
    start_date_utc,
    start_date_local,
    home_team_slug,
    home_team_name,
    away_team_slug,
    away_team_name,
    is_victory_match,
    has_handicap_advantage,
    match_format,
    best_of,
    scheduled_games,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    p1_source_player_id,
    p1_canonical_tleague_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_tleague_player_id,
    p2_source_player_sk,
    p2_player_sk,
    p2_ittf_id,
    p2_player_name,
    p2_country_code,
    result_code,
    result_type,
    is_default_result,
    has_result,
    winner_side,
    defaulting_side,
    has_score_anomaly,
    has_invalid_game_score,
    (
        result_type_rating_eligible
        and not is_victory_match
        and not has_handicap_advantage
        and not has_score_anomaly
        and not has_invalid_game_score
    ) as is_rating_eligible,
    overall_score_raw,
    case
        when result_type in ('played', 'draw') then resolved_games_p1
    end as games_won_p1,
    case
        when result_type in ('played', 'draw') then resolved_games_p2
    end as games_won_p2,
    case
        when result_type in ('played', 'draw') then points_won_p1
    end as points_won_p1,
    case
        when result_type in ('played', 'draw') then points_won_p2
    end as points_won_p2,
    derived_games_p1,
    derived_games_p2,
    p1_timeout,
    p2_timeout
from classified
