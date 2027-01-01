{{ config(meta={'review_ui_fix': {
    'kind': 'correction',
    'table': 'player_identity',
    'hint': (
        'A saved player link breaks a rule (unknown ID, wrong direction, a '
        'chain, or different genders). Find it by the IDs in the rows, then '
        'edit or undo it.'
    )
}}) }}

-- File role:
--   Hard dbt data test validating every active row in
--   staging_corrections.player_identity_overrides (manual WTT/ITTF links,
--   WTT 'NONE' blocks, cross-league anchor links, cross-league 'NONE'/'NONE'
--   blocks, and intra-source duplicate merges). Any returned row fails the
--   build with a named violation code.
--
-- Inputs:
--   - player_identity_sources() & player_identity_source_ranks() from
--     dbt/macros/player_identity.sql (single source of truth for all 19
--     domestic and continental sources and their anchor priority order).
--   - staging_corrections.player_identity_overrides (active manual rules).
--   - stg_<source>__players (plus int_tleague_player_id_map & stg_tleague__*)
--     for raw player IDs and genders used by intra-source merges.
--   - int_<source>_players for compiled canonical IDs and genders used by
--     cross-league and WTT overrides.
--   - int_wtt_player_catalog for WTT target gender verification.
--   - int_pl_superliga_player_id_map for Polish cross-season stitching guards.
--
-- Key invariants enforced:
--   1. Canonical lowercase source names and unique (source_system, source_id).
--   2. Mutually exclusive target columns (either target_ittf_id OR
--      target_source_system + target_source_player_id, except dual 'NONE'
--      blocks).
--   3. Intra-source merges point between two distinct known raw IDs in the
--      same source, with no A -> B -> C redirect chains and no gender mismatch.
--   4. Cross-league links point strictly upward to a higher-priority source
--      (target priority < source priority) on canonical IDs, with no chains
--      and matching non-null genders.
--   5. WTT links sit on canonical source IDs with matching gender. Unfetched
--      numeric target_ittf_id values warn in
--      warn_int_player_overrides_unfetched_ittf_ids instead of failing here.
{%- set identity_sources = player_identity_sources() %}
{%- set raw_id_columns = {
    'ttbl': 'permanent_player_id',
    'ttbl_damen': 'person_id',
    'china': 'source_player_id',
    'sweden': 'source_player_id',
} %}
{%- set raw_gender_exprs = {
    'ttbl': "'M'::text",
    'ttbl_damen': "'F'::text",
    'pl_superliga': "case gender when 'men' then 'M' when 'women' then 'F' end",
} %}
{%- set distinct_raw_sources = ['ttbl', 'ttbl_damen'] %}

with source_ranks as (
    {{ player_identity_source_ranks() }}
),

overrides as (
    select
        source_system as raw_source_system,
        nullif(btrim(source_system), '') as source_system,
        nullif(btrim(source_player_id), '') as source_id,
        target_ittf_id as raw_target_ittf_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id,
        (upper(coalesce(btrim(target_ittf_id), '')) = 'NONE') as is_wtt_none_block,
        target_source_system as raw_target_source_system,
        nullif(btrim(target_source_system), '') as target_source_system,
        target_source_player_id as raw_target_source_id,
        nullif(btrim(target_source_player_id), '') as target_source_id,
        (
            upper(coalesce(btrim(target_source_system), '')) = 'NONE'
            or upper(coalesce(btrim(target_source_player_id), '')) = 'NONE'
        ) as is_cross_league_none_block
    from {{ ref('player_identity_overrides') }}
),

-- T.League raw player rows do not carry a direct gender column, and some
-- single-season players appear only in rubbers without a bio page. Derive each
-- raw T.League ID's gender from team rosters and rubber appearances.
tleague_raw_gender_rows as (
    select
        p.player_id,
        t.gender
    from {{ ref('stg_tleague__players') }} as p
    inner join {{ ref('stg_tleague__teams') }} as t
        on p.team_slug = t.team_slug
    where t.gender is not null

    union

    select
        home_player_1_id as player_id,
        gender
    from {{ ref('stg_tleague__rubbers') }}
    where
        home_player_1_id is not null
        and gender is not null

    union

    select
        home_player_2_id as player_id,
        gender
    from {{ ref('stg_tleague__rubbers') }}
    where
        home_player_2_id is not null
        and gender is not null

    union

    select
        away_player_1_id as player_id,
        gender
    from {{ ref('stg_tleague__rubbers') }}
    where
        away_player_1_id is not null
        and gender is not null

    union

    select
        away_player_2_id as player_id,
        gender
    from {{ ref('stg_tleague__rubbers') }}
    where
        away_player_2_id is not null
        and gender is not null
),

tleague_raw_genders as (
    select
        player_id,
        case
            when count(distinct gender) = 1 then min(gender)
        end as gender
    from tleague_raw_gender_rows
    group by player_id
),

-- Valid pre-merge raw player IDs per source (for intra-source merge checks).
known_raw_ids as (
    {% for src in identity_sources %}
        {% if src == 'tleague' %}
            select
                'tleague'::text as source_system,
                m.player_id as raw_player_id,
                g.gender
            from {{ ref('int_tleague_player_id_map') }} as m
            left join tleague_raw_genders as g
                on m.player_id = g.player_id
        {% elif src in distinct_raw_sources %}
            select distinct
                '{{ src }}'::text as source_system,
                {{ raw_id_columns[src] }} as raw_player_id,
                {{ raw_gender_exprs[src] }} as gender
            from {{ ref('stg_' ~ src ~ '__players') }}
        {% else %}
            select
                '{{ src }}'::text as source_system,
                {{ raw_id_columns.get(src, 'player_id') }} as raw_player_id,
                {{
                    raw_gender_exprs[src] ~ ' as gender'
                    if src in raw_gender_exprs
                    else 'gender'
                }}
            from {{ ref('stg_' ~ src ~ '__players') }}
        {% endif %}
        {% if not loop.last %}
            union all
        {% endif %}
    {% endfor %}
),

-- Valid post-merge canonical player IDs per source (for WTT and cross-league
-- links, which must always sit on the compiled canonical ID).
known_canonical_ids as (
    {% for src in identity_sources %}
        select
            '{{ src }}'::text as source_system,
            canonical_{{ src }}_player_id as canonical_player_id,
            gender
        from {{ ref('int_' ~ src ~ '_players') }}
        {% if not loop.last %}
            union all
        {% endif %}
    {% endfor %}
),

known_wtt_ids as (
    select
        ittf_id,
        gender
    from {{ ref('int_wtt_player_catalog') }}
),

duplicate_sources as (
    select
        lower(source_system) as source_system,
        source_id,
        'duplicate_source_key'::text as violation
    from overrides
    where
        source_system is not null
        and source_id is not null
    group by
        lower(source_system),
        source_id
    having count(*) > 1
),

invalid_links as (
    select
        o.source_system,
        o.source_id,
        case
            when o.source_system is null then 'null_source_system'
            when o.raw_source_system <> lower(btrim(o.raw_source_system))
                then 'unnormalized_source_system'
            when sr.source_system is null then 'unknown_source_system'
            when o.source_id is null then 'null_source_id'
            when
                not (
                    (
                        o.target_ittf_id is not null
                        and o.target_source_system is null
                        and o.target_source_id is null
                    )
                    or (
                        o.target_ittf_id is null
                        and o.target_source_system is not null
                        and o.target_source_id is not null
                    )
                    or (
                        o.is_wtt_none_block
                        and o.is_cross_league_none_block
                        and o.target_source_system is not null
                        and o.target_source_id is not null
                    )
                )
                then 'invalid_target_shape'
            -- Cross-league NONE/NONE block
            when
                o.is_cross_league_none_block
                and (
                    o.raw_target_source_system <> 'NONE'
                    or o.raw_target_source_id <> 'NONE'
                )
                then 'invalid_cross_league_none_block'
            when
                o.is_cross_league_none_block
                and kcs.canonical_player_id is null
                then 'cross_league_block_not_on_canonical_id'
            -- Non-NONE source links require canonical lowercase target_source_system
            when
                not o.is_cross_league_none_block
                and o.raw_target_source_system is not null
                and o.target_source_system is not null
                and o.raw_target_source_system <> lower(btrim(o.raw_target_source_system))
                then 'unnormalized_target_source_system'
            when
                not o.is_cross_league_none_block
                and o.target_source_system is not null
                and tr.source_system is null
                then 'unknown_target_source_system'
            -- Intra-source merges (target_source_system = source_system)
            when
                not o.is_cross_league_none_block
                and o.target_source_system = o.source_system
                and o.source_id = o.target_source_id
                then 'self_loop'
            when
                not o.is_cross_league_none_block
                and o.target_source_system = o.source_system
                and krs.raw_player_id is null
                then 'unknown_source_raw_id'
            when
                not o.is_cross_league_none_block
                and o.target_source_system = o.source_system
                and krt.raw_player_id is null
                then 'unknown_target_raw_id'
            when
                not o.is_cross_league_none_block
                and o.target_source_system = o.source_system
                and chained_intra.source_id is not null
                then 'chained_intra_source_redirect'
            when
                not o.is_cross_league_none_block
                and o.target_source_system = o.source_system
                and krs.gender is not null
                and krt.gender is not null
                and krs.gender <> krt.gender
                then 'intra_source_gender_mismatch'
            when
                not o.is_cross_league_none_block
                and o.source_system = 'pl_superliga'
                and o.target_source_system = 'pl_superliga'
                and (
                    pl_tgt.resolution_method = 'manual_override'
                    or pl_src.canonical_pl_superliga_player_id
                    is distinct from pl_tgt.canonical_pl_superliga_player_id
                )
                then 'chained_intra_source_redirect'
            when
                not o.is_cross_league_none_block
                and o.source_system = 'pl_superliga'
                and o.target_source_system = 'pl_superliga'
                and pl_src.canonical_pl_superliga_player_id = o.source_id
                then 'ignored_intra_source_merge'
            -- Cross-league anchor links (target_source_system <> source_system)
            when
                not o.is_cross_league_none_block
                and o.target_source_system is not null
                and o.target_source_system <> o.source_system
                and tr.source_priority >= sr.source_priority
                then 'invalid_anchor_direction'
            when
                not o.is_cross_league_none_block
                and o.target_source_system is not null
                and o.target_source_system <> o.source_system
                and kcs.canonical_player_id is null
                then 'cross_league_source_not_canonical'
            when
                not o.is_cross_league_none_block
                and o.target_source_system is not null
                and o.target_source_system <> o.source_system
                and kct.canonical_player_id is null
                then 'cross_league_target_not_canonical'
            when
                not o.is_cross_league_none_block
                and o.target_source_system is not null
                and o.target_source_system <> o.source_system
                and chained_cross.source_id is not null
                then 'chained_cross_league_redirect'
            when
                not o.is_cross_league_none_block
                and o.target_source_system is not null
                and o.target_source_system <> o.source_system
                and (
                    kcs.gender is null
                    or kct.gender is null
                    or kcs.gender <> kct.gender
                )
                then 'cross_league_gender_mismatch'
            -- WTT / ITTF links and explicit 'NONE' blocks
            when
                o.is_wtt_none_block
                and o.raw_target_ittf_id <> 'NONE'
                then 'unnormalized_none_block'
            when
                o.target_ittf_id is not null
                and kcs.canonical_player_id is null
                then 'ittf_override_not_on_canonical_id'
            -- A target_ittf_id not in int_wtt_player_catalog yet is not an error here:
            -- warn_int_player_overrides_unfetched_ittf_ids lists it, and
            -- int_player_identity keeps the player WTT-blocked until it is fetched.
            when
                o.target_ittf_id is not null
                and not o.is_wtt_none_block
                and kw.gender is not null
                and (kcs.gender is null or kw.gender <> kcs.gender)
                then 'target_ittf_id_gender_mismatch'
        end as violation
    from overrides as o
    left join source_ranks as sr
        on o.source_system = sr.source_system
    left join source_ranks as tr
        on o.target_source_system = tr.source_system
    left join known_raw_ids as krs
        on
            o.source_system = krs.source_system
            and o.source_id = krs.raw_player_id
    left join known_raw_ids as krt
        on
            o.target_source_system = krt.source_system
            and o.target_source_id = krt.raw_player_id
    left join overrides as chained_intra
        on
            o.target_source_system = chained_intra.source_system
            and o.target_source_id = chained_intra.source_id
            and chained_intra.target_source_system = chained_intra.source_system
            and chained_intra.target_source_id is not null
    left join overrides as chained_cross
        on
            o.target_source_system = chained_cross.source_system
            and o.target_source_id = chained_cross.source_id
            and chained_cross.target_source_id is not null
            and not chained_cross.is_cross_league_none_block
    left join known_canonical_ids as kcs
        on
            o.source_system = kcs.source_system
            and o.source_id = kcs.canonical_player_id
    left join known_canonical_ids as kct
        on
            o.target_source_system = kct.source_system
            and o.target_source_id = kct.canonical_player_id
    left join known_wtt_ids as kw
        on
            o.target_ittf_id = kw.ittf_id
            and not o.is_wtt_none_block
    left join {{ ref('int_pl_superliga_player_id_map') }} as pl_src
        on
            o.source_system = 'pl_superliga'
            and o.source_id = pl_src.player_id
    left join {{ ref('int_pl_superliga_player_id_map') }} as pl_tgt
        on
            o.target_source_system = 'pl_superliga'
            and o.target_source_id = pl_tgt.player_id
)

select
    source_system,
    source_id,
    violation
from duplicate_sources
union all
select
    source_system,
    source_id,
    violation
from invalid_links
where violation is not null
