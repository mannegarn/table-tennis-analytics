{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Flatten TTBL per-season player profiles from ingest_ttbl.players_raw.
-- Keyed by raw league_player_id so 100% of match appearances resolve cleanly,
-- while exposing resolved_league_player_id and cross-season permanent_player_id.
with unpacked as (
    select
        r.league_player_id,
        r.season,
        r.fetched_at,
        coalesce(nullif(btrim(pl.league), ''), 'Bundesliga') as league,
        nullif(btrim(pl.id), '') as resolved_league_player_id,
        coalesce(
            nullif(btrim(sp.id), ''),
            nullif(btrim(pl."seasonPlayerId"), '')
        ) as season_player_id,
        nullif(btrim(sp."playerId"), '') as permanent_player_id,
        nullif(btrim(sp."firstName"), '') as first_name,
        nullif(btrim(sp."lastName"), '') as last_name,
        sp.birthday as birthday_unix_seconds,
        nullif(btrim(sp.nationality), '') as nationality,
        nullif(btrim(sp."nationalitySecondary"), '') as nationality_secondary,
        nullif(btrim(sp.hand), '') as hand_raw,
        nullif(btrim(sp."racketPosture"), '') as grip_raw,
        nullif(btrim(sp.role), '') as role,
        sp.height as height_raw,
        sp.weight as weight_raw,
        sp."qttrValue" as qttr_raw,
        sp."worldRank" as world_rank_raw,
        nullif(btrim(sp."wttId"), '') as wtt_id,
        nullif(btrim(pl."leagueTeamId"), '') as league_team_id,
        coalesce(
            nullif(btrim(sp."seasonTeamId"), ''),
            nullif(btrim(st.id), '')
        ) as season_team_id,
        nullif(btrim(st."teamId"), '') as permanent_team_id,
        nullif(btrim(st.name), '') as team_name,
        coalesce(
            nullif(btrim(sp."outfitterId"), ''),
            nullif(btrim(o.id), '')
        ) as outfitter_id,
        nullif(nullif(btrim(o.company), ''), '-') as outfitter_company,
        nullif(nullif(btrim(o.website), ''), '-') as outfitter_website,
        nullif(nullif(btrim(sp."outfitterLink"), ''), '-') as outfitter_link,
        pl.rank as season_rank,
        pl."gameWins" as game_wins,
        pl."gameLosses" as game_losses,
        pl."gameDifference" as game_difference,
        pl."setWins" as set_wins,
        pl."setLosses" as set_losses,
        pl."ballWins" as ball_wins,
        pl."ballLosses" as ball_losses,
        nullif(btrim(sp."imageUrl"), '') as image_url,
        nullif(btrim(sp."actionImageUrl"), '') as action_image_url,
        nullif(btrim(sp."cardImageUrl"), '') as card_image_url,
        nullif(btrim(sp."instagramLink"), '') as instagram_link,
        nullif(btrim(sp."youtubeLink"), '') as youtube_link,
        nullif(btrim(sp."websiteLink"), '') as website_link
    from {{ source('ttbl', 'players_raw') }} as r
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(r.payload -> 'pageProps' -> 'player') = 'object'
                    then r.payload -> 'pageProps' -> 'player'
                else '{}'::jsonb
            end
        )
            as pl (
                id text,
                league text,
                "seasonPlayerId" text,
                "leagueTeamId" text,
                rank integer,
                "gameWins" integer,
                "gameLosses" integer,
                "gameDifference" integer,
                "setWins" integer,
                "setLosses" integer,
                "ballWins" integer,
                "ballLosses" integer,
                "seasonPlayer" jsonb
            )
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(pl."seasonPlayer") = 'object' then pl."seasonPlayer"
                else '{}'::jsonb
            end
        )
            as sp (
                id text,
                "playerId" text,
                "firstName" text,
                "lastName" text,
                birthday bigint,
                nationality text,
                "nationalitySecondary" text,
                hand text,
                "racketPosture" text,
                role text,
                height integer,
                weight integer,
                "qttrValue" integer,
                "worldRank" integer,
                "wttId" text,
                "seasonTeamId" text,
                "seasonTeam" jsonb,
                "outfitterId" text,
                outfitter jsonb,
                "outfitterLink" text,
                "imageUrl" text,
                "actionImageUrl" text,
                "cardImageUrl" text,
                "instagramLink" text,
                "youtubeLink" text,
                "websiteLink" text
            )
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(sp."seasonTeam") = 'object' then sp."seasonTeam"
                else '{}'::jsonb
            end
        )
            as st (
                id text,
                "teamId" text,
                name text
            )
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(sp.outfitter) = 'object' then sp.outfitter
                else '{}'::jsonb
            end
        ) as o (
            id text,
            company text,
            website text
        )
)

select
    u.league_player_id,
    u.league,
    u.resolved_league_player_id,
    (u.league_player_id <> u.resolved_league_player_id) as is_redirected_profile,
    u.season_player_id,
    u.permanent_player_id,
    u.season,
    u.first_name,
    u.last_name,
    nullif(
        btrim(coalesce(u.first_name, '') || ' ' || coalesce(u.last_name, '')),
        ''
    ) as full_name,
    case
        when u.birthday_unix_seconds is not null
            then (to_timestamp(u.birthday_unix_seconds) at time zone 'UTC')::date
    end as dob,
    u.nationality,
    u.nationality_secondary,
    case
        when u.hand_raw in ('Right', 'Left') then u.hand_raw
    end as hand,
    case
        when u.grip_raw = 'Penholder' then 'Penhold'
        when u.grip_raw = 'Shakehand' then 'Shakehand'
    end as grip,
    u.role,
    case when u.height_raw > 0 then u.height_raw end as height_cm,
    case when u.weight_raw > 0 then u.weight_raw end as weight_kg,
    case when u.qttr_raw > 0 then u.qttr_raw end as qttr_value,
    case when u.world_rank_raw > 0 then u.world_rank_raw end as world_rank,
    u.wtt_id,
    u.league_team_id,
    u.season_team_id,
    u.permanent_team_id,
    u.team_name,
    u.outfitter_id,
    u.outfitter_company,
    u.outfitter_website,
    u.outfitter_link,
    u.season_rank,
    u.game_wins,
    u.game_losses,
    u.game_difference,
    u.set_wins,
    u.set_losses,
    u.ball_wins,
    u.ball_losses,
    u.image_url,
    u.action_image_url,
    u.card_image_url,
    u.instagram_link,
    u.youtube_link,
    u.website_link,
    u.fetched_at
from unpacked as u
