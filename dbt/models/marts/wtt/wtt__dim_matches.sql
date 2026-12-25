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

with entry_matches as (
    select
        e.event_id,
        e.document_code,
        false as is_team_rubber,
        null::text as parent_document_code,
        null::smallint as rubber_number,
        e.match_id as source_match_id,
        e.discipline,
        e.gender_category,
        e.sub_event_type,
        d.sub_event_name,
        d.sub_event_description,
        e.age_category,
        e.is_youth,
        e.is_para,
        e.para_class,
        case
            when e.discipline = 'team' and d.sub_event_description ilike 'stage 2 - group%'
                then 'GP##'
            when
                e.discipline = 'team'
                and e.raw_round_token = 'FNL-'
                and d.sub_event_description ilike '%bronze%'
                then 'FNL2'
            else e.raw_round_token
        end as raw_round_token,
        e.group_number,
        e.match_number_in_round,
        d.start_date_utc,
        coalesce(d.start_date_local, e.start_date_local) as start_date_local,
        d.venue_name,
        d.table_name,
        d.table_number,
        d.duration,
        d.ttr_review,
        d.max_challenges_per_competitor,
        coalesce(d.result_status, e.full_results) as result_status,
        (d.event_id is not null) as has_match_details
    from {{ ref('stg_match_entries') }} as e
    left join {{ ref('stg_match_details') }} as d
        on
            e.event_id = d.event_id
            and e.document_code = d.document_code
),

team_rubbers as (
    select
        r.event_id,
        r.document_code,
        true as is_team_rubber,
        r.parent_document_code,
        r.rubber_number,
        null::bigint as source_match_id,
        r.discipline,
        coalesce(
            r.gender_category,
            case
                when
                    coalesce(p1a.gender, p1b.gender, p2a.gender, p2b.gender) = 'M'
                    and coalesce(p1a.gender, 'M') = 'M'
                    and coalesce(p1b.gender, 'M') = 'M'
                    and coalesce(p2a.gender, 'M') = 'M'
                    and coalesce(p2b.gender, 'M') = 'M'
                    then 'men'
                when
                    coalesce(p1a.gender, p1b.gender, p2a.gender, p2b.gender) = 'F'
                    and coalesce(p1a.gender, 'F') = 'F'
                    and coalesce(p1b.gender, 'F') = 'F'
                    and coalesce(p2a.gender, 'F') = 'F'
                    and coalesce(p2b.gender, 'F') = 'F'
                    then 'women'
            end
        ) as gender_category,
        pe.sub_event_type,
        r.sub_event_name,
        r.sub_event_description,
        r.age_category,
        r.is_youth,
        r.is_para,
        r.para_class,
        r.raw_round_token,
        r.group_number,
        r.match_number_in_round,
        r.start_date_utc,
        r.start_date_local,
        r.venue_name,
        r.table_name,
        r.table_number,
        r.duration,
        r.ttr_review,
        r.max_challenges_per_competitor,
        r.result_status,
        true as has_match_details
    from {{ ref('stg_team_match_rubbers') }} as r
    left join {{ ref('stg_match_entries') }} as pe
        on
            r.event_id = pe.event_id
            and r.parent_document_code = pe.document_code
    left join {{ ref('wtt__dim_players') }} as p1a
        on r.comp_1_player_1_id::text = p1a.ittf_id
    left join {{ ref('wtt__dim_players') }} as p1b
        on r.comp_1_player_2_id::text = p1b.ittf_id
    left join {{ ref('wtt__dim_players') }} as p2a
        on r.comp_2_player_1_id::text = p2a.ittf_id
    left join {{ ref('wtt__dim_players') }} as p2b
        on r.comp_2_player_2_id::text = p2b.ittf_id
),

deduced_matches as (
    select
        dm.event_id,
        dm.document_code,
        false as is_team_rubber,
        null::text as parent_document_code,
        null::smallint as rubber_number,
        null::bigint as source_match_id,
        'singles'::text as discipline,
        dm.gender_category,
        case
            when dm.gender_category = 'men' then 'Men''s Singles'
            else 'Women''s Singles'
        end as sub_event_type,
        case
            when dm.gender_category = 'men' then 'Men''s Singles'
            else 'Women''s Singles'
        end as sub_event_name,
        'Deduced from bracket (upstream round missing)'::text as sub_event_description,
        'senior'::text as age_category,
        false as is_youth,
        false as is_para,
        null::text as para_class,
        dm.raw_round_token,
        null::smallint as group_number,
        coalesce(
            case
                when substring(dm.document_code from 27 for 4) ~ '^[0-9]{4}$'
                    then substring(dm.document_code from 27 for 4)::integer
            end,
            0
        ) as match_number_in_round,
        (dm.match_date::timestamp at time zone 'UTC') as start_date_utc,
        dm.match_date::timestamp as start_date_local,
        null::text as venue_name,
        null::text as table_name,
        null::text as table_number,
        null::text as duration,
        null::boolean as ttr_review,
        null::smallint as max_challenges_per_competitor,
        'OFFICIAL'::text as result_status,
        false as has_match_details
    from {{ ref('wtt_deduced_matches') }} as dm
),

all_matches as (
    select * from entry_matches
    union all
    select * from team_rubbers
    union all
    select * from deduced_matches
),

commentary_matches as (
    select
        event_id,
        document_code
    from {{ source('wtt', 'match_commentary_raw') }}
    where received_count > 0
)

select
    {{ surrogate_key("'wtt'", ['m.event_id', 'm.document_code']) }} as match_sk,
    ev.event_sk,
    'wtt'::text as source_system,
    m.event_id as source_event_id,
    m.document_code,
    m.parent_document_code,
    m.rubber_number,
    m.source_match_id,
    m.discipline,
    m.is_team_rubber,
    m.gender_category,
    m.sub_event_type,
    m.sub_event_name,
    m.sub_event_description,
    m.age_category,
    m.is_youth,
    (
        m.is_para
        or ev.event_type = 'Para Open'
        or ev.event_name ~* '\m(para|paralympic)\M'
    ) as is_para,
    m.para_class,
    m.raw_round_token,
    rc.round_code,
    rc.round_name,
    rc.round_stage,
    rc.round_order,
    m.group_number,
    m.match_number_in_round,
    m.start_date_utc,
    m.start_date_local,
    m.venue_name,
    m.table_name,
    m.table_number,
    m.duration,
    m.ttr_review,
    m.max_challenges_per_competitor,
    m.result_status,
    coalesce(m.result_status = 'LIVE', false) as is_live,
    m.has_match_details,
    (cm.event_id is not null) as has_commentary
from all_matches as m
inner join {{ ref('wtt__dim_events') }} as ev
    on m.event_id = ev.source_event_id
inner join {{ ref('round_codes') }} as rc
    on m.raw_round_token = rc.raw_round_token
left join commentary_matches as cm
    on
        m.event_id = cm.event_id
        and m.document_code = cm.document_code
