-- Fast distinct-key FK check from fct_scoring_updates to dim_matches.
with scoring_update_matches as (
    select distinct match_sk
    from {{ ref('ttbl__fct_scoring_updates') }}
)

select sum.match_sk
from scoring_update_matches as sum
left join {{ ref('ttbl__dim_matches') }} as dm
    on sum.match_sk = dm.match_sk
where dm.match_sk is null
