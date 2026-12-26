-- Relax ingest_korea.ksoc_event_targets.to_cd check to allow legacy pre-2019
-- alphanumeric KSOC tournament codes (e.g. G2007, G2008, y2018) returned by
-- INF201.do full pagination while still rejecting whitespace and delimiters.

ALTER TABLE ingest_korea.ksoc_event_targets
DROP CONSTRAINT IF EXISTS ksoc_event_targets_to_cd_check;

ALTER TABLE ingest_korea.ksoc_event_targets
ADD CONSTRAINT ksoc_event_targets_to_cd_check
CHECK (to_cd ~ '^[A-Za-z0-9]{4,16}$');
