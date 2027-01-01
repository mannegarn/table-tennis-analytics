-- File role:
--   Unified master players dimension (`marts.dim_players`, 1 deduplicated row
--   per active `player_sk` across WTT and all 19 domestic/continental sources).
--
-- Inputs:
--   - `wtt__dim_players`, `int_wtt_player_catalog`, `wtt_player_alias_overrides`
--   - `<source>__dim_players` for every source in `player_identity_sources()`
--
-- Why a tall prioritized `UNION ALL` + `array_agg` instead of 21 `LEFT JOIN`s:
--   - A 21-table wide `LEFT JOIN` forces Postgres to plan a deep join tree and
--     requires repeating 21-argument `COALESCE(...)` lists across 19 columns.
--   - Stacking all sources into `prioritized_profiles` with an explicit
--     `source_priority` (`0..N`) and taking `(array_agg(col order by
--     source_priority asc) filter (where col is not null))[1]` runs as a single
--     grouped aggregation on `player_sk` and picks up new leagues automatically.
--
-- Attribute priority order:
--   0. Canonical WTT catalog profile (`int_wtt_player_catalog`, scoped to
--      active `all_keys` so unplayed 57k directory rows stay out of the mart).
--   1. Active aliased WTT ITTF IDs (`wtt_player_alias_overrides`), backfilling
--      NULL bio/photo fields without overriding canonical `ittf_id` or name.
--   2..N. Domestic / continental sources in `player_identity_sources()` order,
--      backfilling remaining NULL fields and attaching height, weight, sponsor,
--      German club, and QTTR attributes.
{%- set domestic_sources = player_identity_sources() %}
{%- set excluded_sources = mart_match_exclusion_sources() %}
{%- set alias_text_cols = [
    'player_given_name',
    'player_family_name',
    'country_code',
    'country_name',
    'organization_code',
    'organization_name',
    'hand',
    'grip',
    'style',
    'head_shot',
] %}
{%- set coalesce_cols = [
    'ittf_id',
    'player_name',
    'player_given_name',
    'player_family_name',
    'country_code',
    'country_name',
    'organization_code',
    'organization_name',
    'dob',
    'gender',
    'hand',
    'grip',
    'style',
    'head_shot',
    'height_cm',
    'weight_kg',
    'equipment_sponsor',
    'ttbl_team_name',
    'ttbl_qttr_value',
] %}

-- Active `player_sk` spine: played WTT players (excluding merged alias IDs)
-- unioned with active non-excluded players from every domestic/continental mart.
with all_keys as (
    select w.player_sk
    from {{ ref('wtt__dim_players') }} as w
    left join {{ ref('wtt_player_alias_overrides') }} as wa
        on w.ittf_id = wa.alias_ittf_id::text
    where wa.alias_ittf_id is null
    {% for src in domestic_sources %}
        union
        select player_sk
        from {{ ref(src ~ '__dim_players') }}
        {% if src in excluded_sources %}
            where not is_mart_excluded
        {% endif %}
    {% endfor %}
),

-- Lookup tables filling full country/organization names when a league-only
-- player carries a 3-letter IOC code without the spelled-out country name.
country_lookup as (
    select
        country_code,
        max(country_name) as country_name
    from {{ ref('int_wtt_player_catalog') }}
    where
        country_code is not null
        and country_name is not null
    group by country_code
),

org_lookup as (
    select
        organization_code,
        max(organization_name) as organization_name
    from {{ ref('int_wtt_player_catalog') }}
    where
        organization_code is not null
        and organization_name is not null
    group by organization_code
),

-- Backfill NULL WTT/ITTF profile fields on a canonical player from any of their
-- active aliased ITTF IDs (e.g. photo on one ID, hand/grip/style on the other).
wtt_alias_profiles as (
    select
        {{ player_sk('wa.canonical_ittf_id') }} as player_sk,
        {% for col in alias_text_cols %}
            (
                array_agg(
                    a.{{ col }}
                    order by a.in_wtt_dim_players desc, a.ittf_id asc
                ) filter (where nullif(btrim(a.{{ col }}), '') is not null)
            )[1] as {{ col }},
        {% endfor %}
        (
            array_agg(
                a.dob
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where a.dob is not null)
        )[1] as dob,
        (
            array_agg(
                a.gender
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where a.gender in ('M', 'F'))
        )[1] as gender,
        bool_or(a.has_wtt_profile) as has_wtt_profile
    from {{ ref('wtt_player_alias_overrides') }} as wa
    inner join {{ ref('int_wtt_player_catalog') }} as a
        on wa.alias_ittf_id::text = a.ittf_id
    group by wa.canonical_ittf_id
),

-- Stack all candidate profile rows per `player_sk` with explicit priority rank.
prioritized_profiles as (
    select
        k.player_sk,
        0::smallint as source_priority,
        w.ittf_id,
        w.player_name,
        w.player_given_name,
        w.player_family_name,
        w.country_code,
        w.country_name,
        w.organization_code,
        w.organization_name,
        w.dob,
        w.gender,
        w.hand,
        w.grip,
        w.style,
        w.head_shot,
        coalesce(w.has_wtt_profile, false) as has_wtt_profile,
        null::integer as height_cm,
        null::integer as weight_kg,
        null::text as equipment_sponsor,
        null::text as ttbl_team_name,
        null::integer as ttbl_qttr_value
    from all_keys as k
    left join {{ ref('int_wtt_player_catalog') }} as w
        on k.player_sk = w.player_sk

    union all

    select
        wa.player_sk,
        1::smallint as source_priority,
        null::text as ittf_id,
        null::text as player_name,
        wa.player_given_name,
        wa.player_family_name,
        wa.country_code,
        wa.country_name,
        wa.organization_code,
        wa.organization_name,
        wa.dob,
        wa.gender,
        wa.hand,
        wa.grip,
        wa.style,
        wa.head_shot,
        coalesce(wa.has_wtt_profile, false) as has_wtt_profile,
        null::integer as height_cm,
        null::integer as weight_kg,
        null::text as equipment_sponsor,
        null::text as ttbl_team_name,
        null::integer as ttbl_qttr_value
    from all_keys as k
    inner join wtt_alias_profiles as wa
        on k.player_sk = wa.player_sk

    {% for src in domestic_sources %}
        {%- set priority = loop.index + 1 %}
        {%- set has_height = src in ['ttbl', 'tleague', 'china', 'korea'] %}
        {%- set has_qttr = src in ['ttbl', 'ttbl_damen', 'germany_dm'] %}
        {%- set team_expr = (
            'latest_team_name' if src in ['ttbl', 'ttbl_damen']
            else ('latest_club' if src == 'germany_dm' else 'null::text')
        ) %}
        union all

        select
            player_sk,
            {{ priority }}::smallint as source_priority,
            ittf_id,
            player_name,
            player_given_name,
            player_family_name,
            country_code,
            country_name,
            organization_code,
            organization_name,
            dob,
            gender,
            hand,
            grip,
            style,
            head_shot,
            false as has_wtt_profile,
            {{ 'height_cm::integer' if has_height else 'null::integer' }} as height_cm,
            {{ 'weight_kg::integer' if src == 'ttbl' else 'null::integer' }} as weight_kg,
            {{ 'latest_outfitter_company' if src == 'ttbl' else 'null::text' }}
                as equipment_sponsor,
            {{ team_expr }} as ttbl_team_name,
            {{ 'latest_qttr_value::integer' if has_qttr else 'null::integer' }}
                as ttbl_qttr_value
        from {{ ref(src ~ '__dim_players') }}
        {% if src in excluded_sources %}
            where not is_mart_excluded
        {% endif %}
    {% endfor %}
),

-- Pick the highest-priority non-null value for each attribute per `player_sk`.
merged as (
    select
        player_sk,
        {% for col in coalesce_cols %}
            (
                array_agg({{ col }} order by source_priority asc)
                filter (where {{ col }} is not null)
            )[1] as {{ col }},
        {% endfor %}
        bool_or(has_wtt_profile) as has_wtt_profile
    from prioritized_profiles
    group by player_sk
)

select
    m.player_sk,
    m.ittf_id,
    m.player_name,
    m.player_given_name,
    m.player_family_name,
    m.country_code,
    coalesce(m.country_name, cl.country_name) as country_name,
    m.organization_code,
    coalesce(m.organization_name, ol.organization_name) as organization_name,
    m.dob,
    m.gender,
    m.hand,
    m.grip,
    m.style,
    m.head_shot,
    m.has_wtt_profile,
    m.height_cm,
    m.weight_kg,
    m.equipment_sponsor,
    m.ttbl_team_name,
    m.ttbl_qttr_value
from merged as m
left join country_lookup as cl
    on m.country_code = cl.country_code
left join org_lookup as ol
    on m.organization_code = ol.organization_code
