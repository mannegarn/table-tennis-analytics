{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A played UTT rubber violated the fixed slot order (M1/M4 men singles, M2/M5 women singles with <=1 player per side, M3 mixed doubles with 2v2 players). Check upstream UTT rubber layout before updating slot inference.',
}}) }}

-- Hard-fail if any played UTT rubber breaks the fixed UTT rulebook slot
-- order: M3 must have 2v2 players when played, M1/M2/M4/M5 must have <=1
-- player per side (allowing a missing-player rubber like S7 TIE 4 M1 while
-- catching any doubles shifted into a singles slot), and no played rubber
-- may sit outside slots 1..5.
select
    rubber_id,
    tie_id,
    source_event_id,
    match_date_local as match_date,
    rubber_number,
    discipline,
    gender_category,
    home_player_count,
    away_player_count,
    games_count,
    case
        when rubber_number not in (1, 2, 3, 4, 5)
            then 'unexpected_rubber_slot'::text
        when rubber_number = 3 and (home_player_count <> 2 or away_player_count <> 2)
            then 'mixed_doubles_slot_player_count'::text
        when
            rubber_number in (1, 2, 4, 5)
            and (home_player_count > 1 or away_player_count > 1)
            then 'singles_slot_multiple_players'::text
    end as violation
from {{ ref('stg_utt__rubbers') }}
where
    (games_count > 0 or game_state = 'Finished')
    and (
        rubber_number not in (1, 2, 3, 4, 5)
        or (
            rubber_number = 3
            and (home_player_count <> 2 or away_player_count <> 2)
        )
        or (
            rubber_number in (1, 2, 4, 5)
            and (home_player_count > 1 or away_player_count > 1)
        )
    )
