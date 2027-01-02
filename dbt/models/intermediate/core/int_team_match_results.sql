{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Who won each team match (a tie of several singles and doubles), 1 row per
-- team match and source. winner_side is '1', '2' or 'draw', or null when the
-- source gives no result (e.g. a walkover stored as 0-0).
--
-- League sources: side 1 is the home team, and p1 in every singles match is
-- the home player. WTT lists the two teams of a tie and of its matches in
-- different orders (274 of 3,681 singles on 2026-12-23), so there the sides
-- are found by team code (team_1_code, team_2_code), never by position.
with wtt_team_scores as (
    select
        d.event_id::text as source_event_id,
        d.document_code as parent_document_code,
        d.comp_1_org as team_1_code,
        d.comp_2_org as team_2_code,
        -- The Tokyo 2020 scores have more text behind them: "3-0  (3:0,3:0,3:0)".
        (regexp_match(d.overall_scores, '^\s*(\d+)-(\d+)'))[1]::integer as score_1,
        (regexp_match(d.overall_scores, '^\s*(\d+)-(\d+)'))[2]::integer as score_2
    from {{ ref('stg_match_details') }} as d
    where d.document_code ~ '^TTE[MWX]TEAM'
),

-- Mixed Team World Cup: the first team to 8 games in total wins, so a team can
-- win 2-3 in matches. The games decide, not the match score.
wtt_mixed_games as (
    select
        r.event_id::text as source_event_id,
        r.parent_document_code,
        t.team_1_code,
        sum(
            case
                when r.comp_1_org = t.team_1_code then r.overall_games_p1
                else r.overall_games_p2
            end
        ) as games_1,
        sum(
            case
                when r.comp_1_org = t.team_1_code then r.overall_games_p2
                else r.overall_games_p1
            end
        ) as games_2
    from {{ ref('stg_team_match_rubbers') }} as r
    inner join wtt_team_scores as t
        on
            r.event_id::text = t.source_event_id
            and r.parent_document_code = t.parent_document_code
            and t.team_1_code in (r.comp_1_org, r.comp_2_org)
    where r.parent_document_code ~ '^TTEXTEAM'
    group by r.event_id, r.parent_document_code, t.team_1_code
),

wtt as (
    select
        t.source_event_id,
        t.parent_document_code,
        t.team_1_code,
        t.team_2_code,
        case when greatest(g.games_1, g.games_2) = 8 then g.games_1 else t.score_1 end
            as score_1,
        case when greatest(g.games_1, g.games_2) = 8 then g.games_2 else t.score_2 end
            as score_2
    from wtt_team_scores as t
    left join wtt_mixed_games as g
        on
            t.source_event_id = g.source_event_id
            and t.parent_document_code = g.parent_document_code
)

select
    'wtt'::text as source_system,
    source_event_id,
    parent_document_code,
    team_1_code,
    team_2_code,
    case
        when score_1 > score_2 then '1'
        when score_2 > score_1 then '2'
    end as winner_side
from wtt

union all

select
    'ttbl'::text as source_system,
    source_event_id::text as source_event_id,
    match_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side when 'Home' then '1' when 'Away' then '2' end as winner_side
from {{ ref('stg_ttbl__ties') }}

union all

-- The only source where a team match can end level.
select
    'ttbl_damen'::text as source_system,
    source_event_id::text as source_event_id,
    meeting_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_ttbl_damen__ties') }}

union all

select
    'tleague'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case
        when home_score > away_score then '1'
        when away_score > home_score then '2'
    end as winner_side
from {{ ref('stg_tleague__ties') }}

union all

-- The official winner. A few ties are decided on games, not on matches won.
select
    'ettu'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    winner_side::text as winner_side
from {{ ref('stg_ettu__ties') }}
where is_team_tie

union all

-- The official score, also where the league changed it after the match.
select
    'pl_superliga'::text as source_system,
    source_event_id::text as source_event_id,
    match_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case
        when home_score > away_score then '1'
        when away_score > home_score then '2'
    end as winner_side
from {{ ref('stg_pl_superliga__ties') }}

union all

-- Official MLTT team score including the 6-point Golden Game (21 pts total, odd).
select
    'mltt'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
    end as winner_side
from {{ ref('stg_mltt__ties') }}

union all

-- British Clubs League Premier Division (Women's 6-rubber ties can end 3-3 draw).
select
    'uk'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_uk__ties') }}
where tie_state = 'Finished'

union all

-- Official China team tie score (CTTSL best-of-5 rubbers in 2021-2025,
-- CTTSL first to 8 games in 2026, and All-China Team best-of-5 rubbers).
select
    'china'::text as source_system,
    event_key::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    winner_side::text as winner_side
from {{ ref('stg_china__ties') }}

union all

-- Official Pingisligan Herrar & Damer team score (2023-24+ Women's ties can draw 5-5).
select
    'sweden'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_sweden__ties') }}
where tie_state = 'Finished'

union all

-- Official ITTF-hosted tournament team tie results from results.ittf.com.
select
    'results_ittf'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    winner_side::text as winner_side
from {{ ref('stg_results_ittf__ties') }}
where
    is_team_tie
    and tie_state = 'Finished'

union all

-- Official India Ultimate Table Tennis (UTT) team tie results computed in the
-- rubber-side frame (15 total games in League; first to 8 games in Playoffs).
select
    'utt'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
    end as winner_side
from {{ ref('stg_utt__ties') }}
where tie_state = 'Finished'

union all

-- Official Ukrainian team tie results (active non-excluded competitions only;
-- see vars.excluded_mart_event_families and docs/mart-exclusions.md).
select
    'ukraine'::text as source_system,
    t.source_event_id::text as source_event_id,
    t.tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case t.winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_ukraine__ties') }} as t
inner join {{ ref('stg_ukraine__events') }} as e
    on t.source_event_id = e.source_event_id
where
    t.tie_state = 'Finished'
    and not {{ is_excluded_mart_event_family('ukraine', 'e.event_tier_name') }}

union all

-- Official Russian team tie results (active non-excluded competitions only;
-- see vars.excluded_mart_event_families and docs/mart-exclusions.md).
select
    'russia'::text as source_system,
    t.source_event_id::text as source_event_id,
    t.tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case t.winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_russia__ties') }} as t
inner join {{ ref('stg_russia__events') }} as e
    on t.source_event_id = e.source_event_id
where
    t.tie_state = 'Finished'
    and not {{ is_excluded_mart_event_family('russia', 'e.event_family') }}

union all

-- Official Spanish Superdivisión team tie results (6-rubber ties can draw 3-3;
-- 2021-2023 Women's 7-rubber ties and playoffs are first to 4).
select
    'spain'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_spain__ties') }}
where tie_state = 'Finished'

union all

-- Official Multi-Sport Games team tie results (Asian Games, Commonwealth Games,
-- European Games).
select
    'multisport'::text as source_system,
    source_event_id::text as source_event_id,
    tie_id::text as parent_document_code,
    null::text as team_1_code,
    null::text as team_2_code,
    case winner_side
        when 'Home' then '1'
        when 'Away' then '2'
        when 'Draw' then 'draw'
    end as winner_side
from {{ ref('stg_multisport__ties') }}
where tie_state = 'Finished'
