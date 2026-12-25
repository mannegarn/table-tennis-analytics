-- Assert every active row in corrections.wtt_deduced_match references an
-- existing WTT event, does not collide with an upstream match entry or team
-- rubber, and pairs two existing wtt__dim_players of matching gender.
with existing_wtt_docs as (
    select
        event_id,
        document_code
    from {{ ref('stg_match_entries') }}
    union
    select
        event_id,
        document_code
    from {{ ref('stg_team_match_rubbers') }}
)

select
    dm.event_id,
    dm.document_code,
    dm.gender_category,
    dm.p1_player_id,
    dm.p2_player_id,
    ev.source_event_id as matched_event_id,
    ex.document_code as colliding_upstream_doc,
    p1.ittf_id as p1_ittf_id,
    p1.gender as p1_gender,
    p2.ittf_id as p2_ittf_id,
    p2.gender as p2_gender
from {{ ref('wtt_deduced_matches') }} as dm
left join {{ ref('wtt__dim_events') }} as ev
    on dm.event_id = ev.source_event_id
left join existing_wtt_docs as ex
    on
        dm.event_id = ex.event_id
        and dm.document_code = ex.document_code
left join {{ ref('wtt__dim_players') }} as p1
    on dm.p1_player_id::text = p1.ittf_id
left join {{ ref('wtt__dim_players') }} as p2
    on dm.p2_player_id::text = p2.ittf_id
where
    ev.source_event_id is null
    or ev.event_type = 'Para Open'
    or ev.event_name ~* '\m(para|paralympic)\M'
    or ex.document_code is not null
    or p1.ittf_id is null
    or p2.ittf_id is null
    or (
        dm.gender_category = 'men'
        and (
            (p1.gender is not null and p1.gender <> 'M')
            or (p2.gender is not null and p2.gender <> 'M')
        )
    )
    or (
        dm.gender_category = 'women'
        and (
            (p1.gender is not null and p1.gender <> 'F')
            or (p2.gender is not null and p2.gender <> 'F')
        )
    )
