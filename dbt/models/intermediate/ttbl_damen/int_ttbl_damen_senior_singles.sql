{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Clean, rating-ready TTBL Damen senior singles rubbers (1 row per Finished
-- 2-player singles rubber), mirroring int_ttbl_senior_singles (ADR 0013).
-- Excludes unassigned-player walkovers (person_id IS NULL), resolves Home (p1)
-- and Away (p2) players through int_ttbl_damen_player_id_map ->
-- int_player_identity, and applies verified overrides from
-- staging_corrections.ttbl_damen_match_score_overrides.
with game_totals as (
    select
        rubber_id,
        count(*) filter (where winner_side = 1)::smallint as derived_games_p1,
        count(*) filter (where winner_side = 2)::smallint as derived_games_p2,
        sum(p1_points)::integer as points_won_p1,
        sum(p2_points)::integer as points_won_p2,
        count(*) filter (where not is_valid_game_score)::integer as invalid_game_count
    from {{ ref('int_ttbl_damen_senior_singles_games') }}
    group by rubber_id
),

pokal_ff_team_appearances as (
    select
        season,
        group_id,
        team_id,
        count(*) as tie_appearances
    from (
        select
            season,
            group_id,
            home_team_id as team_id
        from {{ ref('stg_ttbl_damen__ties') }}
        where
            group_type = 'PokalFinalFour'
            and home_team_id is not null
        union all
        select
            season,
            group_id,
            away_team_id as team_id
        from {{ ref('stg_ttbl_damen__ties') }}
        where
            group_type = 'PokalFinalFour'
            and away_team_id is not null
    ) as ff
    group by
        season,
        group_id,
        team_id
),

base as (
    select
        r.rubber_id,
        r.meeting_id,
        r.season,
        r.group_id,
        r.competition_type,
        r.source_event_id,
        r.rubber_index as rubber_number,
        r.match_name,
        true as is_team_rubber,
        'women'::text as gender_category,
        t.group_type,
        t.round_name,
        case
            when t.group_type = 'RegularSeason' then 'LEAG'
            when t.group_type = 'PokalQuali' then 'GRP-'
            when t.group_type = 'PlayOff'
                then coalesce(nullif(btrim(t.round_name), ''), 'POFF')
            when
                t.group_type = 'PokalFinalFour'
                and coalesce(ff_home.tie_appearances, 0) >= 2
                and coalesce(ff_away.tie_appearances, 0) >= 2
                then 'FNL-'
            when t.group_type = 'PokalFinalFour' then 'SFNL'
        end as raw_round_token,
        case
            when t.group_type = 'RegularSeason' then 'LEAGUE'
            when t.group_type = 'PokalQuali' then 'GROUP'
            when t.group_type = 'PlayOff'
                then
                    case
                        when
                            lower(coalesce(t.round_name, '')) like '%viertelfinale%'
                            or lower(coalesce(t.round_name, '')) like '%1. runde%'
                            then 'QF'
                        when lower(coalesce(t.round_name, '')) like '%halbfinale%'
                            then 'SF'
                        when lower(coalesce(t.round_name, '')) like '%finale%'
                            then 'F'
                    end
            when
                t.group_type = 'PokalFinalFour'
                and coalesce(ff_home.tie_appearances, 0) >= 2
                and coalesce(ff_away.tie_appearances, 0) >= 2
                then 'F'
            when t.group_type = 'PokalFinalFour' then 'SF'
        end as round_code,
        case
            when t.group_type = 'RegularSeason' then 'league'
            when t.group_type = 'PokalQuali' then 'group'
            when t.group_type in ('PlayOff', 'PokalFinalFour') then 'knockout'
        end as round_stage,
        case
            when t.group_type = 'RegularSeason' then 20::smallint
            when t.group_type = 'PokalQuali' then 20::smallint
            when t.group_type = 'PlayOff'
                then
                    case
                        when
                            lower(coalesce(t.round_name, '')) like '%viertelfinale%'
                            or lower(coalesce(t.round_name, '')) like '%1. runde%'
                            then 70::smallint
                        when lower(coalesce(t.round_name, '')) like '%halbfinale%'
                            then 80::smallint
                        when lower(coalesce(t.round_name, '')) like '%finale%'
                            then 90::smallint
                    end
            when
                t.group_type = 'PokalFinalFour'
                and coalesce(ff_home.tie_appearances, 0) >= 2
                and coalesce(ff_away.tie_appearances, 0) >= 2
                then 90::smallint
            when t.group_type = 'PokalFinalFour' then 80::smallint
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
        r.home_player_1_id as p1_person_id,
        p1m.canonical_ttbl_damen_player_id as p1_canonical_ttbl_damen_player_id,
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
        r.away_player_1_id as p2_person_id,
        p2m.canonical_ttbl_damen_player_id as p2_canonical_ttbl_damen_player_id,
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
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                case
                    when r.home_wo or r.guest_wo then 'WO'
                    when r.home_penalty or r.guest_penalty then 'DSQ'
                    else 'PLAYED'
                end
            )
        ) as result_code,
        (upper(coalesce(nullif(btrim(o.results_game_scores), ''), '')) = 'OMIT')
            as is_game_scores_omitted,
        coalesce(r.home_sets::text, '0')
        || '-'
        || coalesce(r.away_sets::text, '0') as overall_score_raw,
        case
            when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                then split_part(btrim(o.overall_scores), '-', 1)::smallint
        end as override_games_p1,
        case
            when nullif(btrim(o.overall_scores), '') ~ '^[0-9]+-[0-9]+$'
                then split_part(btrim(o.overall_scores), '-', 2)::smallint
        end as override_games_p2,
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
        r.winner_side as winner_side_raw,
        gt.derived_games_p1,
        gt.derived_games_p2,
        gt.points_won_p1,
        gt.points_won_p2,
        coalesce(gt.invalid_game_count, 0) as invalid_game_count
    from {{ ref('stg_ttbl_damen__rubbers') }} as r
    inner join {{ ref('stg_ttbl_damen__ties') }} as t
        on
            r.meeting_id = t.meeting_id
            and r.source_event_id = t.source_event_id
    left join pokal_ff_team_appearances as ff_home
        on
            t.season = ff_home.season
            and t.group_id = ff_home.group_id
            and t.home_team_id = ff_home.team_id
    left join pokal_ff_team_appearances as ff_away
        on
            t.season = ff_away.season
            and t.group_id = ff_away.group_id
            and t.away_team_id = ff_away.team_id
    inner join {{ ref('int_ttbl_damen_player_id_map') }} as p1m
        on r.home_player_1_id = p1m.person_id
    inner join {{ ref('int_player_identity') }} as p1i
        on
            p1i.source_system = 'ttbl_damen'
            and p1m.canonical_ttbl_damen_player_id = p1i.canonical_source_player_id
    inner join {{ ref('int_ttbl_damen_player_id_map') }} as p2m
        on r.away_player_1_id = p2m.person_id
    inner join {{ ref('int_player_identity') }} as p2i
        on
            p2i.source_system = 'ttbl_damen'
            and p2m.canonical_ttbl_damen_player_id = p2i.canonical_source_player_id
    left join {{ ref('ttbl_damen_match_score_overrides') }} as o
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
            when b.override_games_p1 > b.override_games_p2 then 1::smallint
            when b.override_games_p2 > b.override_games_p1 then 2::smallint
            when rt.is_default_result and b.winner_side_raw = 'Home' then 1::smallint
            when rt.is_default_result and b.winner_side_raw = 'Away' then 2::smallint
            when b.resolved_games_p1 > b.resolved_games_p2 then 1::smallint
            when b.resolved_games_p2 > b.resolved_games_p1 then 2::smallint
            when b.winner_side_raw = 'Home' then 1::smallint
            when b.winner_side_raw = 'Away' then 2::smallint
        end as winner_side,
        case
            when not rt.is_default_result then null::smallint
            when b.override_games_p1 > b.override_games_p2 then 2::smallint
            when b.override_games_p2 > b.override_games_p1 then 1::smallint
            when b.winner_side_raw = 'Home' then 2::smallint
            when b.winner_side_raw = 'Away' then 1::smallint
            when b.resolved_games_p1 > b.resolved_games_p2 then 2::smallint
            when b.resolved_games_p2 > b.resolved_games_p1 then 1::smallint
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
    meeting_id,
    season,
    group_id,
    competition_type,
    source_event_id,
    rubber_number,
    match_name,
    is_team_rubber,
    gender_category,
    group_type,
    round_name,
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
    p1_person_id,
    p1_canonical_ttbl_damen_player_id,
    p1_source_player_sk,
    p1_player_sk,
    p1_ittf_id,
    p1_player_name,
    p1_country_code,
    p2_person_id,
    p2_canonical_ttbl_damen_player_id,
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
    derived_games_p2
from classified
