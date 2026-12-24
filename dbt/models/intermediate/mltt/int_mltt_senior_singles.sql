{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready MLTT senior singles rubbers (1 row per Finished 2-player
-- same-gender MLTT singles rubber). Strictly excludes Season 2 cross-gender
-- M-vs-F singles (which stay in marts_mltt.mltt__dim_matches only), doubles,
-- and Golden Game so Men's and Women's Glicko-2 pools remain single-gender.
-- Resolves side 1 (teamA = p1) and side 2 (teamB = p2) players through
-- int_mltt_player_id_map -> int_player_identity, applies overrides from
-- staging_corrections.mltt_match_score_overrides, and marks 1-game truncated
-- fixed_3_games rubbers and default results ineligible for ratings.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_mltt_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.schedule_id,
        r.season_id,
        r.source_event_id,
        r.season,
        r.season_number,
        r.season_start_year,
        r.season_name,
        r.rubber_number,
        r.slot_name,
        r.is_championship_weekend,
        r.gender_category,
        r.stage,
        r.raw_round_token,
        r.round_code,
        r.round_name,
        r.round_stage,
        r.round_order,
        coalesce(
            r.match_start_utc,
            coalesce(r.match_datetime_local, r.match_date_local::timestamp) at time zone 'UTC'
        ) as start_date_utc,
        coalesce(
            r.match_datetime_local,
            r.match_date_local::timestamp,
            (r.match_start_utc at time zone 'UTC')
        ) as start_date_local,
        r.venue_label as venue_name,
        r.home_team_id,
        r.home_team_name,
        r.away_team_id,
        r.away_team_name,
        r.match_format,
        r.best_of::integer as best_of,
        r.scheduled_games::integer as scheduled_games,
        r.scoring_rule,
        r.max_points_per_game::integer as max_points_per_game,
        r.advantage_per_game::integer as advantage_per_game,
        r.sudden_death_point::integer as sudden_death_point,
        r.decider_game_rule,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_mltt_player_id as p1_canonical_mltt_player_id,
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
        p2m.canonical_mltt_player_id as p2_canonical_mltt_player_id,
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
        (upper(coalesce(nullif(btrim(o.results_game_scores), ''), '')) = 'OMIT')
            as is_game_scores_omitted,
        (nullif(btrim(o.overall_scores), '') is not null) as has_overall_override,
        case
            when
                nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                and char_length(split_part(btrim(o.overall_scores), '-', 1)) <= 5
                and split_part(btrim(o.overall_scores), '-', 1)::integer <= 32767
                then split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when
                nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                and char_length(split_part(btrim(o.overall_scores), '-', 2)) <= 5
                and split_part(btrim(o.overall_scores), '-', 2)::integer <= 32767
                then split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
        coalesce(r.home_games_won::text, '?') || '-' || coalesce(r.away_games_won::text, '?')
            as overall_score_raw,
        coalesce(
            case
                when
                    nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                    and char_length(split_part(btrim(o.overall_scores), '-', 1)) <= 5
                    and split_part(btrim(o.overall_scores), '-', 1)::integer <= 32767
                    then split_part(btrim(o.overall_scores), '-', 1)::smallint
            end,
            r.home_games_won
        ) as resolved_games_p1,
        coalesce(
            case
                when
                    nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                    and char_length(split_part(btrim(o.overall_scores), '-', 2)) <= 5
                    and split_part(btrim(o.overall_scores), '-', 2)::integer <= 32767
                    then split_part(btrim(o.overall_scores), '-', 2)::smallint
            end,
            r.away_games_won
        ) as resolved_games_p2,
        nullif(btrim(o.result_code), '') as override_result_code,
        r.home_games_won,
        r.away_games_won,
        r.games_count,
        case r.winner_side
            when 'Home' then 1::smallint
            when 'Away' then 2::smallint
        end as upstream_winner_side,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count
    from {{ ref('stg_mltt__rubbers') }} as r
    left join {{ ref('mltt_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_mltt_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'mltt'
            and p1m.canonical_mltt_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_mltt_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'mltt'
            and p2m.canonical_mltt_player_id = p2i.canonical_source_player_id
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
        and r.gender_category in ('men', 'women')
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

with_result_code as (
    select
        b.*,
        upper(
            coalesce(
                b.override_result_code,
                case
                    when
                        b.home_games_won = b.away_games_won
                        and b.home_games_won > 0
                        and b.games_count > 0
                        then 'DRAW'
                    else 'PLAYED'
                end
            )
        ) as result_code
    from base as b
),

classified as (
    select
        b.*,
        rt.result_type,
        rt.is_default_result,
        rt.is_rating_eligible as result_type_rating_eligible,
        (
            rt.result_type = 'played'
            and coalesce(b.resolved_games_p1 + b.resolved_games_p2, 0) = 1
        ) as is_single_game_fixed_3_match,
        (rt.result_type <> 'no_score') as has_result,
        case
            when rt.result_type in ('draw', 'no_score') then null::smallint
            when b.override_games_p1 > b.override_games_p2 then 1::smallint
            when b.override_games_p2 > b.override_games_p1 then 2::smallint
            when
                rt.is_default_result
                and not b.has_overall_override
                and b.upstream_winner_side is not null
                then b.upstream_winner_side
            when b.resolved_games_p1 > b.resolved_games_p2 then 1::smallint
            when b.resolved_games_p2 > b.resolved_games_p1 then 2::smallint
            when not b.has_overall_override then b.upstream_winner_side
        end as winner_side,
        (b.invalid_game_count > 0) as has_invalid_game_score,
        case
            when rt.result_type in ('played', 'draw')
                then (
                    b.resolved_games_p1 is null
                    or b.resolved_games_p2 is null
                    or (b.resolved_games_p1 + b.resolved_games_p2) not between 1 and 3
                    or (
                        rt.result_type = 'draw'
                        and b.resolved_games_p1 <> b.resolved_games_p2
                    )
                    or (
                        rt.result_type = 'played'
                        and b.resolved_games_p1 = b.resolved_games_p2
                    )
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
    from with_result_code as b
    inner join {{ ref('result_types') }} as rt
        on b.result_code = rt.result_code
)

select
    rubber_id,
    tie_id,
    schedule_id,
    season_id,
    source_event_id,
    season,
    season_number,
    season_start_year,
    season_name,
    rubber_number,
    slot_name,
    is_championship_weekend,
    is_single_game_fixed_3_match,
    gender_category,
    stage,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    start_date_utc,
    start_date_local,
    venue_name,
    home_team_id,
    home_team_name,
    away_team_id,
    away_team_name,
    match_format,
    best_of,
    scheduled_games,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    decider_game_rule,
    p1_source_player_id,
    p1_canonical_mltt_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_mltt_player_id,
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
    case
        when is_default_result and winner_side = 1 then 2::smallint
        when is_default_result and winner_side = 2 then 1::smallint
    end as defaulting_side,
    has_score_anomaly,
    has_invalid_game_score,
    (
        result_type_rating_eligible
        and not is_single_game_fixed_3_match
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
    derived_games_p2
from classified
