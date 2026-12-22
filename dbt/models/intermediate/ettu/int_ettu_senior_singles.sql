{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready ETTU senior singles matches and team rubbers (1 row per
-- Finished 2-player singles match/rubber), mirroring int_tleague_senior_singles
-- (ADR 0013). Excludes unassigned-player walkovers (Bye slots nulled in
-- stg_ettu__rubbers), resolves side 1 (p1) and side 2 (p2) players through
-- int_ettu_player_id_map -> int_player_identity, applies overrides from
-- staging_corrections.ettu_match_score_overrides, inherits canonical round
-- codes from stg_ettu__ties, and sets is_rating_eligible = false for best-of-1 /
-- Golden Matches, 1-game truncated fixed_3_games rubbers, and default results
-- while keeping best-of-5/7 (including club 6-pt 5th sets) and 2-3 game
-- fixed_3_games rubbers rating-eligible.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points_played)::integer as points_won_p1,
        sum(p2_points_played)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_ettu_senior_singles_games') }}
    group by rubber_id
),

base as (
    select
        r.rubber_id,
        r.tie_id,
        r.event_id,
        r.source_event_id,
        r.season,
        r.competition_family,
        r.rubber_ordinal as rubber_number,
        r.is_team_rubber,
        r.is_golden_match,
        (r.is_golden_match or r.match_format = 'best_of_1') as is_best_of_1_match,
        r.has_6pt_decider_rule,
        r.gender_category,
        t.group_name,
        t.round_name as upstream_round_name,
        t.round_notation,
        t.raw_round_token,
        t.round_code,
        t.round_stage,
        t.round_order,
        case
            when r.is_golden_match and r.sub_scored_at_utc is not null
                then r.sub_scored_at_utc
            else t.start_date_utc
        end as start_date_utc,
        case
            when r.is_golden_match and r.sub_scored_at_utc is not null
                then (r.sub_scored_at_utc at time zone t.iana_timezone)
            else t.start_date_local
        end as start_date_local,
        t.home_team_name,
        t.away_team_name,
        r.match_format,
        r.best_of::integer as best_of,
        r.scheduled_games::integer as scheduled_games,
        'games_won'::text as scoring_rule,
        11::integer as max_points_per_game,
        2::integer as advantage_per_game,
        99::integer as sudden_death_point,
        r.home_player_1_id as p1_source_player_id,
        p1m.canonical_ettu_player_id as p1_canonical_ettu_player_id,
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
        p2m.canonical_ettu_player_id as p2_canonical_ettu_player_id,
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
            when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                then split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                then split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
        case
            when r.is_walkover or r.is_zero_point_scored
                then r.home_games_won::text || '-' || r.away_games_won::text || ' WO'
            else r.home_games_won::text || '-' || r.away_games_won::text
        end as overall_score_raw,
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
        r.is_walkover,
        r.is_zero_point_scored,
        r.home_games_won,
        r.away_games_won,
        r.games_count,
        r.upstream_winner_side,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count,
        r.home_timeout::integer as raw_p1_timeout,
        r.away_timeout::integer as raw_p2_timeout,
        r.home_yellow_cards::integer as raw_p1_card_y,
        r.away_yellow_cards::integer as raw_p2_card_y,
        r.home_red_cards::integer as raw_p1_red_cards,
        r.away_red_cards::integer as raw_p2_red_cards,
        r.last_game_elapsed_seconds as raw_last_game_elapsed_seconds
    from {{ ref('stg_ettu__rubbers') }} as r
    inner join {{ ref('stg_ettu__ties') }} as t
        on r.tie_id = t.tie_id
    left join {{ ref('ettu_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    inner join {{ ref('int_ettu_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.player_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'ettu'
            and p1m.canonical_ettu_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_ettu_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.player_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'ettu'
            and p2m.canonical_ettu_player_id = p2i.canonical_source_player_id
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
        upper(
            coalesce(
                b.override_result_code,
                case
                    when b.is_walkover or b.is_zero_point_scored then 'WO'
                    when
                        b.match_format = 'fixed_3_games'
                        and b.home_games_won = b.away_games_won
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
                    or (
                        b.match_format like 'best_of_%'
                        and (
                            b.best_of is null
                            or rt.result_type = 'draw'
                            or b.resolved_games_p1 = b.resolved_games_p2
                            or greatest(b.resolved_games_p1, b.resolved_games_p2)
                            <> ceil(b.best_of / 2.0)::integer
                            or least(b.resolved_games_p1, b.resolved_games_p2)
                            not between 0 and (ceil(b.best_of / 2.0)::integer - 1)
                        )
                    )
                    or (
                        b.match_format = 'fixed_3_games'
                        and (
                            (b.resolved_games_p1 + b.resolved_games_p2) not between 1 and 3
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
    event_id,
    source_event_id,
    season,
    competition_family,
    rubber_number,
    is_team_rubber,
    is_golden_match,
    is_best_of_1_match,
    is_single_game_fixed_3_match,
    has_6pt_decider_rule,
    gender_category,
    group_name,
    upstream_round_name,
    round_notation,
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
    p1_source_player_id,
    p1_canonical_ettu_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_source_player_id,
    p2_canonical_ettu_player_id,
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
        and not is_best_of_1_match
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
    derived_games_p2,
    case
        when result_type in ('played', 'draw') then raw_p1_timeout
    end as p1_timeout,
    case
        when result_type in ('played', 'draw') then raw_p2_timeout
    end as p2_timeout,
    case
        when result_type in ('played', 'draw') then raw_p1_card_y
    end as p1_card_y,
    case
        when result_type in ('played', 'draw') then raw_p2_card_y
    end as p2_card_y,
    case
        when result_type in ('played', 'draw') then raw_p1_red_cards
    end as p1_red_cards,
    case
        when result_type in ('played', 'draw') then raw_p2_red_cards
    end as p2_red_cards,
    case
        when result_type in ('played', 'draw') then raw_last_game_elapsed_seconds
    end as last_game_elapsed_seconds
from classified
