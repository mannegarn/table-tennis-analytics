{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A multisport senior singles match overlaps with an existing WTT, '
        'ETTU, or results_ittf match (same players, same gender, same event '
        'year, same set score within +- 1 day). Check event overlap or '
        'superseded_by in event_targets.'
    )
}}) }}

-- Assert zero duplicate senior singles matches between marts_multisport and
-- international tournament sources (wtt, ettu, results_ittf) in
-- marts.fct_senior_singles_matches (same gender_category, same unordered
-- unified player_sk pair, same event year, within +- 1 calendar day, and same
-- oriented games_won score).
with ms_matches as (
    select
        fm.match_sk,
        fm.source_event_id,
        fm.document_code,
        ev.event_year,
        fm.gender_category,
        fm.p1_player_sk,
        fm.p2_player_sk,
        least(fm.p1_player_sk, fm.p2_player_sk) as low_player_sk,
        greatest(fm.p1_player_sk, fm.p2_player_sk) as high_player_sk,
        fm.p1_player_name,
        fm.p2_player_name,
        fm.match_date_local as match_date,
        fm.games_won_p1,
        fm.games_won_p2
    from {{ ref('multisport__fct_senior_singles_matches') }} as fm
    inner join {{ ref('multisport__dim_events') }} as ev
        on fm.event_sk = ev.event_sk
    where
        fm.games_won_p1 is not null
        and fm.games_won_p2 is not null
),

other_matches as (
    select
        fm.match_sk,
        fm.source_system,
        fm.source_event_id,
        fm.document_code,
        ev.event_year,
        fm.gender_category,
        fm.p1_player_sk,
        fm.p2_player_sk,
        least(fm.p1_player_sk, fm.p2_player_sk) as low_player_sk,
        greatest(fm.p1_player_sk, fm.p2_player_sk) as high_player_sk,
        coalesce(
            fm.start_date_local::date,
            (fm.start_date_utc at time zone 'UTC')::date
        ) as match_date,
        fm.games_won_p1,
        fm.games_won_p2
    from {{ ref('fct_senior_singles_matches') }} as fm
    inner join {{ ref('dim_events') }} as ev
        on fm.event_sk = ev.event_sk
    where
        fm.source_system in ('wtt', 'ettu', 'results_ittf')
        and fm.games_won_p1 is not null
        and fm.games_won_p2 is not null
)

select
    m.source_event_id as multisport_event_id,
    m.document_code as multisport_document_code,
    m.match_date as multisport_match_date,
    m.p1_player_name,
    m.p2_player_name,
    m.games_won_p1 as multisport_games_p1,
    m.games_won_p2 as multisport_games_p2,
    o.source_system as other_source_system,
    o.source_event_id as other_event_id,
    o.document_code as other_document_code,
    o.match_date as other_match_date
from ms_matches as m
inner join other_matches as o
    on
        m.gender_category = o.gender_category
        and m.event_year = o.event_year
        and m.low_player_sk = o.low_player_sk
        and m.high_player_sk = o.high_player_sk
        and abs(m.match_date - o.match_date) <= 1
        and (
            (
                m.p1_player_sk = o.p1_player_sk
                and m.games_won_p1 = o.games_won_p1
                and m.games_won_p2 = o.games_won_p2
            )
            or (
                m.p1_player_sk = o.p2_player_sk
                and m.games_won_p1 = o.games_won_p2
                and m.games_won_p2 = o.games_won_p1
            )
        )
