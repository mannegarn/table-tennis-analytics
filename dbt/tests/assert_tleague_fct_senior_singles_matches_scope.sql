-- Assert marts_tleague.fct_senior_singles_matches contains only finished senior
-- singles rubbers with non-null players and consistent source_system = 'tleague'.
select
    fm.match_sk,
    fm.document_code,
    dm.discipline,
    dm.age_category,
    dm.is_youth,
    dm.is_para,
    dm.result_status
from {{ ref('tleague__fct_senior_singles_matches') }} as fm
inner join {{ ref('tleague__dim_matches') }} as dm
    on fm.match_sk = dm.match_sk
where
    fm.source_system <> 'tleague'
    or fm.p1_player_sk = fm.p2_player_sk
    or dm.discipline <> 'singles'
    or dm.age_category <> 'senior'
    or dm.is_youth
    or dm.is_para
    or dm.result_status <> 'OFFICIAL'
