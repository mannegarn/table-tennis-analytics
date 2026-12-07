{{ config(severity='warn') }}

-- Surface any intra-T.League duplicate player_ids by flagging distinct
-- same-gender canonical_tleague_player_ids that share folded sorted romanized
-- name tokens, exact Japanese name, or (dob, country_code).
with normalized as materialized (
    select
        canonical_tleague_player_id,
        full_name,
        name_ja,
        name_en,
        gender,
        dob,
        country_code,
        case
            when name_en is not null
                then {{ normalize_player_name_tokens('name_en') }}
        end as sorted_name_tokens
    from {{ ref('int_tleague_players') }}
)

select
    p1.canonical_tleague_player_id as player_1_id,
    p1.full_name as player_1_name,
    p1.name_ja as player_1_name_ja,
    p2.canonical_tleague_player_id as player_2_id,
    p2.full_name as player_2_name,
    p2.name_ja as player_2_name_ja,
    p1.gender,
    p1.dob as player_1_dob,
    p2.dob as player_2_dob,
    p1.country_code as player_1_country,
    p2.country_code as player_2_country
from normalized as p1
inner join normalized as p2
    on
        p1.canonical_tleague_player_id < p2.canonical_tleague_player_id
        and p1.gender = p2.gender
where
    (
        p1.sorted_name_tokens is not null
        and p1.sorted_name_tokens = p2.sorted_name_tokens
    )
    or (
        p1.name_ja is not null
        and p1.name_ja = p2.name_ja
    )
    or (
        p1.dob is not null
        and p1.dob = p2.dob
        and p1.country_code is not null
        and p1.country_code = p2.country_code
    )
