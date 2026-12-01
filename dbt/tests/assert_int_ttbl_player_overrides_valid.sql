-- Verify intra-TTBL rows in seeds.player_identity_overrides have no self-loops,
-- no duplicate source IDs, no chained redirects, and reference real TTBL permanent IDs.
with ttbl_overrides as (
    select
        nullif(btrim(source_player_id), '') as source_id,
        nullif(btrim(target_source_player_id), '') as target_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl'
        and target_source_system = 'ttbl'
),

known_perm_ids as (
    select distinct permanent_player_id
    from {{ ref('stg_ttbl__players') }}
),

duplicate_sources as (
    select
        source_id,
        'duplicate_source_id'::text as violation
    from ttbl_overrides
    group by source_id
    having count(*) > 1
),

invalid_links as (
    select
        o.source_id,
        case
            when o.source_id is null or o.target_id is null then 'null_id'
            when o.source_id = o.target_id then 'self_loop'
            when ks.permanent_player_id is null then 'unknown_source_id'
            when kt.permanent_player_id is null then 'unknown_target_id'
            when chained.source_id is not null then 'chained_redirect'
        end as violation
    from ttbl_overrides as o
    left join known_perm_ids as ks
        on o.source_id = ks.permanent_player_id
    left join known_perm_ids as kt
        on o.target_id = kt.permanent_player_id
    left join ttbl_overrides as chained
        on o.target_id = chained.source_id
)

select
    source_id,
    violation
from duplicate_sources
union all
select
    source_id,
    violation
from invalid_links
where violation is not null
