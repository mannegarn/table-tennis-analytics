{{ config(severity='warn') }}

-- Surface any PLNT tie carrying an unrecognized tour label outside
-- '1..N тур', 'Плей-офф', and 'КПС'.
select
    tie_id,
    source_event_id,
    season,
    gender_category,
    round_label,
    match_date_local
from {{ ref('stg_russia__ties') }}
where
    upstream_source = 'plnt'
    and not is_recognized_tour
