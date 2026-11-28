-- 024: Points-level Glicko-2 ratings table in the analytics schema.
--
-- Stores 1 row per rating-eligible senior singles match using fractional point
-- shares (points_won_p1 / (points_won_p1 + points_won_p2)) computed downstream
-- by `uv run tt-glicko-build` (`make glicko-run`).

CREATE TABLE IF NOT EXISTS analytics.fct_glicko_point_ratings (
    match_sk bigint PRIMARY KEY,
    event_sk bigint NOT NULL,
    gender_category text NOT NULL,
    rating_date date,
    p1_player_sk bigint NOT NULL,
    p2_player_sk bigint NOT NULL,
    points_won_p1 integer NOT NULL,
    points_won_p2 integer NOT NULL,
    p1_pre_rating double precision NOT NULL,
    p1_pre_rd double precision NOT NULL,
    p1_pre_vol double precision NOT NULL,
    p1_post_rating double precision NOT NULL,
    p1_post_rd double precision NOT NULL,
    p1_post_vol double precision NOT NULL,
    p2_pre_rating double precision NOT NULL,
    p2_pre_rd double precision NOT NULL,
    p2_pre_vol double precision NOT NULL,
    p2_post_rating double precision NOT NULL,
    p2_post_rd double precision NOT NULL,
    p2_post_vol double precision NOT NULL,
    p1_expected_win_prob double precision NOT NULL,
    p1_actual_score double precision NOT NULL,
    CONSTRAINT fct_glicko_point_ratings_points_check
        CHECK (points_won_p1 >= 0 AND points_won_p2 >= 0 AND (points_won_p1 + points_won_p2) > 0),
    CONSTRAINT fct_glicko_point_ratings_prob_check
        CHECK (p1_expected_win_prob >= 0.0 AND p1_expected_win_prob <= 1.0),
    CONSTRAINT fct_glicko_point_ratings_score_check
        CHECK (p1_actual_score >= 0.0 AND p1_actual_score <= 1.0)
);

CREATE INDEX IF NOT EXISTS fct_glicko_point_ratings_gender_date_idx
    ON analytics.fct_glicko_point_ratings (gender_category, rating_date);

CREATE INDEX IF NOT EXISTS fct_glicko_point_ratings_p1_idx
    ON analytics.fct_glicko_point_ratings (p1_player_sk);

CREATE INDEX IF NOT EXISTS fct_glicko_point_ratings_p2_idx
    ON analytics.fct_glicko_point_ratings (p2_player_sk);

CREATE INDEX IF NOT EXISTS fct_glicko_point_ratings_event_idx
    ON analytics.fct_glicko_point_ratings (event_sk);

COMMENT ON TABLE analytics.fct_glicko_point_ratings IS
    'Pre- and post-match fractional point-share Glicko-2 ratings per senior singles match.';
