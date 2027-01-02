{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Deterministic 1:1 crosswalk from dttb.click-tt.de ('clicktt:<person_id>')
-- to legacy mytischtennis.de ('NU...') player IDs, built strictly from
-- overlapping Finished singles rubber slots (meeting_id, rubber_index, side)
-- present in both matches_raw and clicktt_matches_raw and guarded by folded
-- sorted-token name equality.
with overlapping_meetings as (
    select cm.meeting_id
    from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
    inner join {{ source('ttbl_damen', 'matches_raw') }} as mr
        on cm.meeting_id = mr.meeting_id
    where
        not {{ jsonb_safe_bool('cm.payload', 'is_login_gated', 'false') }}
        and not {{ jsonb_safe_bool('cm.payload', 'is_stub_unplayed', 'false') }}
        and {{ jsonb_safe_bool('cm.payload', 'has_rubber_table', 'false') }}
),

legacy_singles_slots as (
    select
        m.meeting_id,
        rm.ord::smallint as rubber_index,
        side.side_name as side,
        case
            when
                jsonb_typeof(side.player_json) = 'object'
                and nullif(btrim(side.player_json ->> 'person_id'), '') is not null
                and nullif(btrim(side.player_json ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(side.player_json ->> 'lastname'), ''))
                <> 'nicht anwesend'
                then nullif(btrim(side.player_json ->> 'person_id'), '')
        end as nu_person_id,
        case
            when
                jsonb_typeof(side.player_json) = 'object'
                and nullif(btrim(side.player_json ->> 'person_id'), '') is not null
                and nullif(btrim(side.player_json ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(side.player_json ->> 'lastname'), ''))
                <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(side.player_json ->> 'firstname', '')
                        || ' '
                        || coalesce(side.player_json ->> 'lastname', '')
                    ),
                    ''
                )
        end as nu_full_name
    from {{ source('ttbl_damen', 'matches_raw') }} as m
    inner join overlapping_meetings as om
        on m.meeting_id = om.meeting_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'meetingReport' -> 'match') = 'array'
                    then m.payload -> 'meetingReport' -> 'match'
                else '[]'::jsonb
            end
        ) with ordinality as rm (value, ord)
    cross join
        lateral (
            values
                ('home'::text, rm.value -> 'mm_player11'),
                ('away'::text, rm.value -> 'mm_player21')
        ) as side (side_name, player_json)
    where
        jsonb_typeof(rm.value) = 'object'
        and not (
            lower(coalesce(btrim(rm.value ->> 'game_type'), '')) = 'double'
            or coalesce(btrim(rm.value ->> 'match_name'), '') ~ '^D[0-9]'
        )
        and (
            (
                coalesce({{ jsonb_safe_int('rm.value', 'matches_home', 'smallint') }}, 0)
                + coalesce({{ jsonb_safe_int('rm.value', 'matches_guest', 'smallint') }}, 0)
            ) > 0
            or (
                coalesce({{ jsonb_safe_int('rm.value', 'sets_home', 'smallint') }}, 0)
                + coalesce({{ jsonb_safe_int('rm.value', 'sets_guest', 'smallint') }}, 0)
            ) > 0
            or {{ jsonb_safe_bool('rm.value', 'home_penalty', 'false') }}
            or {{ jsonb_safe_bool('rm.value', 'guest_penalty', 'false') }}
        )
),

clicktt_singles_slots as (
    select
        cm.meeting_id,
        coalesce(
            {{ jsonb_safe_int('rm.value', 'rubber_index', 'smallint', true) }},
            rm.ord::smallint
        ) as rubber_index,
        side.side_name as side,
        case
            when
                jsonb_typeof(side.player_json) = 'object'
                and not {{ jsonb_safe_bool('side.player_json', 'is_absent', 'false') }}
                and nullif(btrim(side.player_json ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(side.player_json ->> 'lastname'), ''))
                <> 'nicht anwesend'
                then 'clicktt:' || btrim(side.player_json ->> 'person_id')
        end as clicktt_person_id,
        case
            when
                jsonb_typeof(side.player_json) = 'object'
                and not {{ jsonb_safe_bool('side.player_json', 'is_absent', 'false') }}
                and nullif(btrim(side.player_json ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(side.player_json ->> 'lastname'), ''))
                <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(side.player_json ->> 'firstname', '')
                        || ' '
                        || coalesce(side.player_json ->> 'lastname', '')
                    ),
                    ''
                )
        end as clicktt_full_name
    from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
    inner join overlapping_meetings as om
        on cm.meeting_id = om.meeting_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(cm.payload -> 'rubbers') = 'array'
                    then cm.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) with ordinality as rm (value, ord)
    cross join
        lateral (
            values
                (
                    'home'::text,
                    case
                        when jsonb_typeof(rm.value -> 'home_players') = 'array'
                            then rm.value -> 'home_players' -> 0
                    end
                ),
                (
                    'away'::text,
                    case
                        when jsonb_typeof(rm.value -> 'away_players') = 'array'
                            then rm.value -> 'away_players' -> 0
                    end
                )
        ) as side (side_name, player_json)
    where
        jsonb_typeof(rm.value) = 'object'
        and not (
            lower(coalesce(btrim(rm.value ->> 'game_type'), '')) = 'double'
            or coalesce(btrim(rm.value ->> 'match_name'), '') ~ '^D[0-9]'
        )
        and (
            (
                coalesce({{ jsonb_safe_int('rm.value', 'matches_home', 'smallint') }}, 0)
                + coalesce({{ jsonb_safe_int('rm.value', 'matches_guest', 'smallint') }}, 0)
            ) > 0
            or (
                coalesce({{ jsonb_safe_int('rm.value', 'sets_home', 'smallint') }}, 0)
                + coalesce({{ jsonb_safe_int('rm.value', 'sets_guest', 'smallint') }}, 0)
            ) > 0
        )
),

paired_slots as (
    select
        c.clicktt_person_id,
        l.nu_person_id,
        l.meeting_id,
        c.clicktt_full_name,
        l.nu_full_name,
        (
            {{ normalize_player_name_tokens('c.clicktt_full_name') }}
            = {{ normalize_player_name_tokens('l.nu_full_name') }}
        ) as names_match
    from legacy_singles_slots as l
    inner join clicktt_singles_slots as c
        on
            l.meeting_id = c.meeting_id
            and l.rubber_index = c.rubber_index
            and l.side = c.side
    where
        l.nu_person_id is not null
        and c.clicktt_person_id is not null
),

pair_summary as (
    select
        clicktt_person_id,
        nu_person_id,
        count(*)::integer as overlap_slot_count,
        count(distinct meeting_id)::integer as overlap_meeting_count,
        bool_and(coalesce(names_match, false)) as all_slots_name_matched,
        min(clicktt_full_name) as sample_clicktt_name,
        min(nu_full_name) as sample_nu_name
    from paired_slots
    group by
        clicktt_person_id,
        nu_person_id
),

with_cardinality as (
    select
        ps.*,
        count(*) over (partition by ps.clicktt_person_id)::integer as nu_ids_per_clicktt,
        count(*) over (partition by ps.nu_person_id)::integer as clicktt_ids_per_nu
    from pair_summary as ps
)

select
    clicktt_person_id,
    nu_person_id,
    overlap_slot_count,
    overlap_meeting_count,
    all_slots_name_matched,
    nu_ids_per_clicktt,
    clicktt_ids_per_nu,
    (
        nu_ids_per_clicktt = 1
        and clicktt_ids_per_nu = 1
        and all_slots_name_matched
    ) as is_valid_1to1_bridge,
    sample_clicktt_name,
    sample_nu_name
from with_cardinality
