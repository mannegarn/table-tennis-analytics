{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack ETTU event categories and stage scoring rules from category_targets.
-- Detects 2026/27+ women's club fixed_3_games categories via Stupa's explicit
-- stage_rule_settings (rule_type = 'SP', rule_set = 3), ignoring deleted stages.
with stage_rules as (
    select
        ct.event_category_id,
        bool_or(
            upper(coalesce(rs.value -> 'rule' ->> 'rule_type', '')) = 'SP'
            and coalesce(rs.value ->> 'rule_set', '') = '3'
        ) as is_fixed_3_games_category
    from {{ source('ettu', 'category_targets') }} as ct
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ct.stages_json) = 'array' then ct.stages_json
                else '[]'::jsonb
            end
        ) as st (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(st.value) = 'object'
                    and (
                        st.value -> 'is_deleted' is null
                        or jsonb_typeof(st.value -> 'is_deleted') = 'null'
                        or (
                            jsonb_typeof(st.value -> 'is_deleted') = 'boolean'
                            and not (st.value ->> 'is_deleted')::boolean
                        )
                    )
                    and jsonb_typeof(
                        st.value -> 'stage_rule_settings' -> 'settings' -> 'settings'
                    ) = 'array'
                    then st.value -> 'stage_rule_settings' -> 'settings' -> 'settings'
                else '[]'::jsonb
            end
        ) as rs (value)
    where jsonb_typeof(rs.value) = 'object'
    group by ct.event_category_id
)

select
    ct.event_category_id,
    ct.event_id,
    e.source_event_id,
    e.season,
    e.competition_family,
    e.is_club_competition,
    nullif(nullif(btrim(ct.category_abbr), ''), '-') as category_abbr,
    btrim(regexp_replace(ct.category_name, '\s+', ' ', 'g')) as category_name,
    ct.participant_type_id,
    ct.gender_id,
    case ct.gender_id
        when 1 then 'men'
        when 2 then 'women'
        when 3 then 'mixed'
    end as gender_category,
    case ct.participant_type_id
        when 1 then 'singles'
        when 2 then 'team'
        when 3 then 'doubles'
        when 4 then 'mixed_doubles'
    end as discipline,
    jsonb_array_length(ct.stages_json)::smallint as stage_count,
    coalesce(sr.is_fixed_3_games_category, false) as is_fixed_3_games_category,
    ct.first_seen_at,
    ct.last_seen_at
from {{ source('ettu', 'category_targets') }} as ct
inner join {{ ref('stg_ettu__events') }} as e
    on ct.event_id = e.event_id
left join stage_rules as sr
    on ct.event_category_id = sr.event_category_id
