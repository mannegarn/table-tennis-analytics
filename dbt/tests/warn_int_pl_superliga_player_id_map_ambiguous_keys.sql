{{ config(severity='warn') }}

-- Surface any (gender, folded sorted name tokens, country_code, birth_year)
-- key in stg_pl_superliga__players that has > 1 unresolved raw PZTS player_id
-- in the same season (which blocks guarded cross-season stitching in
-- int_pl_superliga_player_id_map and requires manual review in
-- corrections.player_identity or dismissal in review_dismissals).
with split_dismissals as (
    select distinct nullif(btrim(item_key), '') as player_id
    from {{ ref('review_dismissals') }}
    where
        check_name = 'pl_superliga_auto_stitch_split'
        and source_system = 'pl_superliga'
        and nullif(btrim(item_key), '') is not null
),

player_keys as (
    select
        p.player_id,
        coalesce(m.canonical_pl_superliga_player_id, p.player_id) as canonical_player_id,
        p.season,
        p.player_name,
        p.team_name,
        case p.gender
            when 'men' then 'M'
            when 'women' then 'F'
        end as gender,
        case
            when nullif(btrim(p.player_name), '') is not null
                then nullif({{ normalize_player_name_tokens('p.player_name') }}, '')
        end as sorted_tokens,
        nullif(btrim(p.country_code), '') as country_code,
        p.birth_year,
        (sd.player_id is not null) as is_split_dismissed
    from {{ ref('stg_pl_superliga__players') }} as p
    left join {{ ref('int_pl_superliga_player_id_map') }} as m
        on p.player_id = m.player_id
    left join split_dismissals as sd
        on p.player_id = sd.player_id
),

unresolved_pairs as (
    select
        a.gender,
        a.sorted_tokens,
        a.country_code,
        a.birth_year,
        a.season
    from player_keys as a
    inner join player_keys as b
        on
            a.gender = b.gender
            and a.sorted_tokens = b.sorted_tokens
            and a.country_code = b.country_code
            and a.birth_year = b.birth_year
            and a.season = b.season
            and a.player_id < b.player_id
    where
        a.gender is not null
        and a.sorted_tokens is not null
        and a.country_code is not null
        and a.birth_year is not null
        and a.season is not null
        and a.canonical_player_id <> b.canonical_player_id
        and not (a.is_split_dismissed and b.is_split_dismissed)
        and not exists (
            select 1
            from {{ ref('review_dismissals') }} as d
            where
                d.check_name = 'players_possible_duplicates'
                and d.source_system = 'pl_superliga'
                and d.item_key in (
                    a.player_id || '|' || b.player_id,
                    b.player_id || '|' || a.player_id,
                    a.canonical_player_id || '|' || b.canonical_player_id,
                    b.canonical_player_id || '|' || a.canonical_player_id
                )
        )
    group by
        a.gender,
        a.sorted_tokens,
        a.country_code,
        a.birth_year,
        a.season
),

ambiguous_keys as (
    select
        pk.gender,
        pk.sorted_tokens,
        pk.country_code,
        pk.birth_year,
        pk.season,
        count(*) as same_season_id_count
    from player_keys as pk
    inner join unresolved_pairs as up
        on
            pk.gender = up.gender
            and pk.sorted_tokens = up.sorted_tokens
            and pk.country_code = up.country_code
            and pk.birth_year = up.birth_year
            and pk.season = up.season
    group by
        pk.gender,
        pk.sorted_tokens,
        pk.country_code,
        pk.birth_year,
        pk.season
)

select
    pk.player_id,
    pk.season,
    pk.gender,
    pk.player_name,
    pk.country_code,
    pk.birth_year,
    pk.team_name,
    ak.same_season_id_count
from player_keys as pk
inner join ambiguous_keys as ak
    on
        pk.gender = ak.gender
        and pk.sorted_tokens = ak.sorted_tokens
        and pk.country_code = ak.country_code
        and pk.birth_year = ak.birth_year
        and pk.season = ak.season
order by
    pk.season desc,
    pk.player_name asc,
    pk.player_id asc
