-- Russian senior table tennis competitions (PLNT Premier League & Super League
-- via plnt.ttfr.ru plus FNTR senior national flagship tournaments via
-- ttfr.ru/api/fntr) raw ingestion schema. Self-bootstrapping under
-- ingest_russia (ADR 0012), deriving scrape eligibility strictly from raw
-- tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_russia;

COMMENT ON SCHEMA ingest_russia IS
    'Raw JSONB payloads, targets, run history, and pending views for Russia (PLNT + FNTR) ingestion.';

CREATE TABLE IF NOT EXISTS ingest_russia.ingest_runs (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    endpoint text NOT NULL,
    entity_key text NOT NULL,
    status text NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL DEFAULT now(),
    http_status integer,
    received_count integer,
    payload_sha256 text,
    error text,
    CONSTRAINT ingest_runs_status_check CHECK (status IN ('succeeded', 'failed')),
    CONSTRAINT ingest_runs_window_check CHECK (finished_at >= started_at),
    CONSTRAINT ingest_runs_http_status_check CHECK (
        http_status IS NULL OR http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT ingest_runs_received_count_check CHECK (
        received_count IS NULL OR received_count >= 0
    ),
    CONSTRAINT ingest_runs_sha256_check CHECK (
        payload_sha256 IS NULL OR payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS ingest_runs_entity_idx
    ON ingest_russia.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_russia.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_russia.ingest_runs IS
    'Append-only Russia fetch attempt history for audit trails and cooldown backoff.';

-- ---------------------------------------------------------------------------
-- 1. PLNT Premier League & Super League (plnt.ttfr.ru)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_russia.plnt_targets (
    season_id integer NOT NULL,
    league_id integer NOT NULL,
    sex_id integer NOT NULL,
    season_name text NOT NULL,
    season_start_year integer NOT NULL,
    season_end_year integer NOT NULL,
    league_name text NOT NULL,
    sex_name text NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    raw_filter_meta jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT plnt_targets_pkey PRIMARY KEY (season_id, league_id, sex_id),
    CONSTRAINT plnt_targets_season_id_check CHECK (season_id > 0),
    CONSTRAINT plnt_targets_league_id_check CHECK (league_id > 0),
    CONSTRAINT plnt_targets_sex_id_check CHECK (sex_id IN (1, 2)),
    CONSTRAINT plnt_targets_season_name_check CHECK (btrim(season_name) <> ''),
    CONSTRAINT plnt_targets_start_year_check CHECK (
        season_start_year BETWEEN 2018 AND 2100
    ),
    CONSTRAINT plnt_targets_end_year_check CHECK (
        season_end_year = season_start_year + 1
    ),
    CONSTRAINT plnt_targets_league_name_check CHECK (btrim(league_name) <> ''),
    CONSTRAINT plnt_targets_sex_name_check CHECK (btrim(sex_name) <> ''),
    CONSTRAINT plnt_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    ),
    CONSTRAINT plnt_targets_raw_meta_check CHECK (
        jsonb_typeof(raw_filter_meta) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS plnt_targets_season_year_idx
    ON ingest_russia.plnt_targets (season_start_year DESC, league_id, sex_id);

COMMENT ON TABLE ingest_russia.plnt_targets IS
    'Discovered PLNT (season_id, league_id, sex_id) targets from /api/v2/calendar/filters.';

CREATE TABLE IF NOT EXISTS ingest_russia.plnt_results_raw (
    season_id integer NOT NULL,
    league_id integer NOT NULL,
    sex_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT plnt_results_raw_pkey PRIMARY KEY (season_id, league_id, sex_id),
    CONSTRAINT plnt_results_raw_target_fk FOREIGN KEY (season_id, league_id, sex_id)
        REFERENCES ingest_russia.plnt_targets (season_id, league_id, sex_id),
    CONSTRAINT plnt_results_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT plnt_results_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT plnt_results_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_russia.plnt_results_raw IS
    'Raw plnt.ttfr.ru /api/results/get JSON payloads keyed by (season_id, league_id, sex_id).';

-- ---------------------------------------------------------------------------
-- 2. FNTR Senior National Flagships & Global Player Profiles (ttfr.ru/api/fntr)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_championships_raw (
    snapshot_key text NOT NULL DEFAULT 'catalog',
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_championships_raw_pkey PRIMARY KEY (snapshot_key),
    CONSTRAINT fntr_championships_raw_key_check CHECK (btrim(snapshot_key) <> ''),
    CONSTRAINT fntr_championships_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT fntr_championships_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_championships_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_russia.fntr_championships_raw IS
    'Raw ttfr.ru /api/fntr/championship catalog JSON array snapshots (also holding PLNT tour date windows).';

-- Intentionally omit a finish_date >= start_date CHECK constraint; pending
-- views normalize inverted upstream dates with GREATEST(start_date, finish_date).
CREATE TABLE IF NOT EXISTS ingest_russia.fntr_event_targets (
    championship_id integer NOT NULL,
    title text NOT NULL,
    short_title text,
    event_family text NOT NULL,
    arrival_date date,
    start_date date,
    finish_date date,
    city text,
    region text,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    raw_catalog_item jsonb NOT NULL,
    CONSTRAINT fntr_event_targets_pkey PRIMARY KEY (championship_id),
    CONSTRAINT fntr_event_targets_id_check CHECK (championship_id > 0),
    CONSTRAINT fntr_event_targets_title_check CHECK (btrim(title) <> ''),
    CONSTRAINT fntr_event_targets_short_title_check CHECK (
        short_title IS NULL OR btrim(short_title) <> ''
    ),
    CONSTRAINT fntr_event_targets_family_check CHECK (
        event_family IN (
            'russian_championships',
            'russian_cup',
            'top_16',
            'top_24',
            'supercup',
            'spartakiad',
            'sco_open',
            'zakharov_cup'
        )
    ),
    CONSTRAINT fntr_event_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    ),
    CONSTRAINT fntr_event_targets_raw_check CHECK (
        jsonb_typeof(raw_catalog_item) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS fntr_event_targets_family_idx
    ON ingest_russia.fntr_event_targets (event_family, start_date DESC);

COMMENT ON TABLE ingest_russia.fntr_event_targets IS
    'Discovered senior national FNTR flagship championship targets with active/exclusion state.';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_championship_details_raw (
    championship_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_championship_details_raw_pkey PRIMARY KEY (championship_id),
    CONSTRAINT fntr_championship_details_raw_event_fk FOREIGN KEY (championship_id)
        REFERENCES ingest_russia.fntr_event_targets (championship_id),
    CONSTRAINT fntr_championship_details_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT fntr_championship_details_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_championship_details_raw_received_count_check CHECK (
        received_count >= 0
    )
);

COMMENT ON TABLE ingest_russia.fntr_championship_details_raw IS
    'Raw ttfr.ru /api/fntr/championship/{id} detail JSON object payloads.';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_discipline_targets (
    championship_id integer NOT NULL,
    discipline_id integer NOT NULL,
    discipline_name text NOT NULL,
    discipline_kind text NOT NULL,
    has_group_stage boolean NOT NULL DEFAULT FALSE,
    final_stages jsonb NOT NULL DEFAULT '[]'::jsonb,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_discipline_targets_pkey PRIMARY KEY (championship_id, discipline_id),
    CONSTRAINT fntr_discipline_targets_event_fk FOREIGN KEY (championship_id)
        REFERENCES ingest_russia.fntr_event_targets (championship_id),
    CONSTRAINT fntr_discipline_targets_id_check CHECK (discipline_id > 0),
    CONSTRAINT fntr_discipline_targets_name_check CHECK (btrim(discipline_name) <> ''),
    CONSTRAINT fntr_discipline_targets_kind_check CHECK (
        discipline_kind IN (
            'mens_singles',
            'womens_singles',
            'mens_team',
            'womens_team',
            'mens_doubles',
            'womens_doubles',
            'mixed_doubles',
            'mixed_team',
            'other'
        )
    ),
    CONSTRAINT fntr_discipline_targets_final_stages_check CHECK (
        jsonb_typeof(final_stages) = 'array'
    ),
    CONSTRAINT fntr_discipline_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    )
);

CREATE INDEX IF NOT EXISTS fntr_discipline_targets_active_idx
    ON ingest_russia.fntr_discipline_targets (championship_id, discipline_kind)
    WHERE is_active;

COMMENT ON TABLE ingest_russia.fntr_discipline_targets IS
    'Senior FNTR disciplines extracted from championship details; doubles and ITTF mixed team are deactivated here.';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_participants_raw (
    championship_id integer NOT NULL,
    discipline_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_participants_raw_pkey PRIMARY KEY (championship_id, discipline_id),
    CONSTRAINT fntr_participants_raw_discipline_fk FOREIGN KEY (championship_id, discipline_id)
        REFERENCES ingest_russia.fntr_discipline_targets (championship_id, discipline_id),
    CONSTRAINT fntr_participants_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT fntr_participants_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_participants_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_russia.fntr_participants_raw IS
    'Raw ttfr.ru /api/fntr/championship/{id}/participants?discipline={d} JSON arrays (players for singles, team rosters for teams).';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_schedules_raw (
    championship_id integer NOT NULL,
    discipline_id integer NOT NULL,
    stage_type text NOT NULL,
    stage_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_schedules_raw_pkey PRIMARY KEY (
        championship_id,
        discipline_id,
        stage_type,
        stage_id
    ),
    CONSTRAINT fntr_schedules_raw_discipline_fk FOREIGN KEY (championship_id, discipline_id)
        REFERENCES ingest_russia.fntr_discipline_targets (championship_id, discipline_id),
    CONSTRAINT fntr_schedules_raw_stage_type_check CHECK (
        stage_type IN ('group', 'final')
    ),
    CONSTRAINT fntr_schedules_raw_stage_id_check CHECK (stage_id >= 0),
    CONSTRAINT fntr_schedules_raw_stage_pair_check CHECK (
        (stage_type = 'group' AND stage_id = 0)
        OR (stage_type = 'final' AND stage_id > 0)
    ),
    CONSTRAINT fntr_schedules_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT fntr_schedules_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_schedules_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS fntr_schedules_raw_stage_type_idx
    ON ingest_russia.fntr_schedules_raw (stage_type, championship_id, discipline_id);

COMMENT ON TABLE ingest_russia.fntr_schedules_raw IS
    'Raw ttfr.ru /api/fntr/championship/{id}/schedule JSON arrays keyed by (championship_id, discipline_id, stage_type, stage_id).';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_game_pages_raw (
    game_id integer NOT NULL,
    championship_id integer NOT NULL,
    discipline_id integer NOT NULL,
    stage_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_game_pages_raw_pkey PRIMARY KEY (game_id),
    CONSTRAINT fntr_game_pages_raw_id_check CHECK (game_id > 0),
    CONSTRAINT fntr_game_pages_raw_stage_id_check CHECK (stage_id > 0),
    CONSTRAINT fntr_game_pages_raw_discipline_fk FOREIGN KEY (championship_id, discipline_id)
        REFERENCES ingest_russia.fntr_discipline_targets (championship_id, discipline_id),
    CONSTRAINT fntr_game_pages_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT fntr_game_pages_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_game_pages_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS fntr_game_pages_raw_champ_disc_idx
    ON ingest_russia.fntr_game_pages_raw (championship_id, discipline_id, stage_id);

COMMENT ON TABLE ingest_russia.fntr_game_pages_raw IS
    'Raw ttfr.ru /api/fntr/v2/game-page/{game_id} payloads strictly for stage=final matches and team rubbers.';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_player_meetings_raw (
    player_id integer NOT NULL,
    year integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_player_meetings_raw_pkey PRIMARY KEY (player_id, year),
    CONSTRAINT fntr_player_meetings_raw_player_id_check CHECK (player_id > 0),
    CONSTRAINT fntr_player_meetings_raw_year_check CHECK (
        year >= 2018 AND year <= 2100
    ),
    CONSTRAINT fntr_player_meetings_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT fntr_player_meetings_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_player_meetings_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS fntr_player_meetings_raw_year_idx
    ON ingest_russia.fntr_player_meetings_raw (year);

COMMENT ON TABLE ingest_russia.fntr_player_meetings_raw IS
    'Raw ttfr.ru /api/fntr/player/{id}/meetings?year={YYYY} payloads supplying set scores for FNTR group stages.';

CREATE TABLE IF NOT EXISTS ingest_russia.fntr_players_raw (
    player_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fntr_players_raw_pkey PRIMARY KEY (player_id),
    CONSTRAINT fntr_players_raw_player_id_check CHECK (player_id > 0),
    CONSTRAINT fntr_players_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT fntr_players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT fntr_players_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_russia.fntr_players_raw IS
    'Raw ttfr.ru /api/fntr/player/{id} global player profile payloads (strict superset of PLNT passports).';

-- ---------------------------------------------------------------------------
-- 3. Cooldowns & raw-only pending views
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW ingest_russia.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_russia.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_russia.ingest_runs AS s
          WHERE s.endpoint = r.endpoint
            AND s.entity_key = r.entity_key
            AND s.status = 'succeeded'
            AND (
                s.finished_at > r.finished_at
                OR (s.finished_at = r.finished_at AND s.run_id > r.run_id)
            )
      )
)
SELECT
    f.endpoint,
    f.entity_key,
    COUNT(*)::int AS failure_count,
    MAX(f.finished_at) AS last_failed_at,
    MAX(f.finished_at) + CASE
        WHEN COUNT(*) = 1 THEN interval '1 hour'
        WHEN COUNT(*) = 2 THEN interval '4 hours'
        WHEN COUNT(*) = 3 THEN interval '24 hours'
        ELSE interval '7 days'
    END AS retry_after
FROM recent_unrecovered_failures AS f
GROUP BY f.endpoint, f.entity_key;

COMMENT ON VIEW ingest_russia.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Russia (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_russia.plnt_results_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
)
SELECT
    pt.season_id,
    pt.league_id,
    pt.sex_id,
    pt.season_name,
    pt.season_start_year,
    pt.season_end_year,
    pt.league_name,
    pt.sex_name,
    pt.is_current_season,
    CASE
        WHEN r.season_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN pt.is_current_season THEN 'current_season_stale'::text
        WHEN b.today <= make_date(pt.season_end_year, 7, 15)
            THEN 'active_season_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_russia.plnt_targets AS pt
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.plnt_results_raw AS r
    ON r.season_id = pt.season_id
   AND r.league_id = pt.league_id
   AND r.sex_id = pt.sex_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_plnt_results'
   AND c.entity_key = (
       pt.season_id::text || ':' || pt.league_id::text || ':' || pt.sex_id::text
   )
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE pt.is_active
  AND (
      r.season_id IS NULL
      OR (
          r.received_count = 0
          AND (
              pt.is_current_season
              OR pt.season_end_year >= EXTRACT(YEAR FROM b.today)::integer
          )
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
      )
      OR (
          pt.is_current_season
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
      )
      OR (
          NOT pt.is_current_season
          AND b.today BETWEEN make_date(pt.season_start_year, 8, 1)
          AND make_date(pt.season_end_year, 7, 15)
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
      )
      OR (
          NOT pt.is_current_season
          AND b.today > make_date(pt.season_end_year, 7, 15)
          AND (r.fetched_at AT TIME ZONE 'UTC')::date <= make_date(pt.season_end_year, 7, 15)
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.plnt_results_pending IS
    'Active PLNT (season, league, sex) targets needing initial fetch, bounded empty retry, 12h current-season refresh, or post-season catch-up.';

CREATE OR REPLACE VIEW ingest_russia.fntr_championship_details_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
events_with_dates AS (
    SELECT
        et.championship_id,
        et.title,
        et.event_family,
        et.start_date,
        et.finish_date,
        COALESCE(et.start_date, et.arrival_date, et.finish_date) AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date
    FROM ingest_russia.fntr_event_targets AS et
    WHERE et.is_active
)
SELECT
    e.championship_id,
    e.title,
    e.event_family,
    e.start_date,
    e.finish_date,
    e.effective_start_date,
    e.effective_end_date,
    CASE
        WHEN r.championship_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= e.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM events_with_dates AS e
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_championship_details_raw AS r
    ON r.championship_id = e.championship_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_details'
   AND c.entity_key = e.championship_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE e.effective_start_date IS NOT NULL
  AND e.effective_start_date <= b.today + 7
  AND (
      r.championship_id IS NULL
      OR (
          r.received_count = 0
          AND e.effective_end_date IS NOT NULL
          AND (
              (
                  b.today <= e.effective_end_date + 30
                  AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
              )
              OR (
                  b.today > e.effective_end_date + 30
                  AND (r.fetched_at AT TIME ZONE 'UTC')::date <= e.effective_end_date + 30
              )
          )
      )
      OR (
          e.effective_end_date IS NOT NULL
          AND (
              (
                  b.today <= e.effective_end_date + 7
                  AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
              )
              OR (
                  b.today > e.effective_end_date + 7
                  AND (r.fetched_at AT TIME ZONE 'UTC')::date <= e.effective_end_date + 7
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_championship_details_pending IS
    'Active FNTR flagships within 7 days of start needing initial detail fetch, bounded empty retry, grace-window refresh, or stale catch-up.';

CREATE OR REPLACE VIEW ingest_russia.fntr_participants_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
active_disciplines AS (
    SELECT
        dt.championship_id,
        dt.discipline_id,
        dt.discipline_name,
        dt.discipline_kind,
        COALESCE(et.start_date, et.arrival_date, et.finish_date) AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date
    FROM ingest_russia.fntr_discipline_targets AS dt
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = dt.championship_id
       AND et.is_active
    WHERE dt.is_active
)
SELECT
    ad.championship_id,
    ad.discipline_id,
    ad.discipline_name,
    ad.discipline_kind,
    ad.effective_end_date,
    CASE
        WHEN r.championship_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= ad.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM active_disciplines AS ad
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_participants_raw AS r
    ON r.championship_id = ad.championship_id
   AND r.discipline_id = ad.discipline_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_participants'
   AND c.entity_key = ad.championship_id::text || ':' || ad.discipline_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    ad.effective_start_date IS NULL
    OR ad.effective_start_date <= b.today + 7
)
  AND (
      r.championship_id IS NULL
      OR (
          ad.effective_end_date IS NOT NULL
          AND (
              (
                  b.today <= ad.effective_end_date + 7
                  AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
              )
              OR (
                  b.today > ad.effective_end_date + 7
                  AND (r.fetched_at AT TIME ZONE 'UTC')::date <= ad.effective_end_date + 7
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_participants_pending IS
    'Active FNTR disciplines needing initial or event-window participant roster fetch.';

CREATE OR REPLACE VIEW ingest_russia.fntr_schedules_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
active_disciplines AS (
    SELECT
        dt.championship_id,
        dt.discipline_id,
        dt.discipline_kind,
        dt.has_group_stage,
        dt.final_stages,
        COALESCE(et.start_date, et.arrival_date, et.finish_date) AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date
    FROM ingest_russia.fntr_discipline_targets AS dt
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = dt.championship_id
       AND et.is_active
    WHERE dt.is_active
),
raw_stage_targets AS (
    SELECT
        ad.championship_id,
        ad.discipline_id,
        ad.discipline_kind,
        'group'::text AS stage_type,
        0 AS stage_id,
        ad.effective_start_date,
        ad.effective_end_date
    FROM active_disciplines AS ad
    WHERE ad.has_group_stage

    UNION ALL

    SELECT
        ad.championship_id,
        ad.discipline_id,
        ad.discipline_kind,
        'final'::text AS stage_type,
        CASE
            WHEN jsonb_typeof(st.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(st.value -> 'stage_id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(st.value ->> 'stage_id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(st.value ->> 'stage_id')::integer
        END AS stage_id,
        ad.effective_start_date,
        ad.effective_end_date
    FROM active_disciplines AS ad
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(ad.final_stages) = 'array' THEN ad.final_stages
            ELSE '[]'::jsonb
        END
    ) AS st (value)
),
distinct_stage_targets AS (
    SELECT DISTINCT
        rst.championship_id,
        rst.discipline_id,
        rst.discipline_kind,
        rst.stage_type,
        rst.stage_id,
        rst.effective_start_date,
        rst.effective_end_date
    FROM raw_stage_targets AS rst
    WHERE rst.stage_id IS NOT NULL
)
SELECT
    dst.championship_id,
    dst.discipline_id,
    dst.discipline_kind,
    dst.stage_type,
    dst.stage_id,
    dst.effective_end_date,
    CASE
        WHEN r.championship_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= dst.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_stage_targets AS dst
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_schedules_raw AS r
    ON r.championship_id = dst.championship_id
   AND r.discipline_id = dst.discipline_id
   AND r.stage_type = dst.stage_type
   AND r.stage_id = dst.stage_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_schedule'
   AND c.entity_key = (
       dst.championship_id::text
       || ':' || dst.discipline_id::text
       || ':' || dst.stage_type
       || ':' || dst.stage_id::text
   )
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    dst.effective_start_date IS NULL
    OR dst.effective_start_date <= b.today + 7
)
  AND (
      r.championship_id IS NULL
      OR (
          dst.effective_end_date IS NOT NULL
          AND (
              (
                  b.today <= dst.effective_end_date + 7
                  AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
              )
              OR (
                  b.today > dst.effective_end_date + 7
                  AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dst.effective_end_date + 7
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_schedules_pending IS
    'Active FNTR discipline group and final stage schedules needing fetch or event-window refresh.';

-- CRITICAL: strictly reads ONLY stage_type = 'final' schedules! Group-stage
-- game IDs live in separate upstream tables whose auto-increment IDs collide
-- with unrelated matches on /v2/game-page/{id}.
CREATE OR REPLACE VIEW ingest_russia.fntr_game_pages_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
final_rounds AS (
    SELECT
        sr.championship_id,
        sr.discipline_id,
        sr.stage_id,
        dt.discipline_kind,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date,
        rnd.value AS round_obj
    FROM ingest_russia.fntr_schedules_raw AS sr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = sr.championship_id
       AND dt.discipline_id = sr.discipline_id
       AND dt.is_active
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = sr.championship_id
       AND et.is_active
    CROSS JOIN LATERAL jsonb_array_elements(sr.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'table') = 'object'
             AND jsonb_typeof(elem.value -> 'table' -> 'sections') = 'array'
                THEN elem.value -> 'table' -> 'sections'
            ELSE '[]'::jsonb
        END
    ) AS sec (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sec.value) = 'object'
             AND jsonb_typeof(sec.value -> 'rounds') = 'array'
                THEN sec.value -> 'rounds'
            ELSE '[]'::jsonb
        END
    ) AS rnd (value)
    WHERE sr.stage_type = 'final'
      AND jsonb_typeof(rnd.value) = 'object'
),
extracted_games AS (
    -- Singles knockout matches: skip tour_skipped, missing players, or undecided winner
    SELECT
        CASE
            WHEN jsonb_typeof(g.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(g.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(g.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(g.value ->> 'id')::integer
        END AS game_id,
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id,
        fr.discipline_kind,
        fr.effective_end_date
    FROM final_rounds AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.round_obj -> 'games') = 'array'
                THEN fr.round_obj -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    WHERE fr.discipline_kind IN ('mens_singles', 'womens_singles')
      AND jsonb_typeof(g.value) = 'object'
      AND COALESCE(g.value -> 'tour_skipped', 'false'::jsonb) IS DISTINCT FROM 'true'::jsonb
      AND g.value -> 'player_a_id' IS NOT NULL
      AND g.value -> 'player_a_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'player_a_id', '')) <> ''
      AND g.value -> 'player_b_id' IS NOT NULL
      AND g.value -> 'player_b_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'player_b_id', '')) <> ''
      AND g.value -> 'winner_id' IS NOT NULL
      AND g.value -> 'winner_id' IS DISTINCT FROM 'null'::jsonb
      AND btrim(COALESCE(g.value ->> 'winner_id', '')) <> ''

    UNION ALL

    -- Team knockout rubbers: unpack series[].games[] and skip unplayed 0-0 / blank rubbers
    SELECT
        CASE
            WHEN jsonb_typeof(g.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(g.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(g.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(g.value ->> 'id')::integer
        END AS game_id,
        fr.championship_id,
        fr.discipline_id,
        fr.stage_id,
        fr.discipline_kind,
        fr.effective_end_date
    FROM final_rounds AS fr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(fr.round_obj -> 'series') = 'array'
                THEN fr.round_obj -> 'series'
            ELSE '[]'::jsonb
        END
    ) AS ser (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(ser.value) = 'object'
             AND COALESCE(ser.value -> 'tour_skipped', 'false'::jsonb)
                 IS DISTINCT FROM 'true'::jsonb
             AND jsonb_typeof(ser.value -> 'games') = 'array'
                THEN ser.value -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    WHERE fr.discipline_kind IN ('mens_team', 'womens_team')
      AND jsonb_typeof(g.value) = 'object'
      AND NOT (
          btrim(COALESCE(g.value ->> 'score_a', '')) IN ('', '0')
          AND btrim(COALESCE(g.value ->> 'score_b', '')) IN ('', '0')
      )
),
distinct_games AS (
    SELECT DISTINCT ON (eg.game_id)
        eg.game_id,
        eg.championship_id,
        eg.discipline_id,
        eg.stage_id,
        eg.discipline_kind,
        eg.effective_end_date
    FROM extracted_games AS eg
    WHERE eg.game_id IS NOT NULL
    ORDER BY
        eg.game_id,
        eg.effective_end_date DESC NULLS LAST,
        eg.championship_id DESC,
        eg.discipline_id DESC,
        eg.stage_id DESC
)
SELECT
    dg.game_id,
    dg.championship_id,
    dg.discipline_id,
    dg.stage_id,
    dg.discipline_kind,
    dg.effective_end_date,
    CASE
        WHEN r.game_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= dg.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_games AS dg
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_game_pages_raw AS r
    ON r.game_id = dg.game_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_game_page'
   AND c.entity_key = dg.game_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.game_id IS NULL
    OR (
        dg.effective_end_date IS NOT NULL
        AND (
            (
                b.today <= dg.effective_end_date + 7
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
            )
            OR (
                b.today > dg.effective_end_date + 7
                AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dg.effective_end_date + 7
            )
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_game_pages_pending IS
    'Played stage=final FNTR singles matches and team rubbers needing /v2/game-page/{id} fetch (never reads stage=group).';

-- Branches on discipline_kind so team disciplines read competitors[].id
-- (global player IDs) rather than top-level team ids. Aggregates MAX end date
-- per (player_id, year) so later events in the same calendar year re-queue.
CREATE OR REPLACE VIEW ingest_russia.fntr_player_meetings_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
group_participants AS (
    SELECT
        pr.championship_id,
        pr.discipline_id,
        dt.discipline_kind,
        EXTRACT(
            YEAR FROM COALESCE(et.start_date, et.finish_date, et.arrival_date)
        )::integer AS event_year,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS effective_end_date,
        pr.payload
    FROM ingest_russia.fntr_participants_raw AS pr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = pr.championship_id
       AND dt.discipline_id = pr.discipline_id
       AND dt.is_active
       AND dt.has_group_stage
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = pr.championship_id
       AND et.is_active
    WHERE COALESCE(et.start_date, et.finish_date, et.arrival_date) IS NOT NULL
),
extracted_players AS (
    SELECT
        gp.championship_id,
        gp.event_year,
        gp.effective_end_date,
        CASE
            WHEN jsonb_typeof(elem.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(elem.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(elem.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(elem.value ->> 'id')::integer
        END AS player_id
    FROM group_participants AS gp
    CROSS JOIN LATERAL jsonb_array_elements(gp.payload) AS elem (value)
    WHERE gp.discipline_kind IN ('mens_singles', 'womens_singles')

    UNION ALL

    SELECT
        gp.championship_id,
        gp.event_year,
        gp.effective_end_date,
        CASE
            WHEN jsonb_typeof(comp.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(comp.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(comp.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(comp.value ->> 'id')::integer
        END AS player_id
    FROM group_participants AS gp
    CROSS JOIN LATERAL jsonb_array_elements(gp.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'competitors') = 'array'
                THEN elem.value -> 'competitors'
            ELSE '[]'::jsonb
        END
    ) AS comp (value)
    WHERE gp.discipline_kind IN ('mens_team', 'womens_team')
),
player_years AS (
    SELECT
        ep.player_id,
        ep.event_year AS year,
        MAX(ep.effective_end_date) AS max_effective_end_date,
        COUNT(DISTINCT ep.championship_id)::integer AS group_event_count
    FROM extracted_players AS ep
    WHERE ep.player_id IS NOT NULL
      AND ep.event_year BETWEEN 2018 AND 2100
    GROUP BY ep.player_id, ep.event_year
)
SELECT
    py.player_id,
    py.year,
    py.max_effective_end_date,
    py.group_event_count,
    CASE
        WHEN r.player_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= py.max_effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM player_years AS py
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_player_meetings_raw AS r
    ON r.player_id = py.player_id
   AND r.year = py.year
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_player_meetings'
   AND c.entity_key = py.player_id::text || ':' || py.year::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.player_id IS NULL
    OR (
        py.max_effective_end_date IS NOT NULL
        AND (
            (
                b.today <= py.max_effective_end_date + 7
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
            )
            OR (
                b.today > py.max_effective_end_date + 7
                AND (r.fetched_at AT TIME ZONE 'UTC')::date <= py.max_effective_end_date + 7
            )
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_player_meetings_pending IS
    'Global (player_id, year) pairs for active FNTR group-stage disciplines needing /player/{id}/meetings?year={YYYY} fetch or same-year refresh.';

CREATE OR REPLACE VIEW ingest_russia.fntr_players_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
plnt_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(side.player_obj) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(side.player_obj -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(side.player_obj ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(side.player_obj ->> 'id')::integer
        END AS player_id,
        CASE
            WHEN pt.is_current_season THEN b.today
            ELSE make_date(pt.season_end_year, 6, 30)
        END AS activity_date
    FROM ingest_russia.plnt_results_raw AS pr
    INNER JOIN ingest_russia.plnt_targets AS pt
        ON pt.season_id = pr.season_id
       AND pt.league_id = pr.league_id
       AND pt.sex_id = pr.sex_id
       AND pt.is_active
    CROSS JOIN bounds AS b
    CROSS JOIN LATERAL jsonb_each(
        CASE
            WHEN jsonb_typeof(pr.payload -> 'results') = 'object'
                THEN pr.payload -> 'results'
            ELSE '{}'::jsonb
        END
    ) AS day_kv (date_key, ties)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(day_kv.ties) = 'array' THEN day_kv.ties
            ELSE '[]'::jsonb
        END
    ) AS tie (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(tie.value) = 'object'
             AND jsonb_typeof(tie.value -> 'games') = 'array'
                THEN tie.value -> 'games'
            ELSE '[]'::jsonb
        END
    ) AS g (value)
    CROSS JOIN LATERAL (
        VALUES
            (g.value -> 'player_a'),
            (g.value -> 'player_b')
    ) AS side (player_obj)
    WHERE jsonb_typeof(g.value) = 'object'
),
participant_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(elem.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(elem.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(elem.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(elem.value ->> 'id')::integer
        END AS player_id,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS activity_date
    FROM ingest_russia.fntr_participants_raw AS pr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = pr.championship_id
       AND dt.discipline_id = pr.discipline_id
       AND dt.is_active
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = pr.championship_id
       AND et.is_active
    CROSS JOIN LATERAL jsonb_array_elements(pr.payload) AS elem (value)
    WHERE dt.discipline_kind IN ('mens_singles', 'womens_singles')

    UNION ALL

    SELECT
        CASE
            WHEN jsonb_typeof(comp.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(comp.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(comp.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(comp.value ->> 'id')::integer
        END AS player_id,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS activity_date
    FROM ingest_russia.fntr_participants_raw AS pr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = pr.championship_id
       AND dt.discipline_id = pr.discipline_id
       AND dt.is_active
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = pr.championship_id
       AND et.is_active
    CROSS JOIN LATERAL jsonb_array_elements(pr.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'competitors') = 'array'
                THEN elem.value -> 'competitors'
            ELSE '[]'::jsonb
        END
    ) AS comp (value)
    WHERE dt.discipline_kind IN ('mens_team', 'womens_team')
),
game_page_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(p.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(p.value -> 'id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(p.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(p.value ->> 'id')::integer
        END AS player_id,
        CASE
            WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
                THEN GREATEST(et.start_date, et.finish_date)
            ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
        END AS activity_date
    FROM ingest_russia.fntr_game_pages_raw AS gp
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = gp.championship_id
       AND dt.discipline_id = gp.discipline_id
       AND dt.is_active
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = gp.championship_id
       AND et.is_active
    CROSS JOIN LATERAL (
        SELECT sa.value
        FROM jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(gp.payload -> 'players') = 'object'
                 AND jsonb_typeof(gp.payload -> 'players' -> 'side_a') = 'array'
                    THEN gp.payload -> 'players' -> 'side_a'
                ELSE '[]'::jsonb
            END
        ) AS sa (value)
        UNION ALL
        SELECT sb.value
        FROM jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(gp.payload -> 'players') = 'object'
                 AND jsonb_typeof(gp.payload -> 'players' -> 'side_b') = 'array'
                    THEN gp.payload -> 'players' -> 'side_b'
                ELSE '[]'::jsonb
            END
        ) AS sb (value)
    ) AS p (value)
),
all_player_refs AS (
    SELECT
        player_id,
        activity_date
    FROM plnt_players
    UNION ALL
    SELECT
        player_id,
        activity_date
    FROM participant_players
    UNION ALL
    SELECT
        player_id,
        activity_date
    FROM game_page_players
),
distinct_players AS (
    SELECT
        ap.player_id,
        MAX(ap.activity_date) AS latest_activity_date
    FROM all_player_refs AS ap
    WHERE ap.player_id IS NOT NULL
    GROUP BY ap.player_id
)
SELECT
    dp.player_id,
    dp.latest_activity_date,
    CASE
        WHEN r.player_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        ELSE 'refresh_90d'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_players AS dp
CROSS JOIN bounds AS b
LEFT JOIN ingest_russia.fntr_players_raw AS r
    ON r.player_id = dp.player_id
LEFT JOIN ingest_russia.ingest_run_cooldowns AS c
    ON c.endpoint = 'russia_fntr_player'
   AND c.entity_key = dp.player_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.player_id IS NULL
    OR (
        r.received_count = 0
        AND dp.latest_activity_date IS NOT NULL
        AND dp.latest_activity_date >= b.today - 365
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR (
        dp.latest_activity_date IS NOT NULL
        AND dp.latest_activity_date >= b.today - 365
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '90 days'
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_russia.fntr_players_pending IS
    'Distinct global FNTR player_ids across PLNT results, FNTR participants, and FNTR final game pages needing initial or 90-day profile fetch.';
