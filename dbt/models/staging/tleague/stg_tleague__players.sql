{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack T.League player profile payloads from players_raw (excluding
-- received_count = 0 not_found sentinels), mapping nationality_ja to IOC
-- country codes and play_style_ja to hand/grip/style.
with profiles as (
    select
        p.player_id,
        p.season,
        p.season_start_year::smallint as season_start_year,
        nullif(btrim(p.payload ->> 'profile_source_season'), '') as profile_source_season,
        case
            when (p.payload ->> 'profile_source_season_start_year') ~ '^[0-9]+$'
                then (p.payload ->> 'profile_source_season_start_year')::smallint
        end as profile_source_season_start_year,
        nullif(btrim(p.payload ->> 'name_ja'), '') as name_ja,
        nullif(btrim(p.payload ->> 'name_en'), '') as name_en,
        nullif(btrim(p.payload ->> 'back_name'), '') as back_name,
        nullif(btrim(p.payload ->> 'jersey_number'), '') as jersey_number,
        nullif(btrim(p.payload ->> 'team_slug'), '') as team_slug,
        nullif(btrim(p.payload ->> 'team_name_ja'), '') as team_name_ja,
        nullif(btrim(p.payload ->> 'dob'), '')::date as dob,
        case
            when (p.payload ->> 'height_cm') ~ '^[1-9][0-9]*$'
                then (p.payload ->> 'height_cm')::smallint
        end as height_cm,
        nullif(btrim(p.payload ->> 'nationality_ja'), '') as nationality_ja,
        nullif(btrim(p.payload ->> 'birthplace_ja'), '') as birthplace_ja,
        nullif(btrim(p.payload ->> 'play_style_ja'), '') as play_style_ja,
        case
            when (p.payload ->> 'world_ranking') ~ '^[1-9][0-9]*$'
                then (p.payload ->> 'world_ranking')::integer
        end as world_ranking,
        case
            when (p.payload ->> 'best_world_ranking') ~ '^[1-9][0-9]*$'
                then (p.payload ->> 'best_world_ranking')::integer
        end as best_world_ranking,
        nullif(btrim(p.payload ->> 'head_shot_url'), '') as head_shot_url,
        p.fetched_at
    from {{ source('tleague', 'players_raw') }} as p
    where p.received_count > 0
)

select
    pr.player_id,
    pr.season,
    pr.season_start_year,
    pr.profile_source_season,
    pr.profile_source_season_start_year,
    pr.name_ja,
    pr.name_en,
    pr.back_name,
    pr.jersey_number,
    pr.team_slug,
    pr.team_name_ja,
    pr.dob,
    pr.height_cm,
    pr.nationality_ja,
    case pr.nationality_ja
        when '日本' then 'JPN'
        when '韓国' then 'KOR'
        when '中国' then 'CHN'
        when 'チャイニーズタイペイ' then 'TPE'
        when 'ドイツ' then 'GER'
        when '中国香港' then 'HKG'
        when 'シンガポール' then 'SGP'
        when 'ルーマニア' then 'ROU'
        when 'プエルトリコ' then 'PUR'
        when 'マカオ' then 'MAC'
        when 'イングランド' then 'ENG'
        when 'ブラジル' then 'BRA'
        when 'ロシア' then 'RUS'
    end as country_code,
    pr.birthplace_ja,
    pr.play_style_ja,
    case
        when pr.play_style_ja like '右%' then 'Right'
        when pr.play_style_ja like '左%' then 'Left'
    end as hand,
    case
        when pr.play_style_ja like '%シェーク%' then 'Shakehand'
        when pr.play_style_ja like '%ペン%' then 'Penhold'
    end as grip,
    case
        when
            pr.play_style_ja like '%ドライブ%'
            or pr.play_style_ja like '%速攻%'
            or pr.play_style_ja like '%異質攻撃%'
            then 'Attacker'
        when
            pr.play_style_ja like '%カット%'
            or pr.play_style_ja like '%粒高攻守%'
            then 'Defender'
    end as style,
    pr.world_ranking,
    pr.best_world_ranking,
    pr.head_shot_url,
    pr.fetched_at
from profiles as pr
