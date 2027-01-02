{{ config(
    alias='dim_players',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Major League Table Tennis (MLTT) players dimension (1 row per compiled
-- canonical MLTT player), keyed on unified player_sk from
-- intermediate.int_player_identity (WTT ittf|<id> when matched, or anchor
-- source_player_sk otherwise). WTT names, countries, and organizations
-- strictly win when matched; applies anchor-keyed and self-keyed rows from
-- staging_corrections.player_profile_overrides ahead of upstream playing hand.
-- Keeps head_shot NULL (never redistribute web.mltt.com avatars) while
-- preserving MLTT spindex_id, citizenship, residence, rating, team, and season
-- history on the source mart.
select
    i.player_sk,
    i.source_player_sk,
    p.canonical_mltt_player_id,
    i.ittf_id,
    coalesce(i.wtt_player_name, i.anchor_full_name, p.full_name) as player_name,
    null::text as player_given_name,
    null::text as player_family_name,
    coalesce(
        nullif(btrim(o_anchor.country_code), ''),
        nullif(btrim(o_self.country_code), ''),
        i.wtt_country_code,
        i.anchor_country_code_ioc,
        i.source_country_code_ioc
    ) as country_code,
    null::text as country_name,
    coalesce(
        nullif(btrim(o_anchor.country_code), ''),
        nullif(btrim(o_self.country_code), ''),
        i.wtt_organization_code,
        i.anchor_country_code_ioc,
        i.source_country_code_ioc
    ) as organization_code,
    null::text as organization_name,
    coalesce(i.wtt_dob, o_anchor.dob, o_self.dob) as dob,
    p.gender,
    coalesce(
        nullif(btrim(o_anchor.hand), ''),
        nullif(btrim(o_self.hand), ''),
        p.hand
    ) as hand,
    coalesce(nullif(btrim(o_anchor.grip), ''), nullif(btrim(o_self.grip), '')) as grip,
    coalesce(nullif(btrim(o_anchor.style), ''), nullif(btrim(o_self.style), '')) as style,
    null::text as head_shot,
    i.is_wtt_matched as has_wtt_profile,
    i.match_method,
    p.spindex_id,
    p.citizenship,
    p.residence,
    p.us_eligible,
    p.latest_mltt_rating,
    p.latest_team_id,
    p.latest_team_name,
    p.latest_team_region,
    p.first_season_number,
    p.latest_season_number,
    p.latest_match_date,
    p.season_count,
    p.singles_rubbers_played,
    p.doubles_rubbers_played,
    p.source_id_count
from {{ ref('int_mltt_players') }} as p
inner join {{ ref('int_player_identity') }} as i
    on
        i.source_system = 'mltt'
        and p.canonical_mltt_player_id = i.canonical_source_player_id
left join {{ ref('player_profile_overrides') }} as o_anchor
    on
        nullif(btrim(o_anchor.ittf_id), '') is null
        and lower(nullif(btrim(o_anchor.source_system), '')) = i.anchor_source_system
        and nullif(btrim(o_anchor.source_player_id), '') = i.anchor_source_player_id
left join {{ ref('player_profile_overrides') }} as o_self
    on
        i.is_cross_league_linked
        and nullif(btrim(o_self.ittf_id), '') is null
        and lower(nullif(btrim(o_self.source_system), '')) = 'mltt'
        and nullif(btrim(o_self.source_player_id), '') = p.canonical_mltt_player_id
