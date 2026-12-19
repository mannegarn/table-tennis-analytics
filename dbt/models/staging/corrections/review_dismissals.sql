-- Active reviewed warning dismissals from corrections.dismissal.
select
    check_name,
    source_system,
    item_key,
    note as notes,
    updated_at as decided_at
from {{ source('corrections', 'dismissal') }}
where status = 'active'
