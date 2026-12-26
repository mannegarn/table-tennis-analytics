{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per non-cloned team tie across Ukrainian team competitions (Super
-- League, National Championships Teams, Ukrainian Cup Teams, Super Cup, and
-- Super League Qualifiers). Unpacks TOASTed tournaments_raw.payload in one
-- pass, resolves team names and Kyiv timestamps (falling back to tournament
-- start date at 12:00 Europe/Kyiv when match.time is null), and maps olympic
-- bracket indices mathematically to canonical round codes.
with team_tournaments as (
    select
        t.tournament_slug,
        t.tournament_id,
        t.source_event_id,
        t.series_slug,
        t.event_name,
        t.season,
        t.gender_category,
        t.start_date as tournament_start_date,
        t.end_date as tournament_end_date,
        t.venue_name,
        tr.payload,
        case
            when jsonb_typeof(tr.payload -> 'stages') = 'array'
                then jsonb_array_length(tr.payload -> 'stages')
            else 0
        end as stage_count
    from {{ ref('stg_ukraine__tournaments') }} as t
    inner join {{ source('ukraine', 'tournaments_raw') }} as tr
        on t.tournament_slug = tr.tournament_slug
    where t.is_team_tournament
),

team_competitors as (
    select
        tt.tournament_slug,
        nullif(btrim(comp.value ->> 'id'), '') as competitor_id,
        coalesce(
            nullif(
                btrim(regexp_replace(coalesce(comp.value ->> 'alias', ''), '\s+', ' ', 'g')),
                ''
            ),
            case
                when jsonb_typeof(comp.value -> 'team') = 'object'
                    then nullif(
                        btrim(
                            regexp_replace(
                                coalesce(comp.value -> 'team' ->> 'name', ''),
                                '\s+',
                                ' ',
                                'g'
                            )
                        ),
                        ''
                    )
            end,
            case
                when jsonb_typeof(comp.value -> 'team') = 'object'
                    then nullif(btrim(comp.value -> 'team' ->> 'slug'), '')
            end
        ) as team_name
    from team_tournaments as tt
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tt.payload -> 'competitors') = 'array'
                    then tt.payload -> 'competitors'
                else '[]'::jsonb
            end
        ) as comp (value)
    where jsonb_typeof(comp.value) = 'object'
),

raw_ties as (
    select
        tt.tournament_slug,
        tt.tournament_id,
        tt.source_event_id,
        tt.series_slug,
        tt.event_name,
        tt.season,
        tt.gender_category,
        tt.tournament_start_date,
        tt.tournament_end_date,
        tt.venue_name,
        tt.stage_count,
        (st.stage_ord - 1)::integer as stage_idx,
        (dr.draw_ord - 1)::integer as draw_idx,
        nullif(btrim(dr.value ->> 'id'), '') as draw_id,
        nullif(
            btrim(regexp_replace(coalesce(dr.value ->> 'name', ''), '\s+', ' ', 'g')),
            ''
        ) as draw_name,
        lower(nullif(btrim(dr.value ->> 'type'), '')) as draw_type,
        case
            when jsonb_typeof(dr.value -> 'competitorIds') = 'array'
                then jsonb_array_length(dr.value -> 'competitorIds')
            else 0
        end as draw_competitor_count,
        nullif(btrim(m.value ->> 'id'), '') as tie_id,
        nullif(btrim(m.value ->> 'competitorAId'), '') as home_competitor_id,
        nullif(btrim(m.value ->> 'competitorXId'), '') as away_competitor_id,
        case
            when jsonb_typeof(m.value -> 'isCloned') = 'boolean'
                then (m.value ->> 'isCloned')::boolean
            else false
        end as is_cloned,
        case
            when jsonb_typeof(m.value -> 'isReversed') = 'boolean'
                then (m.value ->> 'isReversed')::boolean
            else false
        end as is_reversed,
        case
            when
                coalesce(jsonb_typeof(m.value -> 'round'), '') in ('number', 'string')
                and btrim(m.value ->> 'round') ~ '^[0-9]{1,4}$'
                then btrim(m.value ->> 'round')::integer
        end as match_round,
        case
            when
                coalesce(jsonb_typeof(m.value -> 'index'), '') in ('number', 'string')
                and btrim(m.value ->> 'index') ~ '^[0-9]{1,5}$'
                then btrim(m.value ->> 'index')::integer
        end as match_index,
        case
            when
                coalesce(jsonb_typeof(m.value -> 'pointsA'), '') in ('number', 'string')
                and btrim(m.value ->> 'pointsA') ~ '^-?[0-9]{1,4}$'
                then btrim(m.value ->> 'pointsA')::smallint
        end as raw_home_score,
        case
            when
                coalesce(jsonb_typeof(m.value -> 'pointsX'), '') in ('number', 'string')
                and btrim(m.value ->> 'pointsX') ~ '^-?[0-9]{1,4}$'
                then btrim(m.value ->> 'pointsX')::smallint
        end as raw_away_score,
        {{ jsonb_safe_iso_timestamptz('m.value', 'time') }} as raw_time_utc,
        case
            when jsonb_typeof(m.value -> 'games') = 'array'
                then jsonb_array_length(m.value -> 'games')
            else 0
        end as rubber_count
    from team_tournaments as tt
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(tt.payload -> 'stages') = 'array'
                    then tt.payload -> 'stages'
                else '[]'::jsonb
            end
        ) with ordinality as st (value, stage_ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(st.value) = 'object'
                    and jsonb_typeof(st.value -> 'draws') = 'array'
                    then st.value -> 'draws'
                else '[]'::jsonb
            end
        ) with ordinality as dr (value, draw_ord)
    cross join
        lateral jsonb_array_elements(
            case
                when
                    jsonb_typeof(dr.value) = 'object'
                    and jsonb_typeof(dr.value -> 'matches') = 'array'
                    then dr.value -> 'matches'
                else '[]'::jsonb
            end
        ) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

with_bracket as (
    select
        rt.*,
        case
            when rt.draw_type = 'olympic' and rt.draw_competitor_count >= 2
                then ceil(log(2, rt.draw_competitor_count::numeric))::integer
        end as bracket_rounds
    from raw_ties as rt
    where
        not rt.is_cloned
        and rt.tie_id is not null
),

with_coords as (
    select
        wb.*,
        case
            when wb.bracket_rounds is not null and wb.bracket_rounds >= 1
                then power(2, wb.bracket_rounds - 1)::integer
        end as bracket_stride,
        case
            when
                wb.bracket_rounds is not null
                and wb.bracket_rounds >= 1
                and wb.match_index is not null
                then (wb.match_index / power(2, wb.bracket_rounds - 1)::integer)::integer
        end as round_idx,
        case
            when
                wb.bracket_rounds is not null
                and wb.bracket_rounds >= 1
                and wb.match_index is not null
                then (wb.match_index % power(2, wb.bracket_rounds - 1)::integer)::integer
        end as pos_in_round,
        (
            wb.draw_type = 'olympic'
            and wb.stage_count > 1
            and wb.stage_idx = 0
        ) as is_qual_bracket
    from with_bracket as wb
),

with_rounds as (
    select
        wc.*,
        case
            when wc.bracket_rounds is not null and wc.round_idx is not null
                then wc.bracket_rounds - 1 - wc.round_idx
        end as remaining_rounds,
        coalesce(
            wc.raw_time_utc,
            (
                (
                    coalesce(wc.tournament_start_date, wc.tournament_end_date)::timestamp
                    + interval '12 hours'
                ) at time zone 'Europe/Kyiv'
            )
        ) as start_date_utc
    from with_coords as wc
),

classified as (
    select
        wr.*,
        (wr.start_date_utc at time zone 'Europe/Kyiv') as start_date_local,
        (wr.start_date_utc at time zone 'Europe/Kyiv')::date as match_date_local,
        case
            when wr.series_slug in ('super-league', 'women-super-league')
                then 'LEAGUE'::text
            when wr.series_slug = 'supercup' then 'F'::text
            when wr.series_slug = 'qualification-matches' then 'PLAYOFF'::text
            when wr.draw_type = 'group' then 'GROUP'::text
            when wr.is_qual_bracket then 'QUAL'::text
            when wr.draw_type = 'olympic' and wr.remaining_rounds is not null
                then
                    case
                        when wr.remaining_rounds = 0 and wr.pos_in_round = 0 then 'F'
                        when wr.remaining_rounds = 0 and wr.pos_in_round = 1
                            then 'BRONZE'
                        when wr.remaining_rounds = 0 then 'PLACEMENT'
                        when wr.remaining_rounds = 1 and wr.pos_in_round < 2 then 'SF'
                        when wr.remaining_rounds = 2 and wr.pos_in_round < 4 then 'QF'
                        when wr.remaining_rounds = 3 and wr.pos_in_round < 8 then 'R16'
                        when wr.remaining_rounds = 4 and wr.pos_in_round < 16 then 'R32'
                        when wr.remaining_rounds = 5 and wr.pos_in_round < 32 then 'R64'
                        when wr.remaining_rounds = 6 and wr.pos_in_round < 64 then 'R128'
                        else 'PLACEMENT'
                    end
            else 'GROUP'::text
        end as round_code,
        case
            when wr.raw_home_score = -1 or wr.raw_away_score = -1 then 'Walkover'::text
            when
                wr.raw_home_score is not null
                and wr.raw_away_score is not null
                and wr.raw_home_score >= 0
                and wr.raw_away_score >= 0
                and (wr.raw_home_score + wr.raw_away_score) > 0
                then 'Finished'::text
            else 'Unplayed'::text
        end as tie_state
    from with_rounds as wr
)

select
    c.tie_id,
    c.source_event_id,
    c.tournament_slug,
    c.tournament_id,
    c.series_slug,
    c.event_name,
    c.season,
    c.gender_category,
    c.stage_idx,
    c.draw_idx,
    c.draw_id,
    c.draw_name,
    c.draw_type,
    c.match_round,
    c.match_index,
    c.is_reversed,
    c.round_code,
    case c.round_code
        when 'LEAGUE' then 'League'
        when 'GROUP' then 'Group Stage'
        when 'QUAL' then 'Qualifying'
        when 'PLAYOFF' then 'Play-off'
        when 'R128' then 'Round of 128'
        when 'R64' then 'Round of 64'
        when 'R32' then 'Round of 32'
        when 'R16' then 'Round of 16'
        when 'QF' then 'Quarterfinal'
        when 'SF' then 'Semifinal'
        when 'BRONZE' then 'Bronze Medal Match'
        when 'F' then 'Final'
        else 'Placement Match'
    end as round_name,
    case c.round_code
        when 'LEAGUE' then 'league'
        when 'GROUP' then 'group'
        when 'QUAL' then 'qualifying'
        when 'PLACEMENT' then 'placement'
        else 'knockout'
    end as round_stage,
    case c.round_code
        when 'LEAGUE' then least(10 + coalesce(c.match_round, 0), 39)
        when 'QUAL' then least(10 + coalesce(c.round_idx, 0), 19)
        when 'GROUP' then 20
        when 'R128' then 30
        when 'R64' then 40
        when 'R32' then 50
        when 'R16' then 60
        when 'QF' then 70
        when 'PLAYOFF' then 75
        when 'SF' then 80
        when 'BRONZE' then 85
        when 'F' then 90
        else 110
    end::smallint as round_order,
    c.match_date_local,
    c.start_date_local,
    c.start_date_utc,
    c.venue_name,
    c.home_competitor_id,
    hc.team_name as home_team_name,
    c.away_competitor_id,
    ac.team_name as away_team_name,
    case when c.tie_state = 'Finished' then c.raw_home_score end as home_team_score,
    case when c.tie_state = 'Finished' then c.raw_away_score end as away_team_score,
    c.raw_home_score,
    c.raw_away_score,
    c.tie_state,
    case
        when c.tie_state = 'Finished' and c.raw_home_score > c.raw_away_score
            then 'Home'::text
        when c.tie_state = 'Finished' and c.raw_away_score > c.raw_home_score
            then 'Away'::text
        when c.tie_state = 'Finished' and c.raw_home_score = c.raw_away_score
            then 'Draw'::text
        when
            c.tie_state = 'Walkover'
            and c.raw_home_score = -1
            and coalesce(c.raw_away_score, -1) >= 0
            then 'Away'::text
        when
            c.tie_state = 'Walkover'
            and c.raw_away_score = -1
            and coalesce(c.raw_home_score, -1) >= 0
            then 'Home'::text
    end as winner_side,
    c.rubber_count
from classified as c
left join team_competitors as hc
    on
        c.tournament_slug = hc.tournament_slug
        and c.home_competitor_id = hc.competitor_id
left join team_competitors as ac
    on
        c.tournament_slug = ac.tournament_slug
        and c.away_competitor_id = ac.competitor_id
