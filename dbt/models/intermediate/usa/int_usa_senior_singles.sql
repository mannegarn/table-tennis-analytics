{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready USA National Championships and US Open senior singles
-- matches (1 row per Finished 2-player singles match). Excludes knockout byes,
-- RR skipped matches, and unplayed scheduled slots; keeps defaults/walkovers
-- with is_rating_eligible = false; resolves players via int_usa_player_id_map
-- -> int_player_identity; applies staging_corrections.usa_match_score_overrides.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer
            as invalid_game_count
    from {{ ref('int_usa_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.tournament_id,
        r.source_event_id,
        {{ is_excluded_mart_round_stage('usa', 'r.round_stage') }}
            as is_mart_excluded,
        r.event_family,
        r.event_year,
        r.season,
        r.match_key,
        r.stage_type,
        r.rubber_number,
        false as is_team_rubber,
        r.category,
        r.gender_category,
        r.round_label_raw,
        r.round_code,
        r.round_stage,
        r.round_order,
        r.group_number,
        r.match_number_in_round,
        r.table_number,
        r.match_date_local,
        r.start_date_local,
        r.start_date_utc,
        r.match_format,
        r.best_of::integer as best_of,
        r.scheduled_games::integer as scheduled_games,
        r.scoring_rule,
        r.max_points_per_game::integer as max_points_per_game,
        r.advantage_per_game::integer as advantage_per_game,
        r.sudden_death_point::integer as sudden_death_point,
        r.decider_game_rule,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_usa_player_id as p1_canonical_usa_player_id,
        p1i.source_player_sk as p1_source_player_sk,
        p1i.player_sk as p1_player_sk,
        p1i.ittf_id as p1_ittf_id,
        coalesce(
            p1i.wtt_player_name,
            p1i.anchor_full_name,
            p1i.source_full_name
        ) as p1_player_name,
        coalesce(
            p1i.wtt_organization_code,
            p1i.anchor_country_code_ioc,
            p1i.source_country_code_ioc
        ) as p1_country_code,
        r.away_player_1_id as p2_source_player_id,
        p2m.canonical_usa_player_id as p2_canonical_usa_player_id,
        p2i.source_player_sk as p2_source_player_sk,
        p2i.player_sk as p2_player_sk,
        p2i.ittf_id as p2_ittf_id,
        coalesce(
            p2i.wtt_player_name,
            p2i.anchor_full_name,
            p2i.source_full_name
        ) as p2_player_name,
        coalesce(
            p2i.wtt_organization_code,
            p2i.anchor_country_code_ioc,
            p2i.source_country_code_ioc
        ) as p2_country_code,
        (
            upper(coalesce(nullif(btrim(o.results_game_scores), ''), ''))
            = 'OMIT'
        ) as is_game_scores_omitted,
        (nullif(btrim(o.results_game_scores), '') is not null)
            as has_game_override,
        (nullif(btrim(o.overall_scores), '') is not null)
            as has_overall_override,
        case
            when nullif(btrim(o.overall_scores), '') is null then null::smallint
            when btrim(o.overall_scores) !~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then null::smallint
            else split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when nullif(btrim(o.overall_scores), '') is null then null::smallint
            when btrim(o.overall_scores) !~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then null::smallint
            else split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
        r.overall_score_raw,
        nullif(btrim(o.result_code), '') as override_result_code,
        r.is_walkover,
        r.is_double_walkover,
        r.has_malformed_game_token,
        r.has_ambiguous_zero_score,
        r.home_games_won,
        r.away_games_won,
        r.winner_side as upstream_winner_side,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count
    from {{ ref('stg_usa__rubbers') }} as r
    left join {{ ref('usa_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_usa_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'usa'
            and p1m.canonical_usa_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_usa_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'usa'
            and p2m.canonical_usa_player_id = p2i.canonical_source_player_id
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_bye
        and not r.is_skipped
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

with_resolved as (
    select
        b.*,
        coalesce(b.override_games_p1, b.home_games_won, b.derived_games_p1)
            as resolved_games_p1,
        coalesce(b.override_games_p2, b.away_games_won, b.derived_games_p2)
            as resolved_games_p2,
        upper(
            coalesce(
                b.override_result_code,
                case
                    when b.is_walkover then 'WO'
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
            when rt.result_type = 'played'
                then (
                    b.resolved_games_p1 is null
                    or b.resolved_games_p2 is null
                    or b.best_of is null
                    or b.resolved_games_p1 = b.resolved_games_p2
                    or greatest(b.resolved_games_p1, b.resolved_games_p2)
                    <> (b.best_of + 1) / 2
                    or least(b.resolved_games_p1, b.resolved_games_p2)
                    not between 0 and (b.best_of - 1) / 2
                    or (
                        not b.has_game_override
                        and not b.has_overall_override
                        and (
                            b.has_malformed_game_token
                            or b.has_ambiguous_zero_score
                        )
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
    from with_resolved as b
    inner join {{ ref('result_types') }} as rt
        on b.result_code = rt.result_code
)

select
    rubber_id,
    tie_id,
    tournament_id,
    source_event_id,
    event_family,
    event_year,
    season,
    match_key,
    stage_type,
    rubber_number,
    is_team_rubber,
    category,
    gender_category,
    round_label_raw,
    round_code,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    table_number,
    match_date_local,
    start_date_local,
    start_date_utc,
    match_format,
    best_of,
    scheduled_games,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    decider_game_rule,
    p1_source_player_id,
    p1_canonical_usa_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_usa_player_id,
    p2_source_player_sk,
    p2_player_sk,
    p2_ittf_id,
    p2_player_name,
    p2_country_code,
    result_code,
    result_type,
    is_default_result,
    (is_double_walkover and is_default_result and winner_side is null)
        as is_double_walkover,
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
    is_mart_excluded
from classified
