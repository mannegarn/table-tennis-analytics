{{ config(severity='warn') }}

-- Surface ETTU players with conflicting ITTF-range license_ids (> 1 distinct
-- ID in 90000..599999) or unclassified license_ids outside ITTF / ETTU club
-- ranges (excluding dummy 'Bye' which is already filtered out).
select
    player_id,
    player_name,
    ittf_id,
    ittf_id_count,
    ettu_license_id,
    has_unclassified_license_id,
    raw_license_ids
from {{ ref('stg_ettu__players') }}
where
    ittf_id_count > 1
    or has_unclassified_license_id
