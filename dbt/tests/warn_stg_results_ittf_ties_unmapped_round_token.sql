{{ config(severity='warn') }}

-- Surface any ODF round token in stg_results_ittf__ties not matched by
-- seeds.round_codes or the inline Bornan round fallback rules.
select
    raw_round_token,
    count(*) as tie_count,
    min(source_event_id) as sample_event_id,
    min(match_key) as sample_match_key
from {{ ref('stg_results_ittf__ties') }}
where is_unmapped_round_token
group by raw_round_token
