select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('wtt__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('ttbl__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('ttbl_damen__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('tleague__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('ettu__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('pl_superliga__dim_matches') }}

union all

-- Cross-gender MLTT rubbers (Season 2 M-vs-F singles and asymmetric doubles)
-- stay in marts_mltt.dim_matches only and are excluded from unified marts.
select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('mltt__dim_matches') }}
where
    not is_cross_gender
    and not (
        discipline = 'singles'
        and (
            gender_category is null
            or gender_category not in ('men', 'women')
        )
    )

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('jtta__dim_matches') }}
where not is_mart_excluded

union all

-- Cross-gender UK Senior Premier rubbers stay in marts_uk.dim_matches only
-- and are excluded from unified marts.
select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('uk__dim_matches') }}
where
    not is_mart_excluded
    and not is_cross_gender
    and not (
        discipline = 'singles'
        and (
            gender_category is null
            or gender_category not in ('men', 'women')
        )
    )

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('china__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('sweden__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('results_ittf__dim_matches') }}
where
    not is_cross_gender
    and not (
        discipline = 'singles'
        and (
            gender_category is null
            or gender_category not in ('men', 'women')
        )
    )

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('utt__dim_matches') }}

union all

-- Cross-gender Ukraine rubbers (if any ever appear upstream) stay in
-- marts_ukraine.dim_matches only and are excluded from unified marts.
select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('ukraine__dim_matches') }}
where
    not is_mart_excluded
    and not is_cross_gender
    and not (
        discipline = 'singles'
        and (
            gender_category is null
            or gender_category not in ('men', 'women')
        )
    )

union all

-- Cross-gender Russia rubbers (if any ever appear upstream) stay in
-- marts_russia.dim_matches only and are excluded from unified marts.
select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('russia__dim_matches') }}
where
    not is_mart_excluded
    and not is_cross_gender
    and not (
        discipline = 'singles'
        and (
            gender_category is null
            or gender_category not in ('men', 'women')
        )
    )

union all

-- Cross-gender Korea matches (if any ever appear upstream) stay in
-- marts_korea.dim_matches only and are excluded from unified marts.
select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('korea__dim_matches') }}
where
    not is_mart_excluded
    and not is_cross_gender
    and not (
        discipline = 'singles'
        and (
            gender_category is null
            or gender_category not in ('men', 'women')
        )
    )

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('spain__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('multisport__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('germany_dm__dim_matches') }}

union all

select
    match_sk,
    event_sk,
    source_system,
    source_event_id::text as source_event_id,
    document_code,
    parent_document_code,
    rubber_number,
    source_match_id,
    discipline,
    is_team_rubber,
    gender_category,
    sub_event_type,
    sub_event_name,
    sub_event_description,
    age_category,
    is_youth,
    is_para,
    para_class,
    raw_round_token,
    round_code,
    round_name,
    round_stage,
    round_order,
    group_number,
    match_number_in_round,
    start_date_utc,
    start_date_local,
    venue_name,
    table_name,
    table_number,
    duration,
    ttr_review,
    max_challenges_per_competitor,
    result_status,
    is_live,
    has_match_details,
    has_commentary
from {{ ref('usa__dim_matches') }}
where not is_mart_excluded
