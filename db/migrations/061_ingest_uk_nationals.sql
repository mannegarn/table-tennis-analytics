-- English Senior National Championships (Table Tennis England via the licensed
-- WTT Azure API Gateway, 2022-2026+) raw ingestion tables and pending views.
-- Extends ingest_uk (created in 040_ingest_uk.sql) while keeping British Clubs
-- League tables/views untouched. Scrape eligibility is derived strictly from
-- raw tables + ingest_uk.ingest_run_cooldowns (ADR 0004, ADR 0005).

CREATE SCHEMA IF NOT EXISTS ingest_uk;

COMMENT ON SCHEMA ingest_uk IS
    'Raw JSONB payloads, targets, run history, and pending views for UK British Clubs League and English Senior National Championships ingestion.';

CREATE TABLE IF NOT EXISTS ingest_uk.nationals_event_targets (
    event_id integer NOT NULL,
    event_year integer NOT NULL,
    event_label text NOT NULL,
    is_active boolean NOT NULL DEFAULT FALSE,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT nationals_event_targets_pkey PRIMARY KEY (event_id),
    CONSTRAINT nationals_event_targets_year_key UNIQUE (event_year),
    CONSTRAINT nationals_event_targets_event_id_check CHECK (event_id > 0),
    CONSTRAINT nationals_event_targets_year_check CHECK (
        event_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT nationals_event_targets_label_check CHECK (btrim(event_label) <> '')
);

COMMENT ON TABLE ingest_uk.nationals_event_targets IS
    'Curated English Senior National Championships event targets (licensed-results-api EventIds, excluding SIM test IDs).';

CREATE TABLE IF NOT EXISTS ingest_uk.nationals_events_raw (
    event_id integer NOT NULL,
    event_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT nationals_events_raw_pkey PRIMARY KEY (event_id),
    CONSTRAINT nationals_events_raw_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_uk.nationals_event_targets (event_id),
    CONSTRAINT nationals_events_raw_event_id_check CHECK (event_id > 0),
    CONSTRAINT nationals_events_raw_year_check CHECK (
        event_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT nationals_events_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT nationals_events_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT nationals_events_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT nationals_events_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_uk.nationals_events_raw IS
    'Raw /GetEventName/{eventId} JSON array payloads for English Senior National Championships editions.';

CREATE TABLE IF NOT EXISTS ingest_uk.nationals_official_results_raw (
    event_id integer NOT NULL,
    event_year integer NOT NULL,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    unique_document_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT nationals_official_results_raw_pkey PRIMARY KEY (event_id),
    CONSTRAINT nationals_official_results_raw_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_uk.nationals_event_targets (event_id),
    CONSTRAINT nationals_official_results_raw_event_id_check CHECK (event_id > 0),
    CONSTRAINT nationals_official_results_raw_year_check CHECK (
        event_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT nationals_official_results_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'array'
    ),
    CONSTRAINT nationals_official_results_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT nationals_official_results_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT nationals_official_results_raw_unique_count_check CHECK (
        unique_document_count >= 0
        AND unique_document_count <= received_count
    ),
    CONSTRAINT nationals_official_results_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

COMMENT ON TABLE ingest_uk.nationals_official_results_raw IS
    'Raw /GetOfficialResult?EventId={eventId}&DocumentCode=TTE JSON array payloads listing all published documentCodes (all disciplines kept intact).';

CREATE TABLE IF NOT EXISTS ingest_uk.nationals_match_cards_raw (
    event_id integer NOT NULL,
    document_code text NOT NULL,
    event_year integer NOT NULL,
    official_result_id bigint,
    sub_event_type text,
    result_status text,
    payload jsonb NOT NULL,
    http_status integer NOT NULL,
    received_count integer NOT NULL,
    payload_sha256 text NOT NULL,
    fetched_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT nationals_match_cards_raw_pkey PRIMARY KEY (event_id, document_code),
    CONSTRAINT nationals_match_cards_raw_event_fk FOREIGN KEY (event_id)
        REFERENCES ingest_uk.nationals_event_targets (event_id),
    CONSTRAINT nationals_match_cards_raw_event_id_check CHECK (event_id > 0),
    CONSTRAINT nationals_match_cards_raw_doc_code_check CHECK (
        btrim(document_code) <> ''
        AND document_code = btrim(document_code)
    ),
    CONSTRAINT nationals_match_cards_raw_year_check CHECK (
        event_year BETWEEN 2021 AND 2100
    ),
    CONSTRAINT nationals_match_cards_raw_official_id_check CHECK (
        official_result_id IS NULL OR official_result_id > 0
    ),
    CONSTRAINT nationals_match_cards_raw_payload_check CHECK (
        jsonb_typeof(payload) = 'object'
    ),
    CONSTRAINT nationals_match_cards_raw_http_status_check CHECK (
        http_status BETWEEN 100 AND 599
    ),
    CONSTRAINT nationals_match_cards_raw_received_count_check CHECK (
        received_count >= 0
    ),
    CONSTRAINT nationals_match_cards_raw_sha256_check CHECK (
        payload_sha256 ~ '^[0-9a-f]{64}$'
    )
);

CREATE INDEX IF NOT EXISTS nationals_match_cards_raw_event_idx
    ON ingest_uk.nationals_match_cards_raw (event_id);

CREATE INDEX IF NOT EXISTS nationals_match_cards_raw_year_idx
    ON ingest_uk.nationals_match_cards_raw (event_year);

COMMENT ON TABLE ingest_uk.nationals_match_cards_raw IS
    'Raw /GetMatchCardDetails/{eventId}/{documentCode} JSONB match cards for English Senior National Championships (singles, U21, Para, doubles, and qualifying kept intact for dbt filtering).';

-- Fetch /GetEventName/{eventId} once per curated target (or retry when empty /
-- poll while active), skipping targets in exponential failure cooldown.
CREATE OR REPLACE VIEW ingest_uk.nationals_events_pending AS
SELECT
    t.event_id,
    t.event_year,
    t.event_label,
    t.is_active,
    CASE
        WHEN r.event_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        ELSE 'active_event'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_uk.nationals_event_targets AS t
LEFT JOIN ingest_uk.nationals_events_raw AS r
    ON r.event_id = t.event_id
LEFT JOIN ingest_uk.ingest_run_cooldowns AS c
    ON c.endpoint = 'uk_nationals_event_name'
   AND c.entity_key = t.event_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.event_id IS NULL
    OR r.received_count = 0
    OR t.is_active
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_uk.nationals_events_pending IS
    'English Senior National Championships targets pending /GetEventName collection (new, empty retry, or active edition, excl. cooldowns).';

-- Fetch /GetOfficialResult?EventId={eventId}&DocumentCode=TTE once per curated
-- target (or retry when empty / poll while active), excluding cooldowns.
CREATE OR REPLACE VIEW ingest_uk.nationals_official_results_pending AS
SELECT
    t.event_id,
    t.event_year,
    t.event_label,
    t.is_active,
    CASE
        WHEN r.event_id IS NULL THEN 'new'::text
        WHEN r.received_count = 0 THEN 'empty_retry'::text
        ELSE 'active_event'::text
    END AS reason,
    r.fetched_at,
    r.received_count AS previous_received_count
FROM ingest_uk.nationals_event_targets AS t
LEFT JOIN ingest_uk.nationals_official_results_raw AS r
    ON r.event_id = t.event_id
LEFT JOIN ingest_uk.ingest_run_cooldowns AS c
    ON c.endpoint = 'uk_nationals_official_results'
   AND c.entity_key = t.event_id::text
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    r.event_id IS NULL
    OR r.received_count = 0
    OR t.is_active
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_uk.nationals_official_results_pending IS
    'English Senior National Championships targets pending /GetOfficialResult collection (new, empty retry, or active edition, excl. cooldowns).';

-- Unpack and deduplicate distinct (event_id, document_code) pairs safely from
-- nationals_official_results_raw (upstream GetOfficialResult can emit multiple
-- rows per documentCode with increasing id values). Historical editions settle
-- once every unique document_code is landed; republished result IDs or
-- non-OFFICIAL cards on active editions re-queue cleanly.
CREATE OR REPLACE VIEW ingest_uk.nationals_match_cards_pending AS
WITH raw_docs AS (
    SELECT
        r.event_id,
        r.event_year,
        d.item_ordinal,
        CASE
            WHEN jsonb_typeof(d.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(d.value -> 'documentCode') IS DISTINCT FROM 'string'
                THEN NULL
            WHEN btrim(d.value ->> 'documentCode') !~ '^[A-Za-z0-9_-]{1,80}$'
                THEN NULL
            ELSE btrim(d.value ->> 'documentCode')
        END AS document_code,
        CASE
            WHEN jsonb_typeof(d.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(d.value -> 'id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(d.value ->> 'id') !~ '^[1-9][0-9]*$' THEN NULL
            WHEN length(btrim(d.value ->> 'id')) > 18 THEN NULL
            ELSE btrim(d.value ->> 'id')::bigint
        END AS official_result_id,
        CASE
            WHEN jsonb_typeof(d.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(d.value -> 'subEventType') IS DISTINCT FROM 'string'
                THEN NULL
            ELSE NULLIF(btrim(d.value ->> 'subEventType'), '')
        END AS sub_event_type,
        CASE
            WHEN jsonb_typeof(d.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN jsonb_typeof(d.value -> 'fullResults') IS DISTINCT FROM 'string'
                THEN NULL
            ELSE NULLIF(btrim(d.value ->> 'fullResults'), '')
        END AS full_results
    FROM ingest_uk.nationals_official_results_raw AS r
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(r.payload) = 'array' THEN r.payload
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS d (value, item_ordinal)
),
distinct_docs AS (
    SELECT DISTINCT ON (rd.event_id, rd.document_code)
        rd.event_id,
        rd.document_code,
        rd.event_year,
        rd.official_result_id,
        rd.sub_event_type,
        rd.full_results
    FROM raw_docs AS rd
    WHERE rd.document_code IS NOT NULL
    ORDER BY
        rd.event_id ASC,
        rd.document_code ASC,
        rd.official_result_id DESC NULLS LAST,
        rd.item_ordinal ASC
)
SELECT
    dd.event_id,
    dd.document_code,
    dd.event_year,
    dd.official_result_id,
    dd.sub_event_type,
    dd.full_results,
    CASE
        WHEN mc.event_id IS NULL THEN 'new'::text
        WHEN mc.received_count = 0 THEN 'empty_retry'::text
        WHEN (
            dd.official_result_id IS NOT NULL
            AND mc.official_result_id IS NOT NULL
            AND dd.official_result_id > mc.official_result_id
        ) THEN 'result_updated'::text
        ELSE 'non_official_refresh'::text
    END AS reason,
    mc.fetched_at,
    mc.received_count AS previous_received_count
FROM distinct_docs AS dd
INNER JOIN ingest_uk.nationals_event_targets AS t
    ON t.event_id = dd.event_id
LEFT JOIN ingest_uk.nationals_match_cards_raw AS mc
    ON mc.event_id = dd.event_id
   AND mc.document_code = dd.document_code
LEFT JOIN ingest_uk.ingest_run_cooldowns AS c
    ON c.endpoint = 'uk_nationals_match_card'
   AND c.entity_key = dd.event_id::text || ':' || dd.document_code
   AND c.retry_after > CURRENT_TIMESTAMP
WHERE (
    mc.event_id IS NULL
    OR mc.received_count = 0
    OR (
        dd.official_result_id IS NOT NULL
        AND mc.official_result_id IS NOT NULL
        AND dd.official_result_id > mc.official_result_id
    )
    OR (
        t.is_active
        AND COALESCE(mc.result_status, '') <> 'OFFICIAL'
    )
)
  AND c.entity_key IS NULL;

COMMENT ON VIEW ingest_uk.nationals_match_cards_pending IS
    'Deduplicated English Senior National Championships (event_id, document_code) pairs pending /GetMatchCardDetails collection (excl. cooldowns).';
