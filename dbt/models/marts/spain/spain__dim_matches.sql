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

-- Master Spanish Superdivisión match dimension covering all staged rubbers
-- (singles and doubles), preserving home-club table/ball models, venues,
-- umpires, notes, and collection metadata on the source mart.
select
    {{ surrogate_key("'spain'", ['r.source_event_id', 'r.rubber_id']) }} as match_sk,
    ev.event_sk,
    'spain'::text as source_system,
    r.source_event_id,
    r.rubber_id as document_code,
    r.tie_id as parent_document_code,
    r.rubber_number,
    t.upstream_partido_id::bigint as source_match_id,
    r.discipline,
    true as is_team_rubber,
    r.gender_category,
    case r.gender_category
        when 'men' then 'Men''s Team'::text
        when 'women' then 'Women''s Team'::text
    end as sub_event_type,
    ev.event_tier_name as sub_event_name,
    case
        when
            t.home_team_name is not null
            and t.away_team_name is not null
            then t.home_team_name || ' vs ' || t.away_team_name
        else t.round_name
    end as sub_event_description,
    'senior'::text as age_category,
    false as is_youth,
    false as is_para,
    null::text as para_class,
    t.raw_round_token,
    t.round_code,
    t.round_name,
    t.round_stage,
    t.round_order,
    case
        when t.grupo > 0 then t.grupo
    end as group_number,
    null::integer as match_number_in_round,
    coalesce(
        r.match_start_utc,
        (r.match_date_local::timestamp + interval '12 hours')
        at time zone 'Europe/Madrid'
    ) as start_date_utc,
    coalesce(
        r.match_datetime_local,
        r.match_date_local::timestamp + interval '12 hours'
    ) as start_date_local,
    coalesce(t.venue_name, t.venue_raw) as venue_name,
    null::text as table_name,
    null::text as table_number,
    null::text as duration,
    false as ttr_review,
    null::integer as max_challenges_per_competitor,
    case
        when r.game_state = 'Finished' then 'OFFICIAL'::text
        else 'INACTIVE'::text
    end as result_status,
    false as is_live,
    (r.game_state = 'Finished') as has_match_details,
    false as has_commentary,
    r.season,
    r.liga_id,
    r.grupo,
    r.jornada,
    r.collection_mode,
    r.match_format,
    r.best_of,
    r.decider_game_rule,
    t.home_team_id,
    t.home_team_name,
    t.away_team_id,
    t.away_team_name,
    t.is_admin_override,
    t.upstream_acta_ref,
    t.upstream_partido_id,
    t.venue_raw,
    t.umpire_raw,
    t.notes_raw,
    t.home_table_model,
    t.home_ball_model,
    t.venue_address,
    t.venue_city,
    t.venue_province
from {{ ref('stg_spain__rubbers') }} as r
inner join {{ ref('stg_spain__ties') }} as t
    on r.tie_id = t.tie_id
inner join {{ ref('spain__dim_events') }} as ev
    on r.source_event_id = ev.source_event_id
where r.discipline is not null
