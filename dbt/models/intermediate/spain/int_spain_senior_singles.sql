{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready Spanish Superdivisión Masculina and Superdivisión
-- Femenina (Liga Iberdrola) senior singles rubbers (1 row per Finished 2-player
-- singles rubber). Resolves Home (p1) and Away (p2) players through
-- int_spain_player_id_map -> int_player_identity, applies
-- staging_corrections.spain_match_score_overrides, and keeps defaults and score
-- anomalies in the table with is_rating_eligible = false.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_spain_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.liga_id,
        r.grupo,
        r.sexo,
        r.gender_category,
        r.collection_mode,
        r.rubber_number,
        r.jornada,
        r.raw_round_token,
        r.round_code,
        r.round_name,
        r.round_stage,
        r.round_order,
        r.match_date_local,
        coalesce(
            r.match_datetime_local,
            r.match_date_local::timestamp + interval '12 hours'
        ) as start_date_local,
        coalesce(
            r.match_start_utc,
            (r.match_date_local::timestamp + interval '12 hours')
            at time zone 'Europe/Madrid'
        ) as start_date_utc,
        r.home_team_id,
        r.home_team_name,
        r.away_team_id,
        r.away_team_name,
        r.is_admin_override,
        r.match_format,
        r.best_of::integer as best_of,
        r.scheduled_games::integer as scheduled_games,
        r.scoring_rule,
        r.max_points_per_game::integer as max_points_per_game,
        r.advantage_per_game::integer as advantage_per_game,
        r.sudden_death_point::integer as sudden_death_point,
        r.decider_game_rule,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_spain_player_id as p1_canonical_spain_player_id,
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
        p2m.canonical_spain_player_id as p2_canonical_spain_player_id,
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
        r.home_games_won,
        r.away_games_won,
        r.has_malformed_game_score,
        nullif(btrim(o.result_code), '') as override_result_code,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count,
        r.upstream_acta_ref,
        r.upstream_partido_id,
        r.venue_raw,
        r.umpire_raw,
        r.notes_raw,
        r.home_table_model,
        r.home_ball_model,
        r.venue_name,
        r.venue_address,
        r.venue_city,
        r.venue_province
    from {{ ref('stg_spain__rubbers') }} as r
    left join {{ ref('spain_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_spain_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'spain'
            and p1m.canonical_spain_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_spain_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'spain'
            and p2m.canonical_spain_player_id = p2i.canonical_source_player_id
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

with_resolved as (
    select
        b.*,
        coalesce(b.override_games_p1, b.home_games_won) as resolved_games_p1,
        coalesce(b.override_games_p2, b.away_games_won) as resolved_games_p2,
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
                    <> (b.best_of + 1) / 2
                    or least(b.resolved_games_p1, b.resolved_games_p2)
                    not between 0 and (b.best_of - 1) / 2
                    or (
                        b.has_malformed_game_score
                        and not b.is_game_scores_omitted
                        and not b.has_override_game_scores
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
            when rt.result_type = 'draw' then true
            else false
        end as has_score_anomaly
    from with_resolved as b
    inner join {{ ref('result_types') }} as rt
        on b.result_code = rt.result_code
)

select
    rubber_id,
    tie_id,
    source_event_id,
    season,
    season_start_year,
    liga_id,
    grupo,
    sexo,
    gender_category,
    collection_mode,
    rubber_number,
    jornada,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    match_date_local,
    start_date_local,
    start_date_utc,
    home_team_id,
    home_team_name,
    away_team_id,
    away_team_name,
    is_admin_override,
    match_format,
    best_of,
    scheduled_games,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    decider_game_rule,
    p1_source_player_id,
    p1_canonical_spain_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_spain_player_id,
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
    upstream_acta_ref,
    upstream_partido_id,
    venue_raw,
    umpire_raw,
    notes_raw,
    home_table_model,
    home_ball_model,
    venue_name,
    venue_address,
    venue_city,
    venue_province
from classified
