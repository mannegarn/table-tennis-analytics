{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Extract TTBL clubs and their season team records from gamedays_raw
-- (pageProps.tableTeams for Bundesliga, pageProps.teams for Pokal).
-- Deduplicates across gamedays per season, preferring Bundesliga rows and non-empty adressPlace.
with gameday_teams as (
    select
        g.competition,
        g.season,
        g.gameday_index,
        g.fetched_at,
        nullif(btrim(tt.id), '') as league_team_id,
        coalesce(
            nullif(btrim(tt."seasonTeamId"), ''),
            nullif(btrim(st.id), '')
        ) as season_team_id,
        nullif(btrim(st."teamId"), '') as permanent_team_id,
        nullif(btrim(st.name), '') as team_name,
        nullif(btrim(st.shortname), '') as team_short_name,
        nullif(btrim(st."adressPlace"), '') as adress_place,
        nullif(btrim(st.place), '') as place_raw,
        nullif(btrim(st."zipCode"), '') as postal_code,
        nullif(btrim(st.adress), '') as address,
        nullif(btrim(st."venueId"), '') as venue_id,
        st."foundingYear" as founding_year,
        st."playingSince" as playing_since,
        nullif(btrim(st."logoPngUrl"), '') as logo_png_url,
        nullif(btrim(st."websiteLink"), '') as website_link,
        nullif(btrim(st."outfitterId"), '') as outfitter_id,
        nullif(nullif(btrim(st."outfitterLink"), ''), '-') as outfitter_link,
        nullif(btrim(st."outfitterTwoId"), '') as outfitter_two_id,
        nullif(nullif(btrim(st."outfitterTwoLink"), ''), '-') as outfitter_two_link
    from {{ source('ttbl', 'gamedays_raw') }} as g
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(g.payload -> 'pageProps' -> 'tableTeams') = 'array'
                    then g.payload -> 'pageProps' -> 'tableTeams'
                else '[]'::jsonb
            end
            || case
                when jsonb_typeof(g.payload -> 'pageProps' -> 'teams') = 'array'
                    then g.payload -> 'pageProps' -> 'teams'
                else '[]'::jsonb
            end
        ) as t (value)
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(t.value) = 'object' then t.value
                else '{}'::jsonb
            end
        )
            as tt (
                id text,
                "seasonTeamId" text,
                "seasonTeam" jsonb
            )
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(tt."seasonTeam") = 'object' then tt."seasonTeam"
                else '{}'::jsonb
            end
        )
            as st (
                id text,
                "teamId" text,
                name text,
                shortname text,
                place text,
                "adressPlace" text,
                adress text,
                "zipCode" text,
                "venueId" text,
                "foundingYear" integer,
                "playingSince" integer,
                "logoPngUrl" text,
                "websiteLink" text,
                "outfitterId" text,
                "outfitterLink" text,
                "outfitterTwoId" text,
                "outfitterTwoLink" text
            )
    where
        jsonb_typeof(t.value) = 'object'
        and nullif(btrim(tt.id), '') is not null
)

select distinct on (gt.league_team_id)
    gt.league_team_id,
    gt.season,
    gt.season_team_id,
    gt.permanent_team_id,
    gt.team_name,
    gt.team_short_name,
    coalesce(
        gt.adress_place,
        nullif(btrim(regexp_replace(coalesce(gt.place_raw, ''), '^TTC\s+', '')), '')
    ) as city,
    gt.postal_code,
    gt.address,
    gt.venue_id,
    gt.founding_year,
    gt.playing_since,
    gt.logo_png_url,
    gt.website_link,
    gt.outfitter_id,
    gt.outfitter_link,
    gt.outfitter_two_id,
    gt.outfitter_two_link
from gameday_teams as gt
order by
    gt.league_team_id asc,
    (gt.competition = 'bundesliga') desc,
    (gt.adress_place is null) asc,
    gt.gameday_index desc,
    gt.fetched_at desc
