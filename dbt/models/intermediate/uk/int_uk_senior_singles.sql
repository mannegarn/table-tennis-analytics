{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready UK senior singles matches and team rubbers across
-- British League Premier (Bo5 team rubbers) and English Senior National
-- Championships (Bo5 groups/R32, Bo7 R16-F standalone matches). Excludes
-- cross-gender Senior Premier rubbers, team-forfeit placeholders without real
-- player IDs, and doubles (retained in marts_uk.uk__dim_matches). Maps
-- scratched/forfeit/WO/RET matches to default result codes with
-- is_rating_eligible = false, and flags excluded round stages (e.g. 2026
-- Nationals Friday qualifying groups) with is_mart_excluded = true.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_uk_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.parent_tie_id,
        r.is_team_rubber,
        r.competition_type,
        r.division_id,
        r.competition_id,
        r.competition_group,
        r.season,
        r.season_start_year,
        r.source_event_id,
        r.division_stage,
        r.division_name,
        r.rubber_number,
        r.gender_category,
        r.raw_round_token,
        r.round_code,
        r.round_name,
        r.round_stage,
        r.round_order,
        r.group_number,
        r.match_number_in_round,
        {{ is_excluded_mart_round_stage('uk', 'r.round_stage') }}
            as is_mart_excluded,
        r.match_start_utc as start_date_utc,
        r.match_datetime_local as start_date_local,
        r.venue_name,
        r.table_name,
        r.table_number,
        r.duration,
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
        p1m.canonical_uk_player_id as p1_canonical_uk_player_id,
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
        p2m.canonical_uk_player_id as p2_canonical_uk_player_id,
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
        (nullif(btrim(o.results_game_scores), '') is not null)
            as has_game_scores_override,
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
        r.overall_score_raw,
        r.result_suffix,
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
        r.is_scratch,
        r.home_scratch,
        r.away_scratch,
        r.is_forfeit,
        r.home_forfeit,
        r.away_forfeit,
        r.is_tie_abandoned,
        r.has_partial_played_game,
        r.partial_games_count,
        case r.winner_side
            when 'Home' then 1::smallint
            when 'Away' then 2::smallint
        end as upstream_winner_side,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count,
        r.p1_timeout,
        r.p2_timeout,
        r.p1_card_y,
        r.p2_card_y,
        r.p1_card_yr1,
        r.p2_card_yr1,
        r.p1_card_yr2,
        r.p2_card_yr2
    from {{ ref('stg_uk__rubbers') }} as r
    left join {{ ref('uk_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_uk_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'uk'
            and p1m.canonical_uk_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_uk_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'uk'
            and p2m.canonical_uk_player_id = p2i.canonical_source_player_id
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
                nullif(btrim(b.result_suffix), ''),
                case
                    when b.is_scratch and b.has_partial_played_game then 'RET'
                    when b.is_scratch or b.is_forfeit or b.is_tie_abandoned then 'WO'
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
                and (b.home_scratch or b.home_forfeit)
                and not (b.away_scratch or b.away_forfeit)
                then 2::smallint
            when
                rt.is_default_result
                and not b.has_overall_override
                and (b.away_scratch or b.away_forfeit)
                and not (b.home_scratch or b.home_forfeit)
                then 1::smallint
            when b.resolved_games_p1 > b.resolved_games_p2 then 1::smallint
            when b.resolved_games_p2 > b.resolved_games_p1 then 2::smallint
            when not b.has_overall_override then b.upstream_winner_side
        end as winner_side,
        (
            b.invalid_game_count > 0
            or (
                rt.result_type = 'played'
                and not b.has_game_scores_override
                and b.partial_games_count > 0
            )
        ) as has_invalid_game_score,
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
                        not b.is_game_scores_omitted
                        and (
                            b.derived_games_p1 is null
                            or b.derived_games_p2 is null
                            or b.derived_games_p1 <> b.resolved_games_p1
                            or b.derived_games_p2 <> b.resolved_games_p2
                        )
                    )
                    or b.invalid_game_count > 0
                    or (not b.has_game_scores_override and b.partial_games_count > 0)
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
    is_team_rubber,
    competition_type,
    division_id,
    competition_id,
    competition_group,
    season,
    season_start_year,
    source_event_id,
    division_stage,
    division_name,
    rubber_number,
    gender_category,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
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
    p1_canonical_uk_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_uk_player_id,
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
    p2_timeout,
    p1_card_y,
    p2_card_y,
    p1_card_yr1,
    p2_card_yr1,
    p1_card_yr2,
    p2_card_yr2,
    is_mart_excluded
from classified
