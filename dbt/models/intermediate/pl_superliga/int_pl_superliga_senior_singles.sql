{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready Polish LOTTO Superliga Men and Ekstraklasa Women senior
-- singles rubbers (1 row per Finished 2-player singles rubber), mirroring
-- int_ettu_senior_singles (ADR 0013). Resolves Home (p1) and Away (p2) players
-- through int_pl_superliga_player_id_map -> int_player_identity, applies
-- staging_corrections.pl_superliga_match_score_overrides, maps schedule stages
-- to canonical round codes, preserves rich Polish metadata for
-- marts_pl_superliga.*, and excludes defaults and score anomalies from rating
-- eligibility.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_pl_superliga_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.match_id,
        r.league_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.division,
        r.gender as gender_category,
        r.rubber_number,
        r.section_title,
        r.stage,
        r.tie_number,
        r.round_number,
        r.raw_round_token,
        coalesce(r.round_code, 'LEAGUE') as round_code,
        r.round_stage,
        r.round_order,
        r.match_date_local,
        coalesce(
            r.match_datetime_local,
            r.match_date_local::timestamp
        ) as start_date_local,
        coalesce(
            r.match_start_utc,
            r.match_date_local::timestamp at time zone 'Europe/Warsaw'
        ) as start_date_utc,
        r.home_team_id,
        r.home_team_name,
        r.away_team_id,
        r.away_team_name,
        r.is_verified,
        r.match_format,
        r.best_of::integer as best_of,
        null::integer as scheduled_games,
        'games_won'::text as scoring_rule,
        11::integer as max_points_per_game,
        case
            when r.has_10_10_sudden_death_rule then 1::integer
            else 2::integer
        end as advantage_per_game,
        case
            when r.has_10_10_sudden_death_rule then 11::integer
            else 99::integer
        end as sudden_death_point,
        r.has_6pt_decider_rule,
        r.has_10_10_sudden_death_rule,
        r.decider_game_rule,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_pl_superliga_player_id as p1_canonical_pl_superliga_player_id,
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
        p2m.canonical_pl_superliga_player_id as p2_canonical_pl_superliga_player_id,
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
        case
            when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                then split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                then split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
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
        nullif(btrim(o.result_code), '') as override_result_code,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count,
        r.match_order_number,
        r.table_number,
        r.referees,
        r.cards_raw,
        r.notes,
        r.venue_address,
        r.home_table_model,
        r.home_ball_model,
        r.home_flooring
    from {{ ref('stg_pl_superliga__rubbers') }} as r
    left join {{ ref('pl_superliga_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_pl_superliga_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'pl_superliga'
            and p1m.canonical_pl_superliga_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_pl_superliga_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'pl_superliga'
            and p2m.canonical_pl_superliga_player_id = p2i.canonical_source_player_id
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

with_result_code as (
    select
        b.*,
        upper(coalesce(b.override_result_code, 'PLAYED')) as result_code
    from base as b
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
            when b.override_games_p1 > b.override_games_p2 then 1::smallint
            when b.override_games_p2 > b.override_games_p1 then 2::smallint
            when b.resolved_games_p1 > b.resolved_games_p2 then 1::smallint
            when b.resolved_games_p2 > b.resolved_games_p1 then 2::smallint
        end as winner_side,
        (b.invalid_game_count > 0) as has_invalid_game_score,
        case
            when rt.result_type = 'played'
                then (
                    b.resolved_games_p1 is null
                    or b.resolved_games_p2 is null
                    or b.resolved_games_p1 = b.resolved_games_p2
                    or b.best_of is null
                    or greatest(b.resolved_games_p1, b.resolved_games_p2)
                    <> ceil(b.best_of / 2.0)::integer
                    or least(b.resolved_games_p1, b.resolved_games_p2)
                    not between 0 and (ceil(b.best_of / 2.0)::integer - 1)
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
            when rt.result_type = 'draw' then true
            else false
        end as has_score_anomaly
    from with_result_code as b
    inner join {{ ref('result_types') }} as rt
        on b.result_code = rt.result_code
)

select
    rubber_id,
    tie_id,
    match_id,
    league_id,
    source_event_id,
    season,
    season_start_year,
    division,
    gender_category,
    rubber_number,
    section_title,
    stage,
    tie_number,
    round_number,
    raw_round_token,
    round_code,
    round_stage,
    round_order,
    match_date_local,
    start_date_local,
    start_date_utc,
    home_team_id,
    home_team_name,
    away_team_id,
    away_team_name,
    is_verified,
    match_format,
    best_of,
    scheduled_games,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    has_6pt_decider_rule,
    has_10_10_sudden_death_rule,
    decider_game_rule,
    p1_source_player_id,
    p1_canonical_pl_superliga_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_pl_superliga_player_id,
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
        and not has_score_anomaly
        and not has_invalid_game_score
    ) as is_rating_eligible,
    overall_score_raw,
    case
        when result_type = 'played' then resolved_games_p1
    end as games_won_p1,
    case
        when result_type = 'played' then resolved_games_p2
    end as games_won_p2,
    case
        when result_type = 'played' then points_won_p1
    end as points_won_p1,
    case
        when result_type = 'played' then points_won_p2
    end as points_won_p2,
    derived_games_p1,
    derived_games_p2,
    match_order_number,
    table_number,
    referees,
    cards_raw,
    notes,
    venue_address,
    home_table_model,
    home_ball_model,
    home_flooring
from classified
