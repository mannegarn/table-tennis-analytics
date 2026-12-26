{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready results.ittf.com senior able-bodied singles matches and
-- team rubbers (1 row per Finished 2-player senior singles match/rubber).
-- Applies staging_corrections.results_ittf_match_score_overrides, reconciles
-- players via intermediate.int_player_identity, and marks defaults
-- (WO/INJ/RET/DSQ/DNS), NO_SCORE rows, and score anomalies as
-- is_rating_eligible = false.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_results_ittf_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.parent_tie_id,
        r.source_event_id,
        r.competition_family,
        r.season,
        r.rubber_number,
        r.is_team_rubber,
        r.gender_category,
        r.raw_round_token,
        r.round_code,
        r.round_name,
        r.round_stage,
        r.round_order,
        r.match_date_local,
        r.start_date_local,
        r.start_date_utc,
        r.home_team_code,
        r.away_team_code,
        r.home_team_name,
        r.away_team_name,
        r.match_format as upstream_match_format,
        r.best_of::integer as upstream_best_of,
        r.scheduled_games::integer as scheduled_games,
        r.scoring_rule,
        r.max_points_per_game::integer as max_points_per_game,
        r.advantage_per_game::integer as advantage_per_game,
        r.sudden_death_point::integer as sudden_death_point,
        r.decider_game_rule,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_results_ittf_player_id as p1_canonical_results_ittf_player_id,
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
        p2m.canonical_results_ittf_player_id as p2_canonical_results_ittf_player_id,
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
        (
            nullif(btrim(o.results_game_scores), '') is not null
            and upper(btrim(o.results_game_scores)) <> 'OMIT'
        ) as has_override_game_scores,
        (nullif(btrim(o.overall_scores), '') is not null) as has_overall_override,
        case
            when nullif(btrim(o.overall_scores), '') is null then null::smallint
            when btrim(o.overall_scores) !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(btrim(o.overall_scores), '-', 1)) > 5
                then null::smallint
            when split_part(btrim(o.overall_scores), '-', 1)::integer > 32767
                then null::smallint
            else split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when nullif(btrim(o.overall_scores), '') is null then null::smallint
            when btrim(o.overall_scores) !~ '^[0-9]+-[0-9]+$' then null::smallint
            when char_length(split_part(btrim(o.overall_scores), '-', 2)) > 5
                then null::smallint
            when split_part(btrim(o.overall_scores), '-', 2)::integer > 32767
                then null::smallint
            else split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
        r.overall_score_raw,
        nullif(btrim(o.result_code), '') as override_result_code,
        r.is_default_upstream,
        r.is_no_score_upstream,
        r.result_code_upstream,
        r.home_games_won,
        r.away_games_won,
        r.games_count,
        r.winner_side as upstream_winner_side,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count
    from {{ ref('stg_results_ittf__rubbers') }} as r
    left join {{ ref('results_ittf_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_results_ittf_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'results_ittf'
            and p1m.canonical_results_ittf_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_results_ittf_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'results_ittf'
            and p2m.canonical_results_ittf_player_id = p2i.canonical_source_player_id
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and not r.is_cross_gender
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

with_resolved as (
    select
        b.*,
        case
            when b.upstream_match_format = 'fixed_3_games' then null::integer
            when
                b.has_overall_override
                and greatest(coalesce(b.override_games_p1, 0), coalesce(b.override_games_p2, 0))
                = 4
                then 7::integer
            when
                b.has_overall_override
                and greatest(coalesce(b.override_games_p1, 0), coalesce(b.override_games_p2, 0))
                = 3
                then 5::integer
            else b.upstream_best_of
        end as best_of,
        coalesce(b.override_games_p1, b.home_games_won, b.derived_games_p1)
            as resolved_games_p1,
        coalesce(b.override_games_p2, b.away_games_won, b.derived_games_p2)
            as resolved_games_p2,
        (
            not b.is_game_scores_omitted
            and (b.games_count > 0 or b.has_override_game_scores)
        ) as has_expected_game_scores
    from base as b
),

with_result_code as (
    select
        b.*,
        case
            when b.upstream_match_format = 'fixed_3_games'
                then 'fixed_3_games'::text
            when b.best_of = 7 then 'best_of_7'::text
            else 'best_of_5'::text
        end as match_format,
        upper(
            coalesce(
                b.override_result_code,
                case
                    when b.is_default_upstream then coalesce(b.result_code_upstream, 'WO')
                    when b.is_no_score_upstream then 'NO_SCORE'
                    when
                        b.upstream_match_format = 'fixed_3_games'
                        and b.resolved_games_p1 is not null
                        and b.resolved_games_p2 is not null
                        and b.resolved_games_p1 = b.resolved_games_p2
                        and b.resolved_games_p1 > 0
                        then 'DRAW'
                    else 'PLAYED'
                end
            )
        ) as result_code
    from with_resolved as b
),

classified as (
    select
        b.*,
        rt.result_type,
        rt.is_default_result,
        rt.is_rating_eligible as result_type_rating_eligible,
        (
            rt.result_type = 'played'
            and b.match_format = 'fixed_3_games'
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
                    or (
                        b.match_format like 'best_of_%'
                        and (
                            b.best_of is null
                            or rt.result_type = 'draw'
                            or b.resolved_games_p1 = b.resolved_games_p2
                            or greatest(b.resolved_games_p1, b.resolved_games_p2)
                            <> (b.best_of + 1) / 2
                            or least(b.resolved_games_p1, b.resolved_games_p2)
                            not between 0 and (b.best_of - 1) / 2
                        )
                    )
                    or (
                        b.match_format = 'fixed_3_games'
                        and (
                            (b.resolved_games_p1 + b.resolved_games_p2)
                            not between 1 and 3
                            or (
                                rt.result_type = 'draw'
                                and b.resolved_games_p1 <> b.resolved_games_p2
                            )
                            or (
                                rt.result_type = 'played'
                                and b.resolved_games_p1 = b.resolved_games_p2
                            )
                        )
                    )
                    or (
                        b.has_expected_game_scores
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
    parent_tie_id,
    source_event_id,
    competition_family,
    season,
    rubber_number,
    is_team_rubber,
    is_single_game_fixed_3_match,
    gender_category,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    match_date_local,
    start_date_local,
    start_date_utc,
    home_team_code,
    away_team_code,
    home_team_name,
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
    p1_canonical_results_ittf_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_results_ittf_player_id,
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
    (derived_games_p1 is not null and derived_games_p2 is not null)
        as has_game_scores,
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
