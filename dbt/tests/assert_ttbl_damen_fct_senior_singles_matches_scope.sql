-- Verify every row in ttbl_damen__fct_senior_singles_matches is an OFFICIAL
-- senior able-bodied women's singles rubber in ttbl_damen__dim_matches and
-- never self-play.
select
    fm.match_sk,
    fm.document_code,
    fm.p1_player_sk,
    fm.p2_player_sk,
    dm.discipline,
    dm.gender_category,
    dm.result_status,
    dm.age_category,
    dm.is_youth,
    dm.is_para
from {{ ref('ttbl_damen__fct_senior_singles_matches') }} as fm
inner join {{ ref('ttbl_damen__dim_matches') }} as dm
    on fm.match_sk = dm.match_sk
where
    dm.discipline <> 'singles'
    or dm.gender_category <> 'women'
    or dm.result_status <> 'OFFICIAL'
    or dm.age_category <> 'senior'
    or dm.is_youth
    or dm.is_para
    or fm.p1_player_sk = fm.p2_player_sk
