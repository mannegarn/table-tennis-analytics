{{ config(
    alias='dim_matches',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk)",
        "create index on {{ this }} (event_sk)",
        "create unique index on {{ this }} (source_system, source_event_id, document_code)",
        "analyze {{ this }}",
    ],
) }}

-- Master TTBL Damen match dimension covering all deduplicated TTBL Damen rubbers
-- (singles and doubles, Finished and Inactive, including unassigned-player
-- walkovers), mirroring marts_wtt.dim_matches and marts_ttbl.dim_matches.
with pokal_ff_team_appearances as (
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
)

select
    {{ surrogate_key("'ttbl_damen'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'ttbl_damen'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.meeting_id as parent_document_code,
    r.rubber_index as rubber_number,
    null::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    'women'::text as gender_category,
    'Women''s Team'::text as sub_event_type,
    case
        when t.group_type = 'RegularSeason' then '1. Bundesliga Damen'
        when t.group_type = 'PlayOff' then '1. Bundesliga Damen Play-Off'
        when t.group_type = 'PokalQuali' then 'DTTB-Pokal Damen Qualifikation'
        when t.group_type = 'PokalFinalFour' then 'DTTB-Pokal Damen Final Four'
    end as sub_event_name,
    t.home_team_name || ' vs ' || t.away_team_name as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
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
    coalesce(t.round_name, t.group_type) as round_name,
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
    null::smallint as group_number,
    null::integer as match_number_in_round,
    t.start_date_utc,
    t.start_date_local,
    t.venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'
        else 'INACTIVE'
    end as result_status,
    false as is_live,
    true as has_match_details,
    false as has_commentary
from {{ ref('stg_ttbl_damen__rubbers') }} as r
inner join {{ ref('stg_ttbl_damen__ties') }} as t
    on
        r.meeting_id = t.meeting_id
        and r.source_event_id = t.source_event_id
inner join {{ ref('ttbl_damen__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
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
