-- Verify the deterministic click-TT ('clicktt:<person_id>') -> legacy ('NU...')
-- player crosswalk built from overlapping Finished singles slots across
-- matches_raw and clicktt_matches_raw:
--   1. Every observed pair in stg_ttbl_damen__clicktt_player_bridge must be
--      strictly 1:1 and match on normalize_player_name_tokens.
--   2. Every overlapping Finished singles slot (meeting_id, rubber_index, side)
--      must agree on whether a non-absent player is present on both sources.
with bridge_violations as (
    select
        case
            when not all_slots_name_matched then 'bridge_name_mismatch'::text
            when nu_ids_per_clicktt > 1 then 'bridge_clicktt_maps_to_multiple_nu'::text
            when clicktt_ids_per_nu > 1 then 'bridge_nu_maps_to_multiple_clicktt'::text
            else 'bridge_invalid'::text
        end as violation,
        clicktt_person_id,
        nu_person_id,
        null::text as meeting_id,
        null::smallint as rubber_index,
        null::text as side,
        sample_clicktt_name,
        sample_nu_name
    from {{ ref('stg_ttbl_damen__clicktt_player_bridge') }}
    where not is_valid_1to1_bridge
),

overlapping_meetings as (
    select cm.meeting_id
    from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
    inner join {{ source('ttbl_damen', 'matches_raw') }} as mr
        on cm.meeting_id = mr.meeting_id
    where
        not {{ jsonb_safe_bool('cm.payload', 'is_login_gated', 'false') }}
        and not {{ jsonb_safe_bool('cm.payload', 'is_stub_unplayed', 'false') }}
        and {{ jsonb_safe_bool('cm.payload', 'has_rubber_table', 'false') }}
),

legacy_slots as (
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
        nullif(
            btrim(
                coalesce(side.player_json ->> 'firstname', '')
                || ' '
                || coalesce(side.player_json ->> 'lastname', '')
            ),
            ''
        ) as nu_full_name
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

clicktt_slots as (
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
        nullif(
            btrim(
                coalesce(side.player_json ->> 'firstname', '')
                || ' '
                || coalesce(side.player_json ->> 'lastname', '')
            ),
            ''
        ) as clicktt_full_name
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

slot_parity_violations as (
    select
        case
            when l.meeting_id is null then 'clicktt_finished_singles_slot_missing_in_legacy'::text
            when c.meeting_id is null then 'legacy_finished_singles_slot_missing_in_clicktt'::text
            when l.nu_person_id is null and c.clicktt_person_id is not null
                then 'legacy_absent_but_clicktt_populated'::text
            when l.nu_person_id is not null and c.clicktt_person_id is null
                then 'clicktt_absent_but_legacy_populated'::text
        end as violation,
        c.clicktt_person_id,
        l.nu_person_id,
        coalesce(l.meeting_id, c.meeting_id) as meeting_id,
        coalesce(l.rubber_index, c.rubber_index) as rubber_index,
        coalesce(l.side, c.side) as side,
        c.clicktt_full_name as sample_clicktt_name,
        l.nu_full_name as sample_nu_name
    from legacy_slots as l
    full outer join clicktt_slots as c
        on
            l.meeting_id = c.meeting_id
            and l.rubber_index = c.rubber_index
            and l.side = c.side
    where
        l.meeting_id is null
        or c.meeting_id is null
        or (l.nu_person_id is null) <> (c.clicktt_person_id is null)
)

select * from bridge_violations
union all
select * from slot_parity_violations
