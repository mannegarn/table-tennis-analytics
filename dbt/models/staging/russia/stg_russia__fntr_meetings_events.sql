{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Single-pass unpacked FNTR player meetings matched to active FNTR flagship
-- championships on normalized title + date overlap (+-2 days). Excludes PLNT
-- tours and non-flagship tournaments so downstream group-stage singles and
-- group-stage team models never re-scan raw fntr_player_meetings_raw payloads.
with active_events as materialized (
    select
        et.championship_id,
        {{ normalize_cyrillic_match_key(
            "regexp_replace(coalesce(et.title, ''), '[«»\"''–—-]+', ' ', 'g')"
        ) }} as norm_title,
        {{ normalize_cyrillic_match_key(
            "regexp_replace(coalesce(et.short_title, ''), '[«»\"''–—-]+', ' ', 'g')"
        ) }} as norm_short_title,
        {{ normalize_cyrillic_match_key(
            "regexp_replace(coalesce(cd.payload ->> 'title', ''), '[«»\"''–—-]+', ' ', 'g')"
        ) }} as norm_detail_title,
        {{ normalize_cyrillic_match_key("coalesce(et.city, cd.payload ->> 'city')") }}
            as norm_city,
        least(
            coalesce(
                et.arrival_date,
                {{ jsonb_safe_iso_date('cd.payload', 'arrival_day', allow_timestamp_prefix=true) }},
                et.start_date,
                et.finish_date
            ),
            coalesce(
                et.start_date,
                et.arrival_date,
                et.finish_date
            )
        ) as win_start,
        greatest(
            coalesce(
                et.finish_date,
                {{ jsonb_safe_iso_date('cd.payload', 'finish_date', allow_timestamp_prefix=true) }},
                et.start_date,
                et.arrival_date
            ),
            coalesce(
                et.start_date,
                et.finish_date,
                et.arrival_date
            )
        ) as win_end
    from {{ source('russia', 'fntr_event_targets') }} as et
    left join {{ source('russia', 'fntr_championship_details_raw') }} as cd
        on et.championship_id = cd.championship_id
    where et.is_active
),

raw_meeting_events_all as (
    select
        m.player_id as owner_player_id,
        m.year as meetings_year,
        ev.ord::integer as event_ord,
        nullif(btrim(ev.value ->> 'name'), '') as raw_event_name,
        {{ normalize_cyrillic_match_key(
            "regexp_replace(coalesce(ev.value ->> 'name', ''), '[«»\"''–—-]+', ' ', 'g')"
        ) }} as norm_event_name,
        {{ normalize_cyrillic_match_key("ev.value ->> 'city'") }} as norm_city,
        {{ jsonb_safe_iso_date('ev.value', 'arrival_day', allow_timestamp_prefix=true) }}
            as ev_start_date,
        {{ jsonb_safe_iso_date('ev.value', 'date_end', allow_timestamp_prefix=true) }}
            as ev_end_date,
        {{ jsonb_safe_int('ev.value', 'year', sql_type='integer') }} as ev_year,
        case
            when jsonb_typeof(ev.value -> 'single') = 'array'
                then ev.value -> 'single'
            else '[]'::jsonb
        end as single_json,
        case
            when jsonb_typeof(ev.value -> 'team') = 'array'
                then ev.value -> 'team'
            else '[]'::jsonb
        end as team_json,
        m.fetched_at
    from {{ source('russia', 'fntr_player_meetings_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'data') = 'array'
                    then m.payload -> 'data'
                else '[]'::jsonb
            end
        ) with ordinality as ev (value, ord)
    where jsonb_typeof(ev.value) = 'object'
),

raw_meeting_events as materialized (
    select *
    from raw_meeting_events_all
    where
        norm_event_name is not null
        and norm_event_name !~ '(премьер.?лиг|супер.?лиг|высшая лиг|кч фнтр|плнт)'
),

candidate_matches as (
    select
        rm.owner_player_id,
        rm.meetings_year,
        rm.event_ord,
        ae.championship_id,
        rm.raw_event_name,
        rm.ev_start_date,
        rm.ev_end_date,
        rm.single_json,
        rm.team_json,
        rm.fetched_at,
        (
            rm.ev_start_date is not null
            and ae.win_start is not null
            and rm.ev_start_date = ae.win_start
            and coalesce(rm.ev_end_date, rm.ev_start_date) = ae.win_end
        ) as is_exact_date_match,
        (
            rm.norm_event_name = ae.norm_title
            or rm.norm_event_name = ae.norm_detail_title
            or (
                ae.norm_short_title is not null
                and rm.norm_event_name = ae.norm_short_title
            )
        ) as is_exact_title_match,
        (
            rm.norm_city is not null
            and ae.norm_city is not null
            and rm.norm_city = ae.norm_city
        ) as is_exact_city_match,
        abs(
            coalesce(rm.ev_start_date, ae.win_start) - ae.win_start
        ) as start_date_diff
    from raw_meeting_events as rm
    inner join active_events as ae
        on
            (
                (
                    rm.ev_start_date is not null
                    and ae.win_start is not null
                    and rm.ev_start_date <= ae.win_end
                    and coalesce(rm.ev_end_date, rm.ev_start_date) >= ae.win_start
                )
                or (
                    rm.ev_start_date is null
                    and ae.win_start is not null
                    and extract(year from ae.win_start)::integer
                    = coalesce(rm.ev_year, rm.meetings_year)
                )
            )
            and (
                rm.norm_event_name = ae.norm_title
                or rm.norm_event_name = ae.norm_detail_title
                or (
                    ae.norm_short_title is not null
                    and rm.norm_event_name = ae.norm_short_title
                )
                or (
                    rm.ev_start_date is not null
                    and ae.win_start is not null
                    and (
                        (
                            ae.norm_short_title is not null
                            and char_length(ae.norm_short_title) >= 8
                            and strpos(rm.norm_event_name, ae.norm_short_title) > 0
                        )
                        or (
                            char_length(rm.norm_event_name) >= 8
                            and strpos(ae.norm_title, rm.norm_event_name) > 0
                        )
                    )
                )
            )
),

ranked as (
    select
        *,
        row_number() over (
            partition by owner_player_id, meetings_year, event_ord
            order by
                is_exact_date_match desc,
                is_exact_title_match desc,
                is_exact_city_match desc,
                start_date_diff asc nulls last,
                championship_id asc
        ) as rn
    from candidate_matches
),

deduped_per_owner_champ as (
    select
        *,
        row_number() over (
            partition by owner_player_id, championship_id
            order by
                is_exact_date_match desc,
                is_exact_title_match desc,
                is_exact_city_match desc,
                start_date_diff asc nulls last,
                meetings_year desc,
                event_ord asc
        ) as owner_champ_rn
    from ranked
    where rn = 1
)

select
    owner_player_id,
    meetings_year,
    event_ord,
    championship_id,
    raw_event_name,
    ev_start_date,
    ev_end_date,
    single_json,
    team_json,
    fetched_at
from deduped_per_owner_champ
where owner_champ_rn = 1
