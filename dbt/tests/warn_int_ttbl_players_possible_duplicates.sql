{{ config(severity='warn') }}

-- Surface any new intra-TTBL duplicate permanent_player_ids introduced in future
-- seasons by flagging distinct canonical_ttbl_player_ids that share either the
-- same sorted lowercase name tokens or the same (dob, nationality).
with normalized as (
    select
        canonical_ttbl_player_id,
        full_name,
        dob,
        nationality,
        (
            select string_agg(tok, ' ' order by tok asc)
            from unnest(
                regexp_split_to_array(lower(btrim(full_name)), '\s+')
            ) as tok
        ) as sorted_name_tokens
    from {{ ref('int_ttbl_players') }}
)

select
    p1.canonical_ttbl_player_id as player_1_id,
    p1.full_name as player_1_name,
    p2.canonical_ttbl_player_id as player_2_id,
    p2.full_name as player_2_name,
    p1.dob as player_1_dob,
    p2.dob as player_2_dob,
    p1.nationality as player_1_nationality,
    p2.nationality as player_2_nationality
from normalized as p1
inner join normalized as p2
    on p1.canonical_ttbl_player_id < p2.canonical_ttbl_player_id
where
    p1.sorted_name_tokens = p2.sorted_name_tokens
    or (
        p1.dob is not null
        and p1.dob = p2.dob
        and p1.nationality = p2.nationality
    )
