{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready TTBL senior singles rubbers (1 row per Finished singles
-- rubber), mirroring int_wtt_senior_singles (ADR 0013). Resolves Home (p1) and
-- Away (p2) players through int_ttbl_player_id_map -> int_player_identity
-- and applies verified overrides from staging_corrections.ttbl_match_score_overrides.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points)::integer as points_won_p1,
        sum(p2_points)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_ttbl_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.match_id,
        r.competition,
        r.source_event_id,
        r.season,
        r.gameday_index,
        r.rubber_index as rubber_number,
        true as is_team_rubber,
        'men'::text as gender_category,
        t.gameday_name,
        t.gameday_type,
        case
            when t.competition = 'pokal'
                then
                    case
                        when
                            t.gameday_type = 'RoundOf16'
                            or lower(coalesce(t.gameday_name, '')) like '%achtelfinale%'
                            then '8FNL'
                        when
                            t.gameday_type = 'QuarterFinals'
                            or lower(coalesce(t.gameday_name, '')) like '%viertelfinale%'
                            then 'QFNL'
                        when
                            t.gameday_type = 'SemiFinals'
                            or lower(coalesce(t.gameday_name, '')) like '%halbfinale%'
                            then 'SFNL'
                        when
                            t.gameday_type = 'Finals'
                            or lower(coalesce(t.gameday_name, '')) like '%finale%'
                            then 'FNL-'
                        when r.gameday_index = 1 then '8FNL'
                        when r.gameday_index = 2 then 'QFNL'
                        when r.gameday_index = 3 then 'SFNL'
                        else 'FNL-'
                    end
            when t.gameday_type = 'SemiFinals' then 'SFNL'
            when t.gameday_type = 'Finals' then 'FNL-'
            else 'GD' || lpad(r.gameday_index::text, 2, '0')
        end as raw_round_token,
        case
            when t.competition = 'pokal'
                then
                    case
                        when
                            t.gameday_type = 'RoundOf16'
                            or lower(coalesce(t.gameday_name, '')) like '%achtelfinale%'
                            then 'R16'
                        when
                            t.gameday_type = 'QuarterFinals'
                            or lower(coalesce(t.gameday_name, '')) like '%viertelfinale%'
                            then 'QF'
                        when
                            t.gameday_type = 'SemiFinals'
                            or lower(coalesce(t.gameday_name, '')) like '%halbfinale%'
                            then 'SF'
                        when
                            t.gameday_type = 'Finals'
                            or lower(coalesce(t.gameday_name, '')) like '%finale%'
                            then 'F'
                        when r.gameday_index = 1 then 'R16'
                        when r.gameday_index = 2 then 'QF'
                        when r.gameday_index = 3 then 'SF'
                        else 'F'
                    end
            when t.gameday_type = 'SemiFinals' then 'SF'
            when t.gameday_type = 'Finals' then 'F'
            else 'LEAGUE'
        end as round_code,
        case
            when t.competition = 'pokal' then 'knockout'
            when t.gameday_type in ('SemiFinals', 'Finals') then 'knockout'
            else 'league'
        end as round_stage,
        case
            when t.competition = 'pokal'
                then
                    case
                        when
                            t.gameday_type = 'RoundOf16'
                            or lower(coalesce(t.gameday_name, '')) like '%achtelfinale%'
                            then 60::smallint
                        when
                            t.gameday_type = 'QuarterFinals'
                            or lower(coalesce(t.gameday_name, '')) like '%viertelfinale%'
                            then 70::smallint
                        when
                            t.gameday_type = 'SemiFinals'
                            or lower(coalesce(t.gameday_name, '')) like '%halbfinale%'
                            then 80::smallint
                        when
                            t.gameday_type = 'Finals'
                            or lower(coalesce(t.gameday_name, '')) like '%finale%'
                            then 90::smallint
                        when r.gameday_index = 1 then 60::smallint
                        when r.gameday_index = 2 then 70::smallint
                        when r.gameday_index = 3 then 80::smallint
                        else 90::smallint
                    end
            when t.gameday_type = 'SemiFinals' then 80::smallint
            when t.gameday_type = 'Finals' then 90::smallint
            else 20::smallint
        end as round_order,
        t.start_date_utc,
        t.start_date_local,
        t.home_team_name,
        t.away_team_name,
        'best_of_5'::text as match_format,
        5::integer as best_of,
        null::integer as scheduled_games,
        'games_won'::text as scoring_rule,
        11::integer as max_points_per_game,
        2::integer as advantage_per_game,
        99::integer as sudden_death_point,
        r.home_player_1_id as p1_league_player_id,
        p1m.canonical_ttbl_player_id as p1_canonical_ttbl_player_id,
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
        r.away_player_1_id as p2_league_player_id,
        p2m.canonical_ttbl_player_id as p2_canonical_ttbl_player_id,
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
        r.home_sets::text || '-' || r.away_sets::text as overall_score_raw,
        coalesce(
            case
                when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                    then split_part(btrim(o.overall_scores), '-', 1)::smallint
            end,
            r.home_sets
        ) as resolved_games_p1,
        coalesce(
            case
                when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                    then split_part(btrim(o.overall_scores), '-', 2)::smallint
            end,
            r.away_sets
        ) as resolved_games_p2,
        r.home_timeout_used as p1_timeout,
        r.away_timeout_used as p2_timeout,
        r.home_yellow_cards as p1_card_y,
        r.away_yellow_cards as p2_card_y,
        least(r.home_yellow_red_cards, 1)::integer as p1_card_yr1,
        least(r.away_yellow_red_cards, 1)::integer as p2_card_yr1,
        greatest(r.home_yellow_red_cards - 1, 0)::integer as p1_card_yr2,
        greatest(r.away_yellow_red_cards - 1, 0)::integer as p2_card_yr2,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count
    from {{ ref('stg_ttbl__rubbers') }} as r
    inner join {{ ref('stg_ttbl__ties') }} as t
        on r.match_id = t.match_id
    inner join {{ ref('int_ttbl_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.league_player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'ttbl'
            and p1m.canonical_ttbl_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_ttbl_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.league_player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'ttbl'
            and p2m.canonical_ttbl_player_id = p2i.canonical_source_player_id
    left join {{ ref('ttbl_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    left join game_totals as gt
        on r.rubber_id = gt.rubber_id
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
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
                    or greatest(b.resolved_games_p1, b.resolved_games_p2) <> 3
                    or least(b.resolved_games_p1, b.resolved_games_p2) not between 0 and 2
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
    match_id,
    competition,
    source_event_id,
    season,
    gameday_index,
    rubber_number,
    is_team_rubber,
    gender_category,
    gameday_name,
    gameday_type,
    raw_round_token,
    round_code,
    round_stage,
    round_order,
    start_date_utc,
    start_date_local,
    home_team_name,
    away_team_name,
    match_format,
    best_of,
    scheduled_games,
    scoring_rule,
    max_points_per_game,
    advantage_per_game,
    sudden_death_point,
    p1_league_player_id,
    p1_canonical_ttbl_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_league_player_id,
    p2_canonical_ttbl_player_id,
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
    p2_card_yr2
from classified
