-- South Korea senior table tennis competitions (KSOC result.sports.or.kr/TT/
-- + KTTP www.kttp.kr) raw ingestion schema. Self-bootstrapping under
-- ingest_korea (ADR 0012), deriving scrape eligibility strictly from raw
-- tables + ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_korea;

COMMENT ON SCHEMA ingest_korea IS
    'Raw JSONB payloads, targets, run history, and pending views for South Korea (KSOC + KTTP) ingestion.';

CREATE TABLE IF NOT EXISTS ingest_korea.ingest_runs (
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
    ON ingest_korea.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_korea.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_korea.ingest_runs IS
    'Append-only Korea fetch attempt history for audit trails and cooldown backoff.';

-- ---------------------------------------------------------------------------
-- 1. KSOC (result.sports.or.kr/TT/)
-- ---------------------------------------------------------------------------

-- Intentionally omit an end_date >= start_date CHECK constraint; pending
-- views normalize inverted upstream dates with LEAST/GREATEST.
CREATE TABLE IF NOT EXISTS ingest_korea.ksoc_event_targets (
    to_cd text NOT NULL,
    event_name_ko text NOT NULL,
    competition_family text NOT NULL,
    edition_number integer,
    is_finals_split boolean NOT NULL DEFAULT FALSE,
    start_date date,
    end_date date,
    venue_ko text,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    raw_row jsonb NOT NULL DEFAULT '{}'::jsonb,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ksoc_event_targets_pkey PRIMARY KEY (to_cd),
    CONSTRAINT ksoc_event_targets_to_cd_check CHECK (to_cd ~ '^[0-9]{6,16}$'),
    CONSTRAINT ksoc_event_targets_name_check CHECK (btrim(event_name_ko) <> ''),
    CONSTRAINT ksoc_event_targets_family_check CHECK (
        competition_family IN (
            'nationals',
            'jongbyeol',
            'presidents_cup',
            'national_sports_festival',
            'trials',
            'corporate',
            'excluded'
        )
    ),
    CONSTRAINT ksoc_event_targets_edition_check CHECK (
        edition_number IS NULL OR edition_number > 0
    ),
    CONSTRAINT ksoc_event_targets_venue_check CHECK (
        venue_ko IS NULL OR btrim(venue_ko) <> ''
    ),
    CONSTRAINT ksoc_event_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    ),
    CONSTRAINT ksoc_event_targets_raw_check CHECK (
        jsonb_typeof(raw_row) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS ksoc_event_targets_family_idx
    ON ingest_korea.ksoc_event_targets (competition_family, start_date DESC);

COMMENT ON TABLE ingest_korea.ksoc_event_targets IS
    'Discovered KSOC table tennis tournaments from INF201.do with family classification and active/exclusion state.';

CREATE TABLE IF NOT EXISTS ingest_korea.ksoc_division_targets (
    to_cd text NOT NULL,
    kind_cd text NOT NULL,
    detail_class_cd text NOT NULL,
    division_name_ko text NOT NULL,
    gender text,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    raw_division jsonb NOT NULL DEFAULT '{}'::jsonb,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ksoc_division_targets_pkey PRIMARY KEY (
        to_cd,
        kind_cd,
        detail_class_cd
    ),
    CONSTRAINT ksoc_division_targets_event_fk FOREIGN KEY (to_cd)
        REFERENCES ingest_korea.ksoc_event_targets (to_cd),
    CONSTRAINT ksoc_division_targets_kind_check CHECK (btrim(kind_cd) <> ''),
    CONSTRAINT ksoc_division_targets_detail_check CHECK (
        btrim(detail_class_cd) <> ''
    ),
    CONSTRAINT ksoc_division_targets_name_check CHECK (
        btrim(division_name_ko) <> ''
    ),
    CONSTRAINT ksoc_division_targets_gender_check CHECK (
        gender IS NULL OR gender IN ('M', 'F')
    ),
    CONSTRAINT ksoc_division_targets_senior_singles_check CHECK (
        (
            is_active
            AND detail_class_cd IN ('09A11', '09B11', '09311', '09611')
            AND gender IN ('M', 'F')
        )
        OR NOT is_active
    ),
    CONSTRAINT ksoc_division_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    ),
    CONSTRAINT ksoc_division_targets_raw_check CHECK (
        jsonb_typeof(raw_division) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS ksoc_division_targets_active_idx
    ON ingest_korea.ksoc_division_targets (to_cd, detail_class_cd)
    WHERE is_active;

COMMENT ON TABLE ingest_korea.ksoc_division_targets IS
    'Discovered KSOC divisions from INF202.do + selectDetailClassCdListAjax.do; strictly activates senior singles (09A11/09B11/09311/09611).';

CREATE TABLE IF NOT EXISTS ingest_korea.ksoc_schedules_raw (
    to_cd text NOT NULL,
    kind_cd text NOT NULL,
    detail_class_cd text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ksoc_schedules_raw_pkey PRIMARY KEY (
        to_cd,
        kind_cd,
        detail_class_cd
    ),
    CONSTRAINT ksoc_schedules_raw_division_fk FOREIGN KEY (
        to_cd,
        kind_cd,
        detail_class_cd
    )
        REFERENCES ingest_korea.ksoc_division_targets (
            to_cd,
            kind_cd,
            detail_class_cd
        ),
    CONSTRAINT ksoc_schedules_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT ksoc_schedules_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT ksoc_schedules_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_korea.ksoc_schedules_raw IS
    'Parsed INF301.do division match lists and SearchVO state keyed by (to_cd, kind_cd, detail_class_cd).';

CREATE TABLE IF NOT EXISTS ingest_korea.ksoc_matches_raw (
    to_cd text NOT NULL,
    detail_class_cd text NOT NULL,
    gubun text NOT NULL,
    match_slot_key text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ksoc_matches_raw_pkey PRIMARY KEY (
        to_cd,
        detail_class_cd,
        gubun,
        match_slot_key
    ),
    CONSTRAINT ksoc_matches_raw_event_fk FOREIGN KEY (to_cd)
        REFERENCES ingest_korea.ksoc_event_targets (to_cd),
    CONSTRAINT ksoc_matches_raw_gubun_check CHECK (gubun IN ('T', 'L')),
    CONSTRAINT ksoc_matches_raw_slot_check CHECK (
        btrim(match_slot_key) <> '' AND position('|' IN match_slot_key) = 0
    ),
    CONSTRAINT ksoc_matches_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT ksoc_matches_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT ksoc_matches_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS ksoc_matches_raw_event_div_idx
    ON ingest_korea.ksoc_matches_raw (to_cd, detail_class_cd);

COMMENT ON TABLE ingest_korea.ksoc_matches_raw IS
    'Parsed INF306.do match scorecards (div.pcView only) with persistent 12-digit KSOC athlete idNo and per-game points.';

CREATE TABLE IF NOT EXISTS ingest_korea.ksoc_rosters_raw (
    to_cd text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ksoc_rosters_raw_pkey PRIMARY KEY (to_cd),
    CONSTRAINT ksoc_rosters_raw_event_fk FOREIGN KEY (to_cd)
        REFERENCES ingest_korea.ksoc_event_targets (to_cd),
    CONSTRAINT ksoc_rosters_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT ksoc_rosters_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT ksoc_rosters_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_korea.ksoc_rosters_raw IS
    'Parsed INF302.do full-tournament athlete rosters deduplicated by 12-digit KSOC idNo.';

-- ---------------------------------------------------------------------------
-- 2. KTTP (www.kttp.kr)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_korea.kttp_competition_targets (
    competition_key text NOT NULL,
    competition_num integer NOT NULL,
    competition_type text NOT NULL,
    competition_year integer NOT NULL,
    competition_name_ko text NOT NULL,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    raw_competition jsonb NOT NULL DEFAULT '{}'::jsonb,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT kttp_competition_targets_pkey PRIMARY KEY (competition_key),
    CONSTRAINT kttp_competition_targets_key_check CHECK (
        competition_key ~ '^[1-9][0-9]{0,8}-[LT]$'
    ),
    CONSTRAINT kttp_competition_targets_num_check CHECK (competition_num > 0),
    CONSTRAINT kttp_competition_targets_type_check CHECK (
        competition_type IN ('L', 'T')
    ),
    CONSTRAINT kttp_competition_targets_key_match_check CHECK (
        competition_key = competition_num::text || '-' || competition_type
    ),
    CONSTRAINT kttp_competition_targets_year_check CHECK (
        competition_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT kttp_competition_targets_name_check CHECK (
        btrim(competition_name_ko) <> ''
    ),
    CONSTRAINT kttp_competition_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    ),
    CONSTRAINT kttp_competition_targets_raw_check CHECK (
        jsonb_typeof(raw_competition) = 'object'
    )
);

CREATE INDEX IF NOT EXISTS kttp_competition_targets_year_idx
    ON ingest_korea.kttp_competition_targets (
        competition_year DESC,
        competition_num DESC
    );

COMMENT ON TABLE ingest_korea.kttp_competition_targets IS
    'Discovered KTTP competitions from get_competition.php with pipe-free keys (<num>-<L|T>); test competitions are deactivated.';

CREATE TABLE IF NOT EXISTS ingest_korea.kttp_results_raw (
    competition_key text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT kttp_results_raw_pkey PRIMARY KEY (competition_key),
    CONSTRAINT kttp_results_raw_comp_fk FOREIGN KEY (competition_key)
        REFERENCES ingest_korea.kttp_competition_targets (competition_key),
    CONSTRAINT kttp_results_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT kttp_results_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT kttp_results_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_korea.kttp_results_raw IS
    'Parsed KTTP bo_table=cp_result per-competition card payloads and tournament_id division maps.';

CREATE TABLE IF NOT EXISTS ingest_korea.kttp_team_rosters_raw (
    snapshot_year integer NOT NULL,
    team_id integer NOT NULL,
    gender text NOT NULL,
    team_name_ko text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT kttp_team_rosters_raw_pkey PRIMARY KEY (snapshot_year, team_id),
    CONSTRAINT kttp_team_rosters_raw_year_check CHECK (
        snapshot_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT kttp_team_rosters_raw_team_id_check CHECK (team_id > 0),
    CONSTRAINT kttp_team_rosters_raw_gender_check CHECK (gender IN ('M', 'F')),
    CONSTRAINT kttp_team_rosters_raw_team_name_check CHECK (
        btrim(team_name_ko) <> ''
    ),
    CONSTRAINT kttp_team_rosters_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT kttp_team_rosters_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT kttp_team_rosters_raw_received_count_check CHECK (
        received_count >= 0
    )
);

COMMENT ON TABLE ingest_korea.kttp_team_rosters_raw IS
    'Yearly snapshots of KTTP team player rosters (skipping coaches) preserving historical club affiliations across transfers.';

CREATE TABLE IF NOT EXISTS ingest_korea.kttp_players_raw (
    wr_id integer NOT NULL,
    team_id integer NOT NULL,
    gender text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT kttp_players_raw_pkey PRIMARY KEY (wr_id),
    CONSTRAINT kttp_players_raw_wr_id_check CHECK (wr_id > 0),
    CONSTRAINT kttp_players_raw_team_id_check CHECK (team_id > 0),
    CONSTRAINT kttp_players_raw_gender_check CHECK (gender IN ('M', 'F')),
    CONSTRAINT kttp_players_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT kttp_players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT kttp_players_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_korea.kttp_players_raw IS
    'Parsed KTTP athlete bio profiles (info-table: DOB, height, alma mater, playing style, equipment) keyed by wr_id.';

-- ---------------------------------------------------------------------------
-- 3. Cooldowns & raw-only pending views
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW ingest_korea.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_korea.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_korea.ingest_runs AS s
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

COMMENT ON VIEW ingest_korea.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Korea (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_korea.ksoc_divisions_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
events_with_dates AS (
    SELECT
        et.to_cd,
        et.event_name_ko,
        et.competition_family,
        et.start_date,
        et.end_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN LEAST(et.start_date, et.end_date)
            ELSE COALESCE(et.start_date, et.end_date)
        END AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN GREATEST(et.start_date, et.end_date)
            ELSE COALESCE(et.end_date, et.start_date)
        END AS effective_end_date
    FROM ingest_korea.ksoc_event_targets AS et
    WHERE et.is_active
),
division_stats AS (
    SELECT
        dt.to_cd,
        COUNT(*) FILTER (WHERE dt.is_active)::integer AS active_division_count,
        MAX(dt.updated_at) AS fetched_at
    FROM ingest_korea.ksoc_division_targets AS dt
    GROUP BY dt.to_cd
),
recent_empty_success AS (
    SELECT DISTINCT r.entity_key AS to_cd
    FROM ingest_korea.ingest_runs AS r
    WHERE r.endpoint = 'korea_ksoc_divisions'
      AND r.status = 'succeeded'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '12 hours'
)
SELECT
    e.to_cd,
    e.event_name_ko,
    e.competition_family,
    e.effective_start_date,
    e.effective_end_date,
    CASE
        WHEN ds.to_cd IS NULL THEN 'new'::text
        WHEN ds.active_division_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= e.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    ds.fetched_at,
    ds.active_division_count AS previous_received_count
FROM events_with_dates AS e
CROSS JOIN bounds AS b
LEFT JOIN division_stats AS ds
    ON ds.to_cd = e.to_cd
LEFT JOIN recent_empty_success AS res
    ON res.to_cd = e.to_cd
LEFT JOIN ingest_korea.ingest_run_cooldowns AS c
    ON c.endpoint = 'korea_ksoc_divisions'
   AND c.entity_key = e.to_cd
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    e.effective_start_date IS NULL
    OR e.effective_start_date <= b.today + 7
)
  AND (
      (ds.to_cd IS NULL AND res.to_cd IS NULL)
      OR (
          ds.to_cd IS NOT NULL
          AND e.effective_end_date IS NOT NULL
          AND (
              (
                  b.today <= e.effective_end_date + 7
                  AND ds.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
              )
              OR (
                  b.today > e.effective_end_date + 7
                  AND (ds.fetched_at AT TIME ZONE 'UTC')::date <= e.effective_end_date + 7
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_korea.ksoc_divisions_pending IS
    'Active KSOC tournaments needing INF202.do + selectDetailClassCdListAjax.do division discovery or event-window refresh.';

CREATE OR REPLACE VIEW ingest_korea.ksoc_schedules_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
active_divisions AS (
    SELECT
        dt.to_cd,
        dt.kind_cd,
        dt.detail_class_cd,
        dt.division_name_ko,
        dt.gender,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN LEAST(et.start_date, et.end_date)
            ELSE COALESCE(et.start_date, et.end_date)
        END AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN GREATEST(et.start_date, et.end_date)
            ELSE COALESCE(et.end_date, et.start_date)
        END AS effective_end_date
    FROM ingest_korea.ksoc_division_targets AS dt
    INNER JOIN ingest_korea.ksoc_event_targets AS et
        ON et.to_cd = dt.to_cd
       AND et.is_active
    WHERE dt.is_active
)
SELECT
    ad.to_cd,
    ad.kind_cd,
    ad.detail_class_cd,
    ad.division_name_ko,
    ad.gender,
    ad.effective_start_date,
    ad.effective_end_date,
    CASE
        WHEN r.to_cd IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= ad.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM active_divisions AS ad
CROSS JOIN bounds AS b
LEFT JOIN ingest_korea.ksoc_schedules_raw AS r
    ON r.to_cd = ad.to_cd
   AND r.kind_cd = ad.kind_cd
   AND r.detail_class_cd = ad.detail_class_cd
LEFT JOIN ingest_korea.ingest_run_cooldowns AS c
    ON c.endpoint = 'korea_ksoc_schedule'
   AND c.entity_key = ad.to_cd || ':' || ad.kind_cd || ':' || ad.detail_class_cd
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    ad.effective_start_date IS NULL
    OR ad.effective_start_date <= b.today + 7
)
  AND (
      r.to_cd IS NULL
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

COMMENT ON VIEW ingest_korea.ksoc_schedules_pending IS
    'Active KSOC senior singles divisions needing INF301.do schedule fetch or event-window refresh.';

CREATE OR REPLACE VIEW ingest_korea.ksoc_matches_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
schedule_matches AS (
    SELECT
        sr.to_cd,
        sr.kind_cd,
        sr.detail_class_cd,
        btrim(m.value ->> 'gubun') AS gubun,
        btrim(m.value ->> 'match_slot_key') AS match_slot_key,
        COALESCE(NULLIF(btrim(m.value ->> 'pcnt_gbn'), ''), 'I') AS pcnt_gbn,
        NULLIF(btrim(COALESCE(m.value ->> 'rh_cd', '')), '') AS rh_cd,
        NULLIF(btrim(COALESCE(m.value ->> 'nsl_round', '')), '') AS nsl_round,
        NULLIF(btrim(COALESCE(m.value ->> 'group_cd', '')), '') AS group_cd,
        NULLIF(btrim(COALESCE(m.value ->> 'game_cd', '')), '') AS game_cd,
        NULLIF(btrim(COALESCE(m.value ->> 'round_label_ko', '')), '') AS round_label_ko,
        CASE
            WHEN jsonb_typeof(sr.payload -> 'search_vo') = 'object'
                THEN sr.payload -> 'search_vo'
            ELSE '{}'::jsonb
        END AS search_vo,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN LEAST(et.start_date, et.end_date)
            ELSE COALESCE(et.start_date, et.end_date)
        END AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN GREATEST(et.start_date, et.end_date)
            ELSE COALESCE(et.end_date, et.start_date)
        END AS effective_end_date
    FROM ingest_korea.ksoc_schedules_raw AS sr
    INNER JOIN ingest_korea.ksoc_division_targets AS dt
        ON dt.to_cd = sr.to_cd
       AND dt.kind_cd = sr.kind_cd
       AND dt.detail_class_cd = sr.detail_class_cd
       AND dt.is_active
    INNER JOIN ingest_korea.ksoc_event_targets AS et
        ON et.to_cd = sr.to_cd
       AND et.is_active
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(sr.payload -> 'matches') = 'array'
                THEN sr.payload -> 'matches'
            ELSE '[]'::jsonb
        END
    ) AS m (value)
    WHERE jsonb_typeof(m.value) = 'object'
      AND COALESCE(m.value -> 'is_unplayed_stub', 'false'::jsonb)
          IS DISTINCT FROM 'true'::jsonb
      AND btrim(COALESCE(m.value ->> 'gubun', '')) IN ('T', 'L')
      AND btrim(COALESCE(m.value ->> 'match_slot_key', '')) <> ''
      AND position('|' IN btrim(COALESCE(m.value ->> 'match_slot_key', ''))) = 0
      AND (
          (
              btrim(COALESCE(m.value ->> 'gubun', '')) = 'T'
              AND NULLIF(btrim(COALESCE(m.value ->> 'rh_cd', '')), '') IS NOT NULL
          )
          OR (
              btrim(COALESCE(m.value ->> 'gubun', '')) = 'L'
              AND NULLIF(btrim(COALESCE(m.value ->> 'nsl_round', '')), '') IS NOT NULL
              AND NULLIF(btrim(COALESCE(m.value ->> 'group_cd', '')), '') IS NOT NULL
              AND NULLIF(btrim(COALESCE(m.value ->> 'game_cd', '')), '') IS NOT NULL
          )
      )
),
distinct_matches AS (
    SELECT DISTINCT ON (
        sm.to_cd,
        sm.detail_class_cd,
        sm.gubun,
        sm.match_slot_key
    )
        sm.to_cd,
        sm.kind_cd,
        sm.detail_class_cd,
        sm.gubun,
        sm.match_slot_key,
        sm.pcnt_gbn,
        sm.rh_cd,
        sm.nsl_round,
        sm.group_cd,
        sm.game_cd,
        sm.round_label_ko,
        sm.search_vo,
        sm.effective_start_date,
        sm.effective_end_date
    FROM schedule_matches AS sm
    ORDER BY
        sm.to_cd ASC,
        sm.detail_class_cd ASC,
        sm.gubun ASC,
        sm.match_slot_key ASC,
        sm.kind_cd ASC
)
SELECT
    dm.to_cd,
    dm.kind_cd,
    dm.detail_class_cd,
    dm.gubun,
    dm.match_slot_key,
    dm.pcnt_gbn,
    dm.rh_cd,
    dm.nsl_round,
    dm.group_cd,
    dm.game_cd,
    dm.round_label_ko,
    dm.search_vo,
    dm.effective_start_date,
    dm.effective_end_date,
    CASE
        WHEN r.to_cd IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= dm.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_matches AS dm
CROSS JOIN bounds AS b
LEFT JOIN ingest_korea.ksoc_matches_raw AS r
    ON r.to_cd = dm.to_cd
   AND r.detail_class_cd = dm.detail_class_cd
   AND r.gubun = dm.gubun
   AND r.match_slot_key = dm.match_slot_key
LEFT JOIN ingest_korea.ingest_run_cooldowns AS c
    ON c.endpoint = 'korea_ksoc_match'
   AND c.entity_key = (
       dm.to_cd
       || ':' || dm.detail_class_cd
       || ':' || dm.gubun
       || ':' || dm.match_slot_key
   )
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    dm.effective_start_date IS NULL
    OR dm.effective_start_date <= b.today + 7
)
  AND (
      r.to_cd IS NULL
      OR (
          dm.effective_end_date IS NOT NULL
          AND (
              (
                  b.today <= dm.effective_end_date + 7
                  AND r.fetched_at < CURRENT_TIMESTAMP - interval '12 hours'
              )
              OR (
                  b.today > dm.effective_end_date + 7
                  AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dm.effective_end_date + 7
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_korea.ksoc_matches_pending IS
    'Played KSOC senior singles matches (excluding unplayed stubs) needing INF306.do scorecard fetch or event-window refresh.';

CREATE OR REPLACE VIEW ingest_korea.ksoc_rosters_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
events_with_dates AS (
    SELECT
        et.to_cd,
        et.event_name_ko,
        et.competition_family,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN LEAST(et.start_date, et.end_date)
            ELSE COALESCE(et.start_date, et.end_date)
        END AS effective_start_date,
        CASE
            WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
                THEN GREATEST(et.start_date, et.end_date)
            ELSE COALESCE(et.end_date, et.start_date)
        END AS effective_end_date
    FROM ingest_korea.ksoc_event_targets AS et
    WHERE et.is_active
)
SELECT
    e.to_cd,
    e.event_name_ko,
    e.competition_family,
    e.effective_start_date,
    e.effective_end_date,
    CASE
        WHEN r.to_cd IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN b.today <= e.effective_end_date + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM events_with_dates AS e
CROSS JOIN bounds AS b
LEFT JOIN ingest_korea.ksoc_rosters_raw AS r
    ON r.to_cd = e.to_cd
LEFT JOIN ingest_korea.ingest_run_cooldowns AS c
    ON c.endpoint = 'korea_ksoc_roster'
   AND c.entity_key = e.to_cd
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    e.effective_start_date IS NULL
    OR e.effective_start_date <= b.today + 7
)
  AND (
      r.to_cd IS NULL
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

COMMENT ON VIEW ingest_korea.ksoc_rosters_pending IS
    'Active KSOC tournaments needing INF302.do full-tournament roster fetch or event-window refresh.';

CREATE OR REPLACE VIEW ingest_korea.kttp_results_pending AS
WITH bounds AS (
    SELECT
        (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today,
        EXTRACT(YEAR FROM (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'))::integer AS current_utc_year
)
SELECT
    kt.competition_key,
    kt.competition_num,
    kt.competition_type,
    kt.competition_year,
    kt.competition_name_ko,
    CASE
        WHEN r.competition_key IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN kt.competition_year >= b.current_utc_year THEN 'current_year_stale'::text
        WHEN b.today <= make_date(kt.competition_year + 1, 1, 7)
            THEN 'grace_window'::text
        ELSE 'stale_after_year_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_korea.kttp_competition_targets AS kt
CROSS JOIN bounds AS b
LEFT JOIN ingest_korea.kttp_results_raw AS r
    ON r.competition_key = kt.competition_key
LEFT JOIN ingest_korea.ingest_run_cooldowns AS c
    ON c.endpoint = 'korea_kttp_results'
   AND c.entity_key = kt.competition_key
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE kt.is_active
  AND (
      r.competition_key IS NULL
      OR (
          kt.competition_year >= b.current_utc_year
          AND r.fetched_at < CURRENT_TIMESTAMP - interval '6 hours'
      )
      OR (
          kt.competition_year < b.current_utc_year
          AND (
              (
                  b.today <= make_date(kt.competition_year + 1, 1, 7)
                  AND r.fetched_at < CURRENT_TIMESTAMP - interval '6 hours'
              )
              OR (
                  b.today > make_date(kt.competition_year + 1, 1, 7)
                  AND (r.fetched_at AT TIME ZONE 'UTC')::date
                      <= make_date(kt.competition_year + 1, 1, 7)
              )
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_korea.kttp_results_pending IS
    'Active KTTP competitions needing cp_result fetch: current-year stops re-poll every 6h; prior years settle after Jan 7 UTC of the following year.';

CREATE OR REPLACE VIEW ingest_korea.kttp_players_pending AS
WITH roster_players AS (
    SELECT
        CASE
            WHEN jsonb_typeof(p.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(p.value -> 'wr_id'), '') NOT IN ('number', 'string')
                THEN NULL
            WHEN btrim(p.value ->> 'wr_id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(p.value ->> 'wr_id')::integer
        END AS wr_id,
        tr.team_id,
        tr.gender,
        tr.snapshot_year,
        tr.fetched_at
    FROM ingest_korea.kttp_team_rosters_raw AS tr
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(tr.payload -> 'players') = 'array'
                THEN tr.payload -> 'players'
            ELSE '[]'::jsonb
        END
    ) AS p (value)
),
distinct_players AS (
    SELECT DISTINCT ON (rp.wr_id)
        rp.wr_id,
        rp.team_id,
        rp.gender,
        rp.snapshot_year AS latest_snapshot_year
    FROM roster_players AS rp
    WHERE rp.wr_id IS NOT NULL
    ORDER BY
        rp.wr_id ASC,
        rp.snapshot_year DESC,
        rp.fetched_at DESC,
        rp.team_id DESC
)
SELECT
    dp.wr_id,
    dp.team_id,
    dp.gender,
    dp.latest_snapshot_year,
    CASE
        WHEN r.wr_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        ELSE 'refresh_90d'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_players AS dp
LEFT JOIN ingest_korea.kttp_players_raw AS r
    ON r.wr_id = dp.wr_id
LEFT JOIN ingest_korea.ingest_run_cooldowns AS c
    ON c.endpoint = 'korea_kttp_player'
   AND c.entity_key = dp.wr_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.wr_id IS NULL
    OR (
        r.received_count = 0
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR r.fetched_at < CURRENT_TIMESTAMP - interval '90 days'
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_korea.kttp_players_pending IS
    'Distinct KTTP player wr_ids from kttp_team_rosters_raw needing initial, 24h empty-retry, or 90-day profile fetch.';
