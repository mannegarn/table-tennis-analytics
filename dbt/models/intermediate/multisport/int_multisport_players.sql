{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Compiled intra-multisport singles player table (1 row per
-- canonical_multisport_player_id). Consolidates source IDs merged explicitly
-- via corrections.player_identity (e.g. de: and en: Wikipedia titles or
-- unlinked event-scoped fallbacks) while keeping unlinked IDs strictly
-- separate. Preserves IOC/CGF country codes cleanly without iso3_to_ioc.
with mapped_slots as (
    select
        m.canonical_multisport_player_id,
        m.multisport_player_sk,
        m.player_id,
        p.full_name,
        p.wiki_title,
        p.lang,
        p.gender,
        p.country_code,
        p.is_wikilinked,
        p.is_disambiguation_fallback,
        p.first_event_year,
        p.latest_event_year
    from {{ ref('int_multisport_player_id_map') }} as m
    left join {{ ref('stg_multisport__players') }} as p
        on m.player_id = p.player_id
),

identity_ranked as (
    select
        canonical_multisport_player_id,
        multisport_player_sk,
        full_name,
        wiki_title,
        lang,
        gender,
        row_number() over (
            partition by canonical_multisport_player_id
            order by
                (player_id = canonical_multisport_player_id) desc,
                (full_name is not null) desc,
                (lang = 'en') desc,
                coalesce(is_wikilinked, false) desc,
                (not coalesce(is_disambiguation_fallback, false)) desc,
                latest_event_year desc nulls last,
                player_id asc
        ) as rn
    from mapped_slots
),

best_identity as (
    select
        canonical_multisport_player_id,
        multisport_player_sk,
        full_name,
        wiki_title,
        lang,
        gender
    from identity_ranked
    where rn = 1
),

country_ranked as (
    select
        canonical_multisport_player_id,
        country_code,
        row_number() over (
            partition by canonical_multisport_player_id
            order by
                (
                    country_code in ('ENG', 'SCO', 'WAL', 'NIR', 'GGY', 'JEY', 'IMN')
                ) desc,
                (country_code <> 'GBR') desc,
                (player_id = canonical_multisport_player_id) desc,
                (lang = 'en') desc,
                latest_event_year desc nulls last,
                country_code asc
        ) as rn
    from mapped_slots
    where country_code is not null
),

best_country as (
    select
        canonical_multisport_player_id,
        country_code
    from country_ranked
    where rn = 1
),

slot_stats as (
    select
        canonical_multisport_player_id,
        count(distinct player_id)::integer as source_id_count,
        min(first_event_year)::smallint as first_event_year,
        max(latest_event_year)::smallint as latest_event_year
    from mapped_slots
    group by canonical_multisport_player_id
),

resolved_rubbers as (
    select
        r.rubber_id,
        r.home_player_1_id,
        r.away_player_1_id,
        upper(
            coalesce(
                nullif(btrim(o.result_code), ''),
                r.result_status
            )
        ) as effective_result_code
    from {{ ref('stg_multisport__rubbers') }} as r
    left join {{ ref('multisport_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

rubber_appearances as (
    select
        m.canonical_multisport_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_multisport_player_id_map') }} as m
        on r.home_player_1_id = m.player_id

    union all

    select
        m.canonical_multisport_player_id,
        r.rubber_id,
        r.effective_result_code
    from resolved_rubbers as r
    inner join {{ ref('int_multisport_player_id_map') }} as m
        on r.away_player_1_id = m.player_id
),

match_counts as (
    select
        canonical_multisport_player_id,
        count(*) filter (
            where effective_result_code in ('PLAYED', 'DRAW')
        )::integer as singles_matches_played,
        count(*)::integer as singles_matches_total
    from rubber_appearances
    group by canonical_multisport_player_id
)

select
    bi.canonical_multisport_player_id,
    bi.canonical_multisport_player_id as source_player_id,
    bi.multisport_player_sk,
    bi.full_name,
    bi.gender,
    bc.country_code,
    bi.wiki_title,
    bi.lang,
    ss.first_event_year,
    ss.latest_event_year,
    coalesce(mc.singles_matches_played, 0)::integer as singles_matches_played,
    coalesce(mc.singles_matches_total, 0)::integer as singles_matches_total,
    ss.source_id_count
from best_identity as bi
inner join slot_stats as ss
    on bi.canonical_multisport_player_id = ss.canonical_multisport_player_id
left join best_country as bc
    on bi.canonical_multisport_player_id = bc.canonical_multisport_player_id
left join match_counts as mc
    on bi.canonical_multisport_player_id = mc.canonical_multisport_player_id
