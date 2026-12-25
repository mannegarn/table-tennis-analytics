{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged All-Japan per-edition entrant players (1 row per fiscal_year:category:draw_number).
-- The archive exposes no persistent cross-year ID, birth date, or ITTF ID, so
-- each edition draw slot stays a distinct raw player_id until manually merged
-- in corrections.player_identity via make review-ui.
with appearances as (
    select
        home_player_1_id as player_id,
        rubber_id,
        fiscal_year,
        event_year,
        category,
        gender,
        p1_draw_number as draw_number,
        home_player_1_name as name_ja,
        home_player_1_affiliation_raw as affiliation_raw,
        home_player_1_club_ja as club_ja,
        home_player_1_prefecture_ja as prefecture_ja,
        match_number,
        fetched_at
    from {{ ref('stg_jtta__rubbers') }}
    where home_player_1_id is not null

    union all

    select
        away_player_1_id as player_id,
        rubber_id,
        fiscal_year,
        event_year,
        category,
        gender,
        p2_draw_number as draw_number,
        away_player_1_name as name_ja,
        away_player_1_affiliation_raw as affiliation_raw,
        away_player_1_club_ja as club_ja,
        away_player_1_prefecture_ja as prefecture_ja,
        match_number,
        fetched_at
    from {{ ref('stg_jtta__rubbers') }}
    where away_player_1_id is not null
),

conflicts as (
    select
        player_id,
        (
            count(distinct coalesce(name_ja, '')) > 1
            or count(distinct coalesce(affiliation_raw, '')) > 1
        ) as has_slot_conflict,
        count(*)::integer as appearance_count
    from appearances
    group by player_id
),

canonical_row as (
    select distinct on (player_id)
        player_id,
        fiscal_year,
        event_year,
        category,
        gender,
        draw_number,
        name_ja,
        affiliation_raw,
        club_ja,
        prefecture_ja,
        fetched_at
    from appearances
    order by
        player_id asc,
        (name_ja is not null) desc,
        (affiliation_raw is not null) desc,
        match_number desc nulls last,
        name_ja asc nulls last,
        affiliation_raw asc nulls last,
        rubber_id asc
)

select
    cr.player_id,
    cr.fiscal_year,
    cr.event_year,
    cr.category,
    cr.gender,
    cr.draw_number,
    cr.name_ja,
    cr.affiliation_raw,
    cr.club_ja,
    cr.prefecture_ja,
    c.appearance_count,
    c.has_slot_conflict,
    cr.fetched_at
from canonical_row as cr
inner join conflicts as c
    on cr.player_id = c.player_id
