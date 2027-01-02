-- Extend ingest_china upstream_source CHECK constraints to admit
-- eleventabletennis.com ('eleven'), covering 2026 All-China Championships
-- (Men's & Women's Team and Women's Singles) and 2026 Women's CTTSL Finals.
-- ingest_china.events_pending already derives endpoint 'china_eleven' via
-- ('china_' || et.upstream_source).

ALTER TABLE ingest_china.event_targets
    DROP CONSTRAINT IF EXISTS event_targets_upstream_check;

ALTER TABLE ingest_china.event_targets
    ADD CONSTRAINT event_targets_upstream_check CHECK (
        upstream_source IN (
            'zh_wikipedia',
            'tabletennis_media',
            'takkyu_topic',
            'xaviru',
            'eleven',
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
            'eleven',
            'ctta_scorecard',
            'chinese_archive'
        )
    );
