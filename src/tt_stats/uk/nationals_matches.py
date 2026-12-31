"""Collect English Nationals match cards into ``nationals_match_cards_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.uk_api import UkNationalsClient, _matches_event_id
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_UK_NATIONALS_MATCH_CARD
from tt_stats.uk.divisions import _validate_optional_limit
from tt_stats.uk.nationals_discover import (
    check_known_nationals_event_ids,
    parse_nationals_event_id_arg,
)
from tt_stats.uk.nationals_land import (
    NationalsMatchCardKey,
    count_match_card_received,
    extract_match_card_result_status,
    land_nationals_match_cards_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_MATCH_CARDS_SQL = """
SELECT
    p.event_id,
    p.document_code,
    p.event_year,
    p.official_result_id,
    p.sub_event_type,
    p.reason
FROM ingest_uk.nationals_match_cards_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'result_updated' THEN 0
        WHEN 'non_official_refresh' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.event_year DESC,
    p.event_id ASC,
    p.document_code ASC;
"""

_EXPLICIT_EVENT_MATCH_CARDS_SQL = """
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
        END AS sub_event_type
    FROM ingest_uk.nationals_official_results_raw AS r
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(r.payload) = 'array' THEN r.payload
            ELSE '[]'::jsonb
        END
    ) WITH ORDINALITY AS d (value, item_ordinal)
    WHERE r.event_id = ANY(%(event_ids)s::integer[])
)
SELECT DISTINCT ON (rd.event_id, rd.document_code)
    rd.event_id,
    rd.document_code,
    rd.event_year,
    rd.official_result_id,
    rd.sub_event_type
FROM raw_docs AS rd
WHERE rd.document_code IS NOT NULL
ORDER BY
    rd.event_id ASC,
    rd.document_code ASC,
    rd.official_result_id DESC NULLS LAST,
    rd.item_ordinal ASC;
"""


def _row_to_match_card_key(row: dict[str, Any]) -> NationalsMatchCardKey:
    return NationalsMatchCardKey(
        event_id=int(row["event_id"]),
        document_code=str(row["document_code"]),
        event_year=int(row["event_year"]),
        official_result_id=(
            int(row["official_result_id"])
            if row["official_result_id"] is not None
            else None
        ),
        sub_event_type=(
            str(row["sub_event_type"]) if row["sub_event_type"] is not None else None
        ),
    )


def pending_nationals_match_cards(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[NationalsMatchCardKey, str]]:
    """Return ``(NationalsMatchCardKey, reason)`` pairs pending collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCH_CARDS_SQL).fetchall()
    queue = [(_row_to_match_card_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(key: NationalsMatchCardKey, payload: object) -> Checked:
    """Validate one ``/GetMatchCardDetails/{eventId}/{documentCode}`` object."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for nationals match card, "
            f"got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_id = payload.get("eventId")
    if not _matches_event_id(raw_id, key.event_id):
        problems.append(f"eventId {raw_id!r} != {key.event_id}")

    raw_code = payload.get("documentCode")
    if not isinstance(raw_code, str) or raw_code.strip() != key.document_code:
        problems.append(f"documentCode {raw_code!r} != {key.document_code!r}")

    competitors = payload.get("competitiors")
    if competitors is not None:
        if not isinstance(competitors, list):
            problems.append("non-list 'competitiors'")
        else:
            for idx, item in enumerate(competitors):
                if not isinstance(item, dict):
                    problems.append(f"competitiors[{idx}] is not an object")

    received_count = count_match_card_received(payload)
    if received_count == 0:
        problems.append("empty match card payload")

    result_status = extract_match_card_result_status(payload)
    return Checked(
        received_count,
        error=rows_error(problems),
        facts={
            "result_status": result_status or "unknown",
            "competitors": len(competitors) if isinstance(competitors, list) else 0,
        },
    )


NATIONALS_MATCH_CARDS = Endpoint[NationalsMatchCardKey, UkNationalsClient](
    name="uk_nationals_match_card",
    endpoint=ENDPOINT_UK_NATIONALS_MATCH_CARD,
    unit="match",
    found_label="cards",
    fetch=lambda client, key: client.fetch_match_card_details(
        key.event_id, key.document_code
    ),
    check=check_payload,
    raw_table="ingest_uk.nationals_match_cards_raw",
    entity_key=lambda key: f"{key.event_id}:{key.document_code}",
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[NationalsMatchCardKey, str | None]]:
    if event_ids is None:
        return pending_nationals_match_cards(connection)
    requested = check_known_nationals_event_ids(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_EVENT_MATCH_CARDS_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [(_row_to_match_card_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-uk-nationals-matches-collect``."""
    return collector_main(
        NATIONALS_MATCH_CARDS,
        argv,
        description=(
            "Fetch pending English Senior National Championships match cards "
            "into ingest_uk.nationals_match_cards_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit registered UK Nationals EventIds to collect (e.g. 6002 6014), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UkNationalsClient,
        land_chunk=land_nationals_match_cards_chunk,
        ingest_schema="ingest_uk",
        ids_type=parse_nationals_event_id_arg,
        concurrency=lambda settings: settings.uk_nationals_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
