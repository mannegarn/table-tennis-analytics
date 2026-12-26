-- Ukrainian senior table tennis competitions (ua-tabletennis.com REST JSON API
-- & XML sitemaps) raw ingestion schema. Self-bootstrapping under ingest_ukraine
-- (ADR 0012), deriving scrape eligibility strictly from raw tables +
-- ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_ukraine;

COMMENT ON SCHEMA ingest_ukraine IS
    'Raw JSONB payloads, tournament targets, run history, and pending views for Ukraine ingestion.';

CREATE TABLE IF NOT EXISTS ingest_ukraine.ingest_runs (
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
    ON ingest_ukraine.ingest_runs (endpoint, entity_key, started_at DESC);

CREATE INDEX IF NOT EXISTS ingest_runs_failures_idx
    ON ingest_ukraine.ingest_runs (finished_at DESC)
    WHERE status = 'failed';

COMMENT ON TABLE ingest_ukraine.ingest_runs IS
    'Append-only Ukraine fetch attempt history for audit trails and cooldown backoff.';

-- Candidate tournament slugs discovered from /sitemap/tournaments.xml.
-- When tt-ukraine-tournaments-collect verifies from live JSON that a candidate
-- belongs to an out-of-scope series or predates UKRAINE_START_YEAR (e.g.
-- 2020/2021 Super League), it sets is_active = FALSE and records
-- exclusion_reason so discovery refreshes never re-queue it.
CREATE TABLE IF NOT EXISTS ingest_ukraine.tournament_targets (
    tournament_slug text NOT NULL,
    is_active boolean NOT NULL DEFAULT TRUE,
    exclusion_reason text,
    discovered_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT tournament_targets_pkey PRIMARY KEY (tournament_slug),
    CONSTRAINT tournament_targets_slug_check CHECK (btrim(tournament_slug) <> ''),
    CONSTRAINT tournament_targets_exclusion_check CHECK (
        exclusion_reason IS NULL OR btrim(exclusion_reason) <> ''
    )
);

COMMENT ON TABLE ingest_ukraine.tournament_targets IS
    'Discovered candidate ua-tabletennis.com tournament slugs with active/exclusion state.';

CREATE TABLE IF NOT EXISTS ingest_ukraine.tournaments_raw (
    tournament_slug text NOT NULL,
    tournament_id text NOT NULL,
    series_slug text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT tournaments_raw_pkey PRIMARY KEY (tournament_slug),
    CONSTRAINT tournaments_raw_target_fk FOREIGN KEY (tournament_slug)
        REFERENCES ingest_ukraine.tournament_targets (tournament_slug),
    CONSTRAINT tournaments_raw_slug_check CHECK (btrim(tournament_slug) <> ''),
    CONSTRAINT tournaments_raw_id_check CHECK (btrim(tournament_id) <> ''),
    CONSTRAINT tournaments_raw_series_check CHECK (btrim(series_slug) <> ''),
    CONSTRAINT tournaments_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT tournaments_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT tournaments_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS tournaments_raw_series_idx
    ON ingest_ukraine.tournaments_raw (series_slug);

COMMENT ON TABLE ingest_ukraine.tournaments_raw IS
    'Raw /en/api/tournaments/{slug} JSON object payloads for in-scope Ukrainian tournaments.';

CREATE TABLE IF NOT EXISTS ingest_ukraine.players_raw (
    player_id text NOT NULL,
    player_slug text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    received_count integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT players_raw_pkey PRIMARY KEY (player_id),
    CONSTRAINT players_raw_id_check CHECK (btrim(player_id) <> ''),
    CONSTRAINT players_raw_slug_check CHECK (btrim(player_slug) <> ''),
    CONSTRAINT players_raw_payload_check CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT players_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT players_raw_received_count_check CHECK (received_count >= 0)
);

CREATE INDEX IF NOT EXISTS players_raw_slug_idx
    ON ingest_ukraine.players_raw (player_slug);

COMMENT ON TABLE ingest_ukraine.players_raw IS
    'Raw /en/api/players/{slug}/overview JSON object payloads keyed by stable player UUID.';

CREATE OR REPLACE VIEW ingest_ukraine.ingest_run_cooldowns AS
WITH recent_unrecovered_failures AS (
    SELECT
        r.endpoint,
        r.entity_key,
        r.finished_at
    FROM ingest_ukraine.ingest_runs AS r
    WHERE r.status = 'failed'
      AND r.finished_at >= CURRENT_TIMESTAMP - interval '7 days'
      AND NOT EXISTS (
          SELECT 1
          FROM ingest_ukraine.ingest_runs AS s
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

COMMENT ON VIEW ingest_ukraine.ingest_run_cooldowns IS
    'Exponential backoff retry_after per failing Ukraine (endpoint, entity_key).';

-- Tournament polling eligibility derived strictly from raw JSONB dates:
--   - new: active target not yet landed
--   - empty_retry: received_count = 0 inside an active/recent window only
--     (so cancelled/empty historical tournaments never loop forever)
--   - ongoing: active season with end IS NULL and start >= today - 400
--     (e.g. current Super League before finals end date is set)
--   - grace_window: today <= effective_end + 7
--   - stale_after_end: fetched_at UTC date <= effective_end + 7
-- Calendar-valid CASE guards prevent pushed-down predicate cast errors.
CREATE OR REPLACE VIEW ingest_ukraine.tournaments_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
parsed_raw AS (
    SELECT
        tr.tournament_slug,
        tr.series_slug,
        tr.received_count,
        tr.fetched_at,
        CASE
            WHEN jsonb_typeof(tr.payload -> 'start') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(tr.payload ->> 'start')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'start'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'start'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(tr.payload ->> 'start'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            WHEN btrim(tr.payload ->> 'start')
                ~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$'
                THEN (btrim(tr.payload ->> 'start')::timestamptz AT TIME ZONE 'Europe/Kyiv')::date
            ELSE LEFT(btrim(tr.payload ->> 'start'), 10)::date
        END AS start_date,
        CASE
            WHEN jsonb_typeof(tr.payload -> 'end') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(tr.payload ->> 'end')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'end'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'end'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(tr.payload ->> 'end'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            WHEN btrim(tr.payload ->> 'end')
                ~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$'
                THEN (btrim(tr.payload ->> 'end')::timestamptz AT TIME ZONE 'Europe/Kyiv')::date
            ELSE LEFT(btrim(tr.payload ->> 'end'), 10)::date
        END AS end_date
    FROM ingest_ukraine.tournaments_raw AS tr
),
with_bounds AS (
    SELECT
        pr.*,
        CASE
            WHEN pr.start_date IS NOT NULL AND pr.end_date IS NOT NULL
                THEN GREATEST(pr.start_date, pr.end_date)
            ELSE pr.end_date
        END AS effective_end
    FROM parsed_raw AS pr
)
SELECT
    tt.tournament_slug,
    wb.series_slug,
    wb.start_date,
    wb.end_date,
    wb.effective_end,
    CASE
        WHEN wb.tournament_slug IS NULL THEN 'new'::text
        WHEN wb.received_count = 0 THEN 'empty_retry'::text
        WHEN wb.effective_end IS NULL THEN 'ongoing'::text
        WHEN b.today <= wb.effective_end + 7 THEN 'grace_window'::text
        ELSE 'stale_after_end'::text
    END AS reason,
    wb.fetched_at,
    wb.received_count AS previous_received_count
FROM ingest_ukraine.tournament_targets AS tt
CROSS JOIN bounds AS b
LEFT JOIN with_bounds AS wb
    ON wb.tournament_slug = tt.tournament_slug
LEFT JOIN ingest_ukraine.ingest_run_cooldowns AS c
    ON c.endpoint = 'ukraine_tournament'
   AND c.entity_key = tt.tournament_slug
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE tt.is_active
  AND (
      wb.tournament_slug IS NULL
      OR (
          wb.received_count = 0
          AND (
              (
                  wb.effective_end IS NULL
                  AND (wb.start_date IS NULL OR wb.start_date >= b.today - 400)
              )
              OR (
                  wb.effective_end IS NOT NULL
                  AND (
                      b.today <= wb.effective_end + 7
                      OR (wb.fetched_at AT TIME ZONE 'UTC')::date <= wb.effective_end + 7
                  )
              )
          )
      )
      OR (
          wb.effective_end IS NULL
          AND wb.start_date IS NOT NULL
          AND wb.start_date >= b.today - 400
      )
      OR (
          wb.effective_end IS NOT NULL
          AND (
              b.today <= wb.effective_end + 7
              OR (wb.fetched_at AT TIME ZONE 'UTC')::date <= wb.effective_end + 7
          )
      )
  )
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ukraine.tournaments_pending IS
    'Active Ukrainian tournaments needing initial fetch, active empty retry, ongoing refresh, grace-window refresh, or stale catch-up.';

-- Distinct (player_id, latest_player_slug) derived strictly from active
-- tournaments_raw payloads in a single TOAST pass. Picks the latest slug by
-- tournament date (not fetched_at first) so historical refreshes never revert a
-- player slug. Queues new players, empty retries, slug updates, and 90-day
-- refreshes for active recent-year players lacking an ITTF rating link.
CREATE OR REPLACE VIEW ingest_ukraine.players_pending AS
WITH bounds AS (
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today
),
active_tournaments_raw AS (
    SELECT
        tr.tournament_slug,
        tr.tournament_id,
        tr.fetched_at,
        CASE
            WHEN jsonb_typeof(tr.payload -> 'start') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(tr.payload ->> 'start')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'start'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'start'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(tr.payload ->> 'start'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'start'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            WHEN btrim(tr.payload ->> 'start')
                ~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$'
                THEN (btrim(tr.payload ->> 'start')::timestamptz AT TIME ZONE 'Europe/Kyiv')::date
            ELSE LEFT(btrim(tr.payload ->> 'start'), 10)::date
        END AS start_date,
        CASE
            WHEN jsonb_typeof(tr.payload -> 'end') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(tr.payload ->> 'end')
                !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
                THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'end'), 10) FROM 6 FOR 2)
                IN ('04', '06', '09', '11')
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 9 FOR 2
                )::int > 30 THEN NULL
            WHEN SUBSTRING(LEFT(btrim(tr.payload ->> 'end'), 10) FROM 6 FOR 2) = '02'
                AND SUBSTRING(
                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 9 FOR 2
                )::int > CASE
                    WHEN (
                        MOD(
                            SUBSTRING(
                                LEFT(btrim(tr.payload ->> 'end'), 10) FROM 1 FOR 4
                            )::int,
                            400
                        ) = 0
                        OR (
                            MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 1 FOR 4
                                )::int,
                                4
                            ) = 0
                            AND MOD(
                                SUBSTRING(
                                    LEFT(btrim(tr.payload ->> 'end'), 10) FROM 1 FOR 4
                                )::int,
                                100
                            ) <> 0
                        )
                    ) THEN 29
                    ELSE 28
                END THEN NULL
            WHEN btrim(tr.payload ->> 'end')
                ~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$'
                THEN (btrim(tr.payload ->> 'end')::timestamptz AT TIME ZONE 'Europe/Kyiv')::date
            ELSE LEFT(btrim(tr.payload ->> 'end'), 10)::date
        END AS end_date,
        CASE
            WHEN jsonb_typeof(tr.payload -> 'competitors') = 'array'
                THEN tr.payload -> 'competitors'
            ELSE '[]'::jsonb
        END AS competitors
    FROM ingest_ukraine.tournaments_raw AS tr
    INNER JOIN ingest_ukraine.tournament_targets AS tt
        ON tt.tournament_slug = tr.tournament_slug
       AND tt.is_active
),
active_tournaments AS (
    SELECT
        atr.tournament_slug,
        atr.tournament_id,
        atr.fetched_at,
        GREATEST(atr.start_date, atr.end_date) AS effective_tournament_date,
        atr.competitors
    FROM active_tournaments_raw AS atr
),
competitor_players AS (
    -- Individual events store one player object at competitor.player
    SELECT
        at.tournament_id,
        at.effective_tournament_date,
        at.fetched_at,
        CASE
            WHEN jsonb_typeof(comp.value -> 'player') = 'object'
             AND jsonb_typeof(comp.value -> 'player' -> 'id') = 'string'
                THEN NULLIF(btrim(comp.value -> 'player' ->> 'id'), '')
        END AS player_id,
        CASE
            WHEN jsonb_typeof(comp.value -> 'player') = 'object'
             AND jsonb_typeof(comp.value -> 'player' -> 'slug') = 'string'
                THEN NULLIF(btrim(comp.value -> 'player' ->> 'slug'), '')
        END AS player_slug
    FROM active_tournaments AS at
    CROSS JOIN LATERAL jsonb_array_elements(at.competitors) AS comp (value)
    WHERE jsonb_typeof(comp.value) = 'object'
      AND jsonb_typeof(comp.value -> 'player') = 'object'

    UNION ALL

    -- Team events store a roster array at competitor.players[]
    SELECT
        at.tournament_id,
        at.effective_tournament_date,
        at.fetched_at,
        CASE
            WHEN jsonb_typeof(pl.value) = 'object'
             AND jsonb_typeof(pl.value -> 'id') = 'string'
                THEN NULLIF(btrim(pl.value ->> 'id'), '')
        END AS player_id,
        CASE
            WHEN jsonb_typeof(pl.value) = 'object'
             AND jsonb_typeof(pl.value -> 'slug') = 'string'
                THEN NULLIF(btrim(pl.value ->> 'slug'), '')
        END AS player_slug
    FROM active_tournaments AS at
    CROSS JOIN LATERAL jsonb_array_elements(at.competitors) AS comp (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(comp.value) = 'object'
             AND jsonb_typeof(comp.value -> 'players') = 'array'
                THEN comp.value -> 'players'
            ELSE '[]'::jsonb
        END
    ) AS pl (value)
    WHERE jsonb_typeof(pl.value) = 'object'
),
latest_players AS (
    SELECT DISTINCT ON (cp.player_id)
        cp.player_id,
        cp.player_slug,
        cp.effective_tournament_date AS latest_tournament_date
    FROM competitor_players AS cp
    WHERE cp.player_id IS NOT NULL
      AND cp.player_slug IS NOT NULL
    ORDER BY
        cp.player_id,
        cp.effective_tournament_date DESC NULLS LAST,
        cp.tournament_id DESC,
        cp.fetched_at DESC,
        cp.player_slug ASC
),
existing_with_ittf AS (
    SELECT
        pr.player_id,
        pr.player_slug,
        pr.received_count,
        pr.fetched_at,
        EXISTS(
            SELECT 1
            FROM jsonb_array_elements(
                CASE
                    WHEN jsonb_typeof(pr.payload -> 'ratings') = 'array'
                        THEN pr.payload -> 'ratings'
                    ELSE '[]'::jsonb
                END
            ) AS rt (value)
            WHERE jsonb_typeof(rt.value) = 'object'
              AND (rt.value ->> 'type') IN ('ittf', 'ittf_youth')
              AND jsonb_typeof(rt.value -> 'key') = 'string'
              AND (rt.value ->> 'key') ~ '(playerId=|profile/|/)[1-9][0-9]{4,6}([^0-9]|$)'
        ) AS has_ittf_id
    FROM ingest_ukraine.players_raw AS pr
)
SELECT
    lp.player_id,
    lp.player_slug,
    lp.latest_tournament_date,
    CASE
        WHEN r.player_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        WHEN r.player_slug IS DISTINCT FROM lp.player_slug THEN 'slug_updated'::text
        ELSE 'refresh_90d'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM latest_players AS lp
CROSS JOIN bounds AS b
LEFT JOIN existing_with_ittf AS r
    ON r.player_id = lp.player_id
LEFT JOIN ingest_ukraine.ingest_run_cooldowns AS c
    ON c.endpoint = 'ukraine_player_overview'
   AND c.entity_key = lp.player_id
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.player_id IS NULL
    OR r.received_count = 0
    OR r.player_slug IS DISTINCT FROM lp.player_slug
    OR (
        NOT r.has_ittf_id
        AND lp.latest_tournament_date IS NOT NULL
        AND lp.latest_tournament_date >= b.today - 365
        AND r.fetched_at < CURRENT_TIMESTAMP - interval '90 days'
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_ukraine.players_pending IS
    'Ukrainian tournament players needing initial overview fetch, empty retry, slug update, or 90-day ITTF ID check (excl. cooldowns).';
