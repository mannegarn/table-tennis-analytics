{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'An FNTR team roster in fntr_participants_raw has two distinct players with the exact same normalized (first_name, last_name) on the same team, making meetings.team.series.games player lookup ambiguous.'
}}) }}

-- Guard 1:1 (championship_id, discipline_id, team_id, first_name, last_name)
-- uniqueness on FNTR team rosters so group team rubber player resolution is
-- strictly unambiguous.
with roster_players as (
    select
        p.championship_id,
        p.discipline_id,
        {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
            as team_id,
        nullif(btrim(tm.value ->> 'name'), '') as team_name,
        {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}
            as player_id,
        {{ normalize_cyrillic_match_key("comp.value ->> 'first_name'") }} as norm_first,
        {{ normalize_cyrillic_match_key("comp.value ->> 'last_name'") }} as norm_last
    from {{ source('russia', 'fntr_participants_raw') }} as p
    inner join {{ source('russia', 'fntr_discipline_targets') }} as dt
        on
            p.championship_id = dt.championship_id
            and p.discipline_id = dt.discipline_id
    inner join {{ source('russia', 'fntr_event_targets') }} as et
        on dt.championship_id = et.championship_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(p.payload) = 'array' then p.payload
                else '[]'::jsonb
            end
        ) as tm (value)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(tm.value) = 'object'
                    and jsonb_typeof(tm.value -> 'competitors') = 'array'
                    then tm.value -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where
        et.is_active
        and dt.is_active
        and dt.discipline_kind in ('mens_team', 'womens_team')
        and jsonb_typeof(comp.value) = 'object'
        and {{ jsonb_safe_int('tm.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
        and {{ jsonb_safe_int('comp.value', 'id', sql_type='bigint', positive_only=true) }}
        is not null
)

select
    championship_id,
    discipline_id,
    team_id,
    min(team_name) as team_name,
    norm_first,
    norm_last,
    count(distinct player_id) as distinct_player_count
from roster_players
where
    norm_first is not null
    and norm_last is not null
group by
    championship_id,
    discipline_id,
    team_id,
    norm_first,
    norm_last
having count(distinct player_id) > 1
