-- 060: Glicko-2 ratings per category: serve and receive, finals, deciding games, deuce.
--
-- One table for all categories, computed by `uv run tt-glicko-build` (`make glicko-run`).
-- Each category is a pool of its own, so its numbers say nothing about another category.
--
-- serve_receive has two rows per match, one for each player's serve: p1 is the server and p2
-- the receiver. A player has one rating as server and another as receiver.
-- The other categories have one row per match, with p1 and p2 as in the match.

CREATE TABLE IF NOT EXISTS analytics.fct_category_glicko_ratings (
    category text NOT NULL,
    match_sk bigint NOT NULL,
    event_sk bigint NOT NULL,
    gender_category text NOT NULL,
    rating_date date,
    rating_seq integer NOT NULL,
    p1_player_sk bigint NOT NULL,
    p2_player_sk bigint NOT NULL,
    won_p1 integer NOT NULL,
    won_p2 integer NOT NULL,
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
    PRIMARY KEY (category, match_sk, p1_player_sk),
    CONSTRAINT fct_category_glicko_ratings_category_check
        CHECK (category IN ('serve_receive', 'finals', 'deciders', 'deuce')),
    CONSTRAINT fct_category_glicko_ratings_won_check
        CHECK (won_p1 >= 0 AND won_p2 >= 0 AND won_p1 + won_p2 > 0),
    CONSTRAINT fct_category_glicko_ratings_prob_check
        CHECK (p1_expected_win_prob >= 0.0 AND p1_expected_win_prob <= 1.0),
    CONSTRAINT fct_category_glicko_ratings_score_check
        CHECK (p1_actual_score >= 0.0 AND p1_actual_score <= 1.0)
);

CREATE INDEX IF NOT EXISTS fct_category_glicko_ratings_category_gender_seq_idx
    ON analytics.fct_category_glicko_ratings (category, gender_category, rating_seq);

COMMENT ON TABLE analytics.fct_category_glicko_ratings IS
    'Pre- and post-match Glicko-2 ratings per category: serve and receive, finals, deciding games and deuce.';
COMMENT ON COLUMN analytics.fct_category_glicko_ratings.won_p1 IS
    'What p1 won: points on serve (serve_receive), games at deuce (deuce), or 1 or 0 for the match.';
