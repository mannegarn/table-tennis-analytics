{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready Ukrainian senior singles matches and team rubbers
-- (1 row per Finished 2-player same-gender singles match/rubber across
-- Super League, National Championships, Ukrainian Cup, Super Cup, and SL
-- Qualifiers). Strictly Tier B (set scores only): points_won_p1/p2 and
-- derived_games_p1/p2 stay NULL so matches feed Match & Sets Glicko-2 while
-- skipping Points Glicko-2. Individual walkovers stay with
-- is_rating_eligible = false; null-player and self-play rows stay quarantined
-- in marts_ukraine.dim_matches.
with base as (
    select
        r.rubber_id,
        r.tie_id,
        r.parent_document_code,
        r.rubber_number,
        r.source_event_id,
        (
            {{ is_excluded_mart_event_family('ukraine', 'e.event_tier_name') }}
            or {{ is_excluded_mart_round_stage('ukraine', 'r.round_stage') }}
        ) as is_mart_excluded,
        r.tournament_slug,
        r.series_slug,
        r.season,
        r.is_team_rubber,
        r.gender_category,
        r.round_code,
        r.round_name,
        r.round_stage,
        r.round_order,
        r.match_date_local,
        r.start_date_local,
        r.start_date_utc,
        r.home_team_name,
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
        p1m.canonical_ukraine_player_id as p1_canonical_ukraine_player_id,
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
        p2m.canonical_ukraine_player_id as p2_canonical_ukraine_player_id,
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
        nullif(btrim(o.result_code), '') as override_result_code,
        r.is_walkover,
        r.overall_score_raw,
        r.home_games_won,
        r.away_games_won,
        r.winner_side as upstream_winner_side
    from {{ ref('stg_ukraine__rubbers') }} as r
    inner join {{ ref('stg_ukraine__events') }} as e
        on r.source_event_id = e.source_event_id
    left join {{ ref('ukraine_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_ukraine_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'ukraine'
            and p1m.canonical_ukraine_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_ukraine_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'ukraine'
            and p2m.canonical_ukraine_player_id = p2i.canonical_source_player_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
        and not r.is_self_match
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

with_resolved as (
    select
        b.*,
        coalesce(b.override_games_p1, b.home_games_won) as resolved_games_p1,
        coalesce(b.override_games_p2, b.away_games_won) as resolved_games_p2,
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
        case
            when rt.result_type in ('played', 'draw')
                then (
                    b.resolved_games_p1 is null
                    or b.resolved_games_p2 is null
                    or rt.result_type = 'draw'
                    or b.best_of is null
                    or b.resolved_games_p1 = b.resolved_games_p2
                    or greatest(b.resolved_games_p1, b.resolved_games_p2)
                    <> (b.best_of + 1) / 2
                    or least(b.resolved_games_p1, b.resolved_games_p2)
                    not between 0 and (b.best_of - 1) / 2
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
    parent_document_code,
    rubber_number,
    source_event_id,
    tournament_slug,
    series_slug,
    season,
    is_team_rubber,
    gender_category,
    round_code,
    round_name,
    round_stage,
    round_order,
    match_date_local,
    start_date_local,
    start_date_utc,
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
    p1_canonical_ukraine_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_ukraine_player_id,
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
    false as has_invalid_game_score,
    (
        result_type_rating_eligible
        and not has_score_anomaly
    ) as is_rating_eligible,
    overall_score_raw,
    case
        when result_type in ('played', 'draw') then resolved_games_p1
    end as games_won_p1,
    case
        when result_type in ('played', 'draw') then resolved_games_p2
    end as games_won_p2,
    null::integer as points_won_p1,
    null::integer as points_won_p2,
    null::smallint as derived_games_p1,
    null::smallint as derived_games_p2,
    is_mart_excluded
from classified
