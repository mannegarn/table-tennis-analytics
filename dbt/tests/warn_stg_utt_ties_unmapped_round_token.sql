{{ config(severity='warn') }}

-- Surface any fixtureTitle round token in stg_utt__ties not matched by the
-- known UTT League / Semifinal / Final / numeric TIE patterns.
select
    raw_round_token,
    count(*) as tie_count,
    min(source_event_id) as sample_event_id,
    min(tie_id) as sample_tie_id
from {{ ref('stg_utt__ties') }}
where is_unmapped_round_token
group by raw_round_token
