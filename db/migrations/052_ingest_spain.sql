-- Spanish Superdivision table tennis (Superdivision Masculina & Femenina /
-- Liga Iberdrola via resultados.rfetm.es) raw ingestion schema.
-- Self-bootstrapping under ingest_spain (ADR 0012), deriving scrape
-- eligibility strictly from raw tables + ingest_run_cooldowns (ADR 0004, 0005).

CREATE SCHEMA IF NOT EXISTS ingest_spain;

COMMENT ON SCHEMA ingest_spain IS
    'Raw JSONB payloads, targets, run history, and pending views for Spanish RFETM Superdivision ingestion.';

CREATE TABLE IF NOT EXISTS ingest_spain.ingest_runs (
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
    ON ingest_spain.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_spain.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_spain.ingest_runs IS
    'Append-only Spain RFETM fetch attempt history for audit trails and cooldown backoff.';

-- ---------------------------------------------------------------------------
-- 1. Division & standings targets
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_spain.division_targets (
    season text NOT NULL,
    liga_id smallint NOT NULL,
    grupo smallint NOT NULL,
    subgrupo text NOT NULL DEFAULT '',
    sexo text NOT NULL,
    liga_code text NOT NULL,
    season_start_year smallint NOT NULL,
    tempo_b64 text NOT NULL,
    division_name text NOT NULL,
    collection_mode text NOT NULL,
    jornada_numbers smallint[] NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    is_active boolean NOT NULL DEFAULT TRUE,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT division_targets_pkey PRIMARY KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
    ),
    CONSTRAINT division_targets_season_format_check CHECK (
        season ~ '^[0-9]{4}-[0-9]{4}$'
    ),
    CONSTRAINT division_targets_start_year_check CHECK (
        season_start_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT division_targets_season_year_match_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT division_targets_liga_id_check CHECK (liga_id IN (1, 11, 12)),
    CONSTRAINT division_targets_grupo_check CHECK (grupo >= 0),
    CONSTRAINT division_targets_sexo_check CHECK (sexo IN ('M', 'F')),
    CONSTRAINT division_targets_liga_code_check CHECK (btrim(liga_code) <> ''),
    CONSTRAINT division_targets_tempo_check CHECK (btrim(tempo_b64) <> ''),
    CONSTRAINT division_targets_name_check CHECK (btrim(division_name) <> ''),
    CONSTRAINT division_targets_mode_check CHECK (
        collection_mode IN ('jornada', 'player_reconstruct')
    ),
    CONSTRAINT division_targets_jornadas_1d_check CHECK (
        array_ndims(jornada_numbers) IS NULL
        OR array_ndims(jornada_numbers) = 1
    ),
    CONSTRAINT division_targets_jornadas_no_nulls_check CHECK (
        array_position(jornada_numbers, NULL) IS NULL
    )
);

CREATE INDEX IF NOT EXISTS division_targets_season_idx
    ON ingest_spain.division_targets (
        season_start_year DESC,
        season,
        liga_id,
        sexo
    );

COMMENT ON TABLE ingest_spain.division_targets IS
    'Discovered RFETM Superdivision regular and 2021-2022 playoff divisions with dynamic tempo_b64 and collection_mode.';

CREATE TABLE IF NOT EXISTS ingest_spain.standings_raw (
    season text NOT NULL,
    liga_id smallint NOT NULL,
    grupo smallint NOT NULL,
    subgrupo text NOT NULL DEFAULT '',
    sexo text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT standings_raw_pkey PRIMARY KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
    ),
    CONSTRAINT standings_raw_division_fk FOREIGN KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
    )
        REFERENCES ingest_spain.division_targets (
            season,
            liga_id,
            grupo,
            subgrupo,
            sexo
        ),
    CONSTRAINT standings_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT standings_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT standings_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_spain.standings_raw IS
    'Parsed RFETM division standings snapshots from jornada=0 overview pages.';

-- ---------------------------------------------------------------------------
-- 2. Jornada match sheets (collection_mode = 'jornada')
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_spain.jornadas_raw (
    season text NOT NULL,
    liga_id smallint NOT NULL,
    grupo smallint NOT NULL,
    subgrupo text NOT NULL DEFAULT '',
    sexo text NOT NULL,
    jornada smallint NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    played_rubbers_count integer NOT NULL DEFAULT 0,
    unplayed_ties_count integer NOT NULL DEFAULT 0,
    min_unplayed_tie_date date,
    max_tie_date date,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT jornadas_raw_pkey PRIMARY KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo,
        jornada
    ),
    CONSTRAINT jornadas_raw_division_fk FOREIGN KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
    )
        REFERENCES ingest_spain.division_targets (
            season,
            liga_id,
            grupo,
            subgrupo,
            sexo
        ),
    CONSTRAINT jornadas_raw_jornada_check CHECK (jornada >= 1),
    CONSTRAINT jornadas_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT jornadas_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT jornadas_raw_received_count_check CHECK (received_count >= 0),
    CONSTRAINT jornadas_raw_played_rubbers_check CHECK (
        played_rubbers_count >= 0
    ),
    CONSTRAINT jornadas_raw_unplayed_ties_check CHECK (
        unplayed_ties_count >= 0
    )
);

CREATE INDEX IF NOT EXISTS jornadas_raw_season_idx
    ON ingest_spain.jornadas_raw (season, liga_id, sexo, jornada);

COMMENT ON TABLE ingest_spain.jornadas_raw IS
    'Parsed RFETM match-sheet payloads per jornada with home/away-oriented singles and doubles rubbers.';

-- ---------------------------------------------------------------------------
-- 3. Club equipment, venue & roster pages (eqdat=)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_spain.team_targets (
    season text NOT NULL,
    team_id integer NOT NULL,
    season_start_year smallint NOT NULL,
    tempo_b64 text NOT NULL,
    team_name text NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    is_active boolean NOT NULL DEFAULT TRUE,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT team_targets_pkey PRIMARY KEY (season, team_id),
    CONSTRAINT team_targets_season_format_check CHECK (
        season ~ '^[0-9]{4}-[0-9]{4}$'
    ),
    CONSTRAINT team_targets_team_id_check CHECK (team_id > 0),
    CONSTRAINT team_targets_start_year_check CHECK (
        season_start_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT team_targets_season_year_match_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT team_targets_tempo_check CHECK (btrim(tempo_b64) <> ''),
    CONSTRAINT team_targets_name_check CHECK (btrim(team_name) <> '')
);

CREATE INDEX IF NOT EXISTS team_targets_season_idx
    ON ingest_spain.team_targets (season_start_year DESC, season, team_id);

COMMENT ON TABLE ingest_spain.team_targets IS
    'Discovered RFETM Superdivision club team_ids per season from standings and match sheets.';

CREATE TABLE IF NOT EXISTS ingest_spain.teams_raw (
    season text NOT NULL,
    team_id integer NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT teams_raw_pkey PRIMARY KEY (season, team_id),
    CONSTRAINT teams_raw_team_fk FOREIGN KEY (season, team_id)
        REFERENCES ingest_spain.team_targets (season, team_id),
    CONSTRAINT teams_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT teams_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT teams_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_spain.teams_raw IS
    'Parsed RFETM eqdat= club equipment, venue, and active license rosters (contact PII stripped).';

-- ---------------------------------------------------------------------------
-- 4. Player-history reconstruction inputs (collection_mode = 'player_reconstruct')
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS ingest_spain.rankings_raw (
    season text NOT NULL,
    liga_id smallint NOT NULL,
    grupo smallint NOT NULL,
    subgrupo text NOT NULL DEFAULT '',
    sexo text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT rankings_raw_pkey PRIMARY KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
    ),
    CONSTRAINT rankings_raw_division_fk FOREIGN KEY (
        season,
        liga_id,
        grupo,
        subgrupo,
        sexo
    )
        REFERENCES ingest_spain.division_targets (
            season,
            liga_id,
            grupo,
            subgrupo,
            sexo
        ),
    CONSTRAINT rankings_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT rankings_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT rankings_raw_received_count_check CHECK (received_count >= 0)
);

COMMENT ON TABLE ingest_spain.rankings_raw IS
    'Parsed RFETM op=rk player rankings for player_reconstruct divisions (e.g. 2025-2026).';

CREATE TABLE IF NOT EXISTS ingest_spain.listapar_week_targets (
    season text NOT NULL,
    lunes_semana date NOT NULL,
    season_start_year smallint NOT NULL,
    is_current_season boolean NOT NULL DEFAULT FALSE,
    is_active boolean NOT NULL DEFAULT TRUE,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT listapar_week_targets_pkey PRIMARY KEY (season, lunes_semana),
    CONSTRAINT listapar_week_targets_season_format_check CHECK (
        season ~ '^[0-9]{4}-[0-9]{4}$'
    ),
    CONSTRAINT listapar_week_targets_start_year_check CHECK (
        season_start_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT listapar_week_targets_season_year_match_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    )
);

COMMENT ON TABLE ingest_spain.listapar_week_targets IS
    'Discovered lunes_semana Monday dates from view.php?listapar=par for player_reconstruct seasons.';

CREATE TABLE IF NOT EXISTS ingest_spain.listapar_weeks_raw (
    season text NOT NULL,
    lunes_semana date NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT listapar_weeks_raw_pkey PRIMARY KEY (season, lunes_semana),
    CONSTRAINT listapar_weeks_raw_week_fk FOREIGN KEY (season, lunes_semana)
        REFERENCES ingest_spain.listapar_week_targets (season, lunes_semana),
    CONSTRAINT listapar_weeks_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT listapar_weeks_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT listapar_weeks_raw_received_count_check CHECK (
        received_count >= 0
    )
);

COMMENT ON TABLE ingest_spain.listapar_weeks_raw IS
    'Parsed SUM/SUF weekly tie schedules and scores from POST view.php?listapar=par.';

CREATE TABLE IF NOT EXISTS ingest_spain.player_histories_raw (
    season text NOT NULL,
    lic text NOT NULL,
    season_start_year smallint NOT NULL,
    tempo_b64 text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT player_histories_raw_pkey PRIMARY KEY (season, lic),
    CONSTRAINT player_histories_raw_season_format_check CHECK (
        season ~ '^[0-9]{4}-[0-9]{4}$'
    ),
    CONSTRAINT player_histories_raw_lic_check CHECK (lic ~ '^[0-9]{1,12}$'),
    CONSTRAINT player_histories_raw_start_year_check CHECK (
        season_start_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT player_histories_raw_season_year_match_check CHECK (
        season = season_start_year::text || '-' || (season_start_year + 1)::text
    ),
    CONSTRAINT player_histories_raw_tempo_check CHECK (btrim(tempo_b64) <> ''),
    CONSTRAINT player_histories_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT player_histories_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT player_histories_raw_received_count_check CHECK (
        received_count >= 0
    )
);

COMMENT ON TABLE ingest_spain.player_histories_raw IS
    'Parsed RFETM jugador= singles histories canonicalized to (abc, xyz) orientation.';

-- ---------------------------------------------------------------------------
-- 5. Cooldowns & raw-only pending views
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW ingest_spain.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_spain.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_spain.ingest_runs AS s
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

COMMENT ON VIEW ingest_spain.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Spain RFETM (endpoint, entity_key).';

CREATE OR REPLACE VIEW ingest_spain.jornadas_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
expanded_jornadas AS (
    SELECT
        dt.season,
        dt.liga_id,
        dt.liga_code,
        dt.grupo,
        dt.subgrupo,
        dt.sexo,
        j.jornada,
        dt.season_start_year,
        dt.tempo_b64,
        dt.division_name,
        dt.is_current_season,
        make_date(dt.season_start_year + 1, 7, 15) AS season_grace_end
    FROM ingest_spain.division_targets AS dt
    CROSS JOIN LATERAL unnest(dt.jornada_numbers) AS j (jornada)
    WHERE dt.is_active
      AND dt.collection_mode = 'jornada'
      AND j.jornada >= 1
),
joined AS (
    SELECT
        ej.season,
        ej.liga_id,
        ej.liga_code,
        ej.grupo,
        ej.subgrupo,
        ej.sexo,
        ej.jornada,
        ej.season_start_year,
        ej.tempo_b64,
        ej.division_name,
        ej.is_current_season,
        GREATEST(
            ej.season_grace_end,
            COALESCE(r.max_tie_date + 7, ej.season_grace_end)
        ) AS hist_grace_end,
        r.jornada AS raw_jornada,
        r.received_count,
        r.unplayed_ties_count,
        r.min_unplayed_tie_date,
        r.max_tie_date,
        r.fetched_at
    FROM expanded_jornadas AS ej
    LEFT JOIN ingest_spain.jornadas_raw AS r
        ON r.season = ej.season
       AND r.liga_id = ej.liga_id
       AND r.grupo = ej.grupo
       AND r.subgrupo = ej.subgrupo
       AND r.sexo = ej.sexo
       AND r.jornada = ej.jornada
)
SELECT
    jn.season,
    jn.liga_id,
    jn.liga_code,
    jn.grupo,
    jn.subgrupo,
    jn.sexo,
    jn.jornada,
    jn.season_start_year,
    jn.tempo_b64,
    jn.division_name,
    jn.is_current_season,
    CASE
        WHEN jn.raw_jornada IS NULL THEN 'new'::text
        WHEN jn.received_count = 0 THEN 'empty_retry'::text
        WHEN jn.is_current_season AND jn.unplayed_ties_count > 0 THEN
            CASE
                WHEN jn.min_unplayed_tie_date IS NULL
                  OR jn.min_unplayed_tie_date <= b.today + 2
                    THEN 'unplayed_near_kickoff'::text
                ELSE 'unplayed_future_weekly'::text
            END
        WHEN jn.is_current_season AND jn.max_tie_date IS NULL
            THEN 'current_no_date'::text
        WHEN jn.is_current_season AND b.today <= jn.max_tie_date + 7
            THEN 'grace_window'::text
        WHEN jn.is_current_season
            THEN 'stale_after_end'::text
        WHEN b.today <= jn.hist_grace_end
            THEN 'post_season_grace'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    jn.fetched_at,
    jn.received_count AS previous_received_count
FROM joined AS jn
CROSS JOIN bounds AS b
LEFT JOIN ingest_spain.ingest_run_cooldowns AS c
    ON c.endpoint = 'spain_jornada'
   AND c.entity_key = (
       jn.season
       || ':' || jn.liga_id::text
       || ':' || jn.grupo::text
       || ':' || jn.subgrupo
       || ':' || jn.sexo
       || ':j' || jn.jornada::text
   )
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    jn.raw_jornada IS NULL
    OR (
        jn.is_current_season
        AND jn.received_count = 0
        AND jn.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR (
        jn.is_current_season
        AND jn.received_count > 0
        AND jn.unplayed_ties_count > 0
        AND (
            (
                (
                    jn.min_unplayed_tie_date IS NULL
                    OR jn.min_unplayed_tie_date <= b.today + 2
                )
                AND jn.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
            )
            OR (
                jn.min_unplayed_tie_date > b.today + 2
                AND jn.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
            )
        )
    )
    OR (
        jn.is_current_season
        AND jn.received_count > 0
        AND jn.unplayed_ties_count = 0
        AND (
            (
                jn.max_tie_date IS NULL
                AND jn.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
            )
            OR (
                jn.max_tie_date IS NOT NULL
                AND b.today <= jn.max_tie_date + 7
                AND jn.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
            )
            OR (
                jn.max_tie_date IS NOT NULL
                AND b.today > jn.max_tie_date + 7
                AND (jn.fetched_at AT TIME ZONE 'UTC')::date <= jn.max_tie_date + 7
            )
        )
    )
    OR (
        NOT jn.is_current_season
        AND (
            (
                b.today <= jn.hist_grace_end
                AND jn.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
            )
            OR (
                b.today > jn.hist_grace_end
                AND (jn.fetched_at AT TIME ZONE 'UTC')::date <= jn.hist_grace_end
            )
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_spain.jornadas_pending IS
    'Active jornada-mode RFETM division jornadas needing initial fetch, unplayed polling, or grace-window catch-up.';

CREATE OR REPLACE VIEW ingest_spain.teams_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
targets AS (
    SELECT
        tt.season,
        tt.team_id,
        tt.season_start_year,
        tt.tempo_b64,
        tt.team_name,
        tt.is_current_season,
        make_date(tt.season_start_year + 1, 7, 15) AS season_grace_end
    FROM ingest_spain.team_targets AS tt
    WHERE tt.is_active
)
SELECT
    t.season,
    t.team_id,
    t.season_start_year,
    t.tempo_b64,
    t.team_name,
    t.is_current_season,
    CASE
        WHEN r.team_id IS NULL THEN 'new'::text
        WHEN t.is_current_season THEN 'current_weekly'::text
        WHEN b.today <= t.season_grace_end THEN 'post_season_grace'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM targets AS t
CROSS JOIN bounds AS b
LEFT JOIN ingest_spain.teams_raw AS r
    ON r.season = t.season
   AND r.team_id = t.team_id
LEFT JOIN ingest_spain.ingest_run_cooldowns AS c
    ON c.endpoint = 'spain_team'
   AND c.entity_key = t.season || ':' || t.team_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.team_id IS NULL
    OR (
        t.is_current_season
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
    )
    OR (
        NOT t.is_current_season
        AND b.today <= t.season_grace_end
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
    )
    OR (
        NOT t.is_current_season
        AND b.today > t.season_grace_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= t.season_grace_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_spain.teams_pending IS
    'Active RFETM Superdivision clubs needing initial eqdat= fetch or weekly current-season refresh (0-license withdrawn clubs settle).';

CREATE OR REPLACE VIEW ingest_spain.rankings_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
targets AS (
    SELECT
        dt.season,
        dt.liga_id,
        dt.liga_code,
        dt.grupo,
        dt.subgrupo,
        dt.sexo,
        dt.season_start_year,
        dt.tempo_b64,
        dt.division_name,
        dt.is_current_season,
        make_date(dt.season_start_year + 1, 7, 15) AS season_grace_end
    FROM ingest_spain.division_targets AS dt
    WHERE dt.is_active
      AND dt.collection_mode = 'player_reconstruct'
)
SELECT
    t.season,
    t.liga_id,
    t.liga_code,
    t.grupo,
    t.subgrupo,
    t.sexo,
    t.season_start_year,
    t.tempo_b64,
    t.division_name,
    t.is_current_season,
    CASE
        WHEN r.season IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN t.is_current_season THEN 'current_daily'::text
        WHEN b.today <= t.season_grace_end THEN 'post_season_grace'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM targets AS t
CROSS JOIN bounds AS b
LEFT JOIN ingest_spain.rankings_raw AS r
    ON r.season = t.season
   AND r.liga_id = t.liga_id
   AND r.grupo = t.grupo
   AND r.subgrupo = t.subgrupo
   AND r.sexo = t.sexo
LEFT JOIN ingest_spain.ingest_run_cooldowns AS c
    ON c.endpoint = 'spain_rankings'
   AND c.entity_key = (
       t.season
       || ':' || t.liga_id::text
       || ':' || t.grupo::text
       || ':' || t.subgrupo
       || ':' || t.sexo
   )
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.season IS NULL
    OR (
        t.is_current_season
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR (
        NOT t.is_current_season
        AND b.today <= t.season_grace_end
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR (
        NOT t.is_current_season
        AND b.today > t.season_grace_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= t.season_grace_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_spain.rankings_pending IS
    'Active player_reconstruct RFETM divisions needing op=rk rankings fetch or daily current-season refresh.';

CREATE OR REPLACE VIEW ingest_spain.listapar_weeks_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
targets AS (
    SELECT
        wt.season,
        wt.lunes_semana,
        wt.season_start_year,
        wt.is_current_season,
        wt.lunes_semana + 14 AS week_grace_end,
        GREATEST(
            make_date(wt.season_start_year + 1, 7, 15),
            wt.lunes_semana + 14
        ) AS hist_grace_end
    FROM ingest_spain.listapar_week_targets AS wt
    WHERE wt.is_active
)
SELECT
    t.season,
    t.lunes_semana,
    t.season_start_year,
    t.is_current_season,
    CASE
        WHEN r.lunes_semana IS NULL THEN 'new'::text
        WHEN t.is_current_season AND b.today <= t.week_grace_end THEN
            CASE
                WHEN r.received_count = 0 THEN 'empty_retry'::text
                WHEN t.lunes_semana <= b.today + 14
                    THEN 'active_week_grace'::text
                ELSE 'future_week_weekly'::text
            END
        WHEN t.is_current_season THEN 'stale_after_week_end'::text
        WHEN b.today <= t.hist_grace_end THEN 'post_season_grace'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM targets AS t
CROSS JOIN bounds AS b
LEFT JOIN ingest_spain.listapar_weeks_raw AS r
    ON r.season = t.season
   AND r.lunes_semana = t.lunes_semana
LEFT JOIN ingest_spain.ingest_run_cooldowns AS c
    ON c.endpoint = 'spain_listapar'
   AND c.entity_key = t.season || ':' || to_char(t.lunes_semana, 'YYYY-MM-DD')
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.lunes_semana IS NULL
    OR (
        t.is_current_season
        AND (
            (
                b.today <= t.week_grace_end
                AND t.lunes_semana <= b.today + 14
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
            )
            OR (
                b.today <= t.week_grace_end
                AND t.lunes_semana > b.today + 14
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '7 days'
            )
            OR (
                b.today > t.week_grace_end
                AND (r.fetched_at AT TIME ZONE 'UTC')::date <= t.week_grace_end
            )
        )
    )
    OR (
        NOT t.is_current_season
        AND (
            (
                b.today <= t.hist_grace_end
                AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
            )
            OR (
                b.today > t.hist_grace_end
                AND (r.fetched_at AT TIME ZONE 'UTC')::date <= t.hist_grace_end
            )
        )
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_spain.listapar_weeks_pending IS
    'Discovered listapar=par weeks needing fetch; 0-tie holiday weeks settle only on historical seasons or past lunes_semana + 14 days.';

CREATE OR REPLACE VIEW ingest_spain.player_histories_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
ranking_players AS (
    SELECT
        dt.season,
        dt.season_start_year,
        dt.tempo_b64,
        dt.is_current_season,
        CASE
            WHEN jsonb_typeof(p.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(p.value -> 'lic'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(p.value ->> 'lic') !~ '^[0-9]{1,12}$' THEN NULL
            ELSE btrim(p.value ->> 'lic')
        END AS lic,
        rr.fetched_at AS ranking_fetched_at
    FROM ingest_spain.rankings_raw AS rr
    INNER JOIN ingest_spain.division_targets AS dt
        ON dt.season = rr.season
       AND dt.liga_id = rr.liga_id
       AND dt.grupo = rr.grupo
       AND dt.subgrupo = rr.subgrupo
       AND dt.sexo = rr.sexo
       AND dt.is_active
       AND dt.collection_mode = 'player_reconstruct'
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(rr.payload -> 'players') = 'array'
                THEN rr.payload -> 'players'
            ELSE '[]'::jsonb
        END
    ) AS p (value)
),
distinct_players AS (
    SELECT DISTINCT ON (rp.season, rp.lic)
        rp.season,
        rp.lic,
        rp.season_start_year,
        rp.tempo_b64,
        rp.is_current_season,
        make_date(rp.season_start_year + 1, 7, 15) AS season_grace_end
    FROM ranking_players AS rp
    WHERE rp.lic IS NOT NULL
    ORDER BY
        rp.season ASC,
        rp.lic ASC,
        rp.is_current_season DESC,
        rp.ranking_fetched_at DESC
)
SELECT
    dp.season,
    dp.lic,
    dp.season_start_year,
    dp.tempo_b64,
    dp.is_current_season,
    CASE
        WHEN r.lic IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN dp.is_current_season THEN 'current_daily'::text
        WHEN b.today <= dp.season_grace_end THEN 'post_season_grace'::text
        ELSE 'stale_after_season_end'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM distinct_players AS dp
CROSS JOIN bounds AS b
LEFT JOIN ingest_spain.player_histories_raw AS r
    ON r.season = dp.season
   AND r.lic = dp.lic
LEFT JOIN ingest_spain.ingest_run_cooldowns AS c
    ON c.endpoint = 'spain_player_history'
   AND c.entity_key = dp.season || ':' || dp.lic
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.lic IS NULL
    OR (
        dp.is_current_season
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR (
        NOT dp.is_current_season
        AND b.today <= dp.season_grace_end
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '24 hours'
    )
    OR (
        NOT dp.is_current_season
        AND b.today > dp.season_grace_end
        AND (r.fetched_at AT TIME ZONE 'UTC')::date <= dp.season_grace_end
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_spain.player_histories_pending IS
    'Unique (season, lic) players from rankings_raw on active player_reconstruct divisions needing jugador= history fetch.';
