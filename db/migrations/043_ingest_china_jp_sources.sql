-- Extend ingest_china upstream_source CHECK constraints to admit the two
-- verified Wave 2 Japanese table tennis archives covering complete Women's
-- CTTSL seasons: takkyu-topic.com (2023-2024 Tier A) and xaviru.com
-- (2025-2026 Tier B). ingest_china.events_pending already derives endpoint
-- names via ('china_' || et.upstream_source) for these sources.

ALTER TABLE ingest_china.event_targets
    DROP CONSTRAINT IF EXISTS event_targets_upstream_check;

ALTER TABLE ingest_china.event_targets
    ADD CONSTRAINT event_targets_upstream_check CHECK (
        upstream_source IN (
            'zh_wikipedia',
            'tabletennis_media',
            'takkyu_topic',
            'xaviru',
            'ctta_scorecard',
            'chinese_archive'
        )
    );

ALTER TABLE ingest_china.events_raw
    DROP CONSTRAINT IF EXISTS events_raw_upstream_check;

ALTER TABLE ingest_china.events_raw
    ADD CONSTRAINT events_raw_upstream_check CHECK (
        upstream_source IN (
            'zh_wikipedia',
            'tabletennis_media',
            'takkyu_topic',
            'xaviru',
            'ctta_scorecard',
            'chinese_archive'
        )
    );
