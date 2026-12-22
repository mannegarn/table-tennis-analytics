-- Enable PostgreSQL's trusted fuzzystrmatch extension for levenshtein()
-- distance checks in player identity warning tests.
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;
