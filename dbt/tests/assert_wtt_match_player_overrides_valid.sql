-- Assert every active row in corrections.wtt_match_player references a real
-- WTT senior singles match where the specified side carries wrong_player_id,
-- and correct_player_id exists in wtt__dim_players with matching gender.
with raw_wtt_sides as (
    select
        d.event_id,
        d.document_code,
        e.gender_category,
        coalesce(
            d.comp_1_player_1_id,
            case
                when d.comp_1_id ~ '^[0-9]+$' and d.comp_1_id::bigint > 0
                    then d.comp_1_id::bigint
            end
        ) as raw_p1_id,
        coalesce(
            d.comp_2_player_1_id,
            case
                when d.comp_2_id ~ '^[0-9]+$' and d.comp_2_id::bigint > 0
                    then d.comp_2_id::bigint
            end
        ) as raw_p2_id
    from {{ ref('stg_match_details') }} as d
    inner join {{ ref('stg_match_entries') }} as e
        on
            d.event_id = e.event_id
            and d.document_code = e.document_code
    where
        e.discipline = 'singles'
        and not e.is_youth
        and not e.is_para
        and d.result_status = 'OFFICIAL'
        and d.comp_1_player_2_id is null
        and d.comp_2_player_2_id is null

    union all

    select
        r.event_id,
        r.document_code,
        r.gender_category,
        r.comp_1_player_1_id as raw_p1_id,
        r.comp_2_player_1_id as raw_p2_id
    from {{ ref('stg_team_match_rubbers') }} as r
    where
        r.discipline = 'singles'
        and not r.is_youth
        and not r.is_para
        and r.result_status = 'OFFICIAL'
)

select
    o.event_id,
    o.document_code,
    o.player_side,
    o.wrong_player_id,
    o.correct_player_id,
    m.raw_p1_id,
    m.raw_p2_id,
    p.ittf_id as matched_correct_ittf_id,
    p.gender as correct_player_gender
from {{ ref('wtt_match_player_overrides') }} as o
left join raw_wtt_sides as m
    on
        o.event_id = m.event_id
        and o.document_code = m.document_code
left join {{ ref('wtt__dim_players') }} as p
    on o.correct_player_id::text = p.ittf_id
where
    m.document_code is null
    or (o.player_side = 1 and m.raw_p1_id is distinct from o.wrong_player_id)
    or (o.player_side = 2 and m.raw_p2_id is distinct from o.wrong_player_id)
    or p.ittf_id is null
    or (
        m.gender_category = 'men'
        and p.gender is not null
        and p.gender <> 'M'
    )
    or (
        m.gender_category = 'women'
        and p.gender is not null
        and p.gender <> 'F'
    )
