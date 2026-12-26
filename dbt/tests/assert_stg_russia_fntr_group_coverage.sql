{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'An FNTR group-stage singles match or team tie failed 1:1 coverage from fntr_player_meetings_raw or failed per_event_id / roster player resolution. Check meetings collection and staging_russia SQL.'
}}) }}

-- Enforce 1:1 coverage from fntr_player_meetings_raw onto canonical
-- schedule(group) singles games and team ties, and verify 100% global player
-- ID resolution across group singles and group team rubbers.
select
    'group_singles'::text as stage_kind,
    rubber_id as item_id,
    championship_id,
    discipline_id,
    case
        when home_player_1_id is null or away_player_1_id is null
            then 'unresolved_global_player_id'
        when not is_default_upstream and not has_meetings_match
            then 'missing_meetings_match'
        when not is_default_upstream and games_count = 0
            then 'missing_meetings_sets'
    end as violation
from {{ ref('stg_russia__fntr_group_singles') }}
where
    home_player_1_id is null
    or away_player_1_id is null
    or (not is_default_upstream and (not has_meetings_match or games_count = 0))

union all

select
    'group_team_tie'::text as stage_kind,
    tie_id as item_id,
    championship_id,
    discipline_id,
    'missing_meetings_team_series'::text as violation
from {{ ref('stg_russia__fntr_group_team_ties') }}
where
    sched_played_rubbers > 0
    and not has_meetings_match

union all

select
    'group_team_rubber'::text as stage_kind,
    rubber_id as item_id,
    championship_id,
    discipline_id,
    'unresolved_team_roster_player'::text as violation
from {{ ref('stg_russia__rubbers') }}
where
    rubber_id like 'fntr-grp-tie:%'
    and not is_default_upstream
    and (home_player_1_id is null or away_player_1_id is null)
