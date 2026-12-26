{{ config(severity='warn') }}

-- Guard against future WTT overlap: surface any results.ittf.com event whose
-- linked wtt_event_id already carries matches in marts_wtt.dim_events so
-- overlapping events can be added to EXCLUDED_WTT_OVERLAP_CHAMPS.
select
    r.source_event_id as champ_code,
    r.wtt_event_id,
    r.event_name as results_ittf_event_name,
    w.event_name as wtt_event_name,
    r.start_date,
    r.has_matches as results_ittf_has_matches,
    w.has_matches as wtt_has_matches
from {{ ref('results_ittf__dim_events') }} as r
inner join {{ ref('wtt__dim_events') }} as w
    on r.wtt_event_id = w.source_event_id
where w.has_matches
