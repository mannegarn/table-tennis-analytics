{{ config(materialized='table') }}

-- depends_on: {{ ref('dim_events') }}
-- depends_on: {{ ref('dim_players') }}
-- depends_on: {{ ref('dim_matches') }}
-- depends_on: {{ ref('fct_senior_singles_matches') }}
-- depends_on: {{ ref('fct_senior_singles_games') }}

select current_timestamp as built_at_utc
