-- 026: Persist monotonic chronological replay sequence (`rating_seq`) on all
-- four Glicko-2 rating tables so downstream analytics and Streamlit views break
-- same-day ties in exact replay order rather than by match_sk hash.

ALTER TABLE analytics.fct_glicko_match_ratings
ADD COLUMN IF NOT EXISTS rating_seq integer NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS fct_glicko_match_ratings_gender_seq_idx
    ON analytics.fct_glicko_match_ratings (gender_category, rating_seq);

ALTER TABLE analytics.fct_table_type_glicko_match_ratings
ADD COLUMN IF NOT EXISTS rating_seq integer NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS fct_table_type_glicko_match_ratings_group_seq_idx
    ON analytics.fct_table_type_glicko_match_ratings (
        gender_category, table_group, rating_seq
    );

ALTER TABLE analytics.fct_glicko_set_ratings
ADD COLUMN IF NOT EXISTS rating_seq integer NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS fct_glicko_set_ratings_gender_seq_idx
    ON analytics.fct_glicko_set_ratings (gender_category, rating_seq);

ALTER TABLE analytics.fct_glicko_point_ratings
ADD COLUMN IF NOT EXISTS rating_seq integer NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS fct_glicko_point_ratings_gender_seq_idx
    ON analytics.fct_glicko_point_ratings (gender_category, rating_seq);
