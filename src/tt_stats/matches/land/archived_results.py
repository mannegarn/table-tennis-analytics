"""Land WTT archived officialresult.json payloads into match_details_raw."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.logging_config import get_logger
from tt_stats.core.sql_files import load_sql
from tt_stats.matches.land.match_details import UNPACK_PLAYERS_SQL_PATH

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

SOURCE = "wtt_archived_results"

_UPSERT_MATCH_DETAILS_SQL = """
INSERT INTO ingest_wtt.match_details_raw (
    event_id,
    document_code,
    payload,
    http_status,
    payload_sha256,
    source,
    fetched_at
)
VALUES (%s, %s, %s, 200, %s, %s, %s)
ON CONFLICT (event_id, document_code) DO UPDATE SET
    payload = CASE
        WHEN ingest_wtt.match_details_raw.payload_sha256 = EXCLUDED.payload_sha256
        THEN ingest_wtt.match_details_raw.payload
        ELSE EXCLUDED.payload
    END,
    http_status = EXCLUDED.http_status,
    payload_sha256 = EXCLUDED.payload_sha256,
    source = EXCLUDED.source,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_wtt.match_details_raw.http_status = 404
   OR ingest_wtt.match_details_raw.payload = '{}'::jsonb
   OR (
       COALESCE(
           ingest_wtt.match_details_raw.payload ->> 'resultStatus', ''
       ) <> 'OFFICIAL'
       AND COALESCE(EXCLUDED.payload ->> 'resultStatus', '') = 'OFFICIAL'
   )
RETURNING 1;
"""

_UPSERT_FETCH_SQL = """
INSERT INTO ingest_wtt.archived_results_fetches (
    event_id,
    http_status,
    rows_total,
    match_cards_found,
    match_cards_landed,
    payload_sha256,
    fetched_at
)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (event_id) DO UPDATE SET
    http_status = EXCLUDED.http_status,
    rows_total = EXCLUDED.rows_total,
    match_cards_found = EXCLUDED.match_cards_found,
    match_cards_landed = EXCLUDED.match_cards_landed,
    payload_sha256 = EXCLUDED.payload_sha256,
    fetched_at = EXCLUDED.fetched_at,
    ingested_at = now()
WHERE ingest_wtt.archived_results_fetches.http_status = 404
   OR ingest_wtt.archived_results_fetches.match_cards_found = 0
   OR EXCLUDED.match_cards_found
      >= ingest_wtt.archived_results_fetches.match_cards_found
RETURNING 1;
"""


def _extract_cards(payload: Any) -> list[tuple[str, dict[str, Any]]]:
    """Return ``(document_code, match_card)`` pairs for non-null cards."""
    if not isinstance(payload, list):
        raise ValueError(
            f"expected archived results list, got {type(payload).__name__}"
        )

    cards: list[tuple[str, dict[str, Any]]] = []
    for index, row in enumerate(payload):
        if not isinstance(row, dict):
            raise ValueError(
                f"archived result row {index} is not an object: {type(row).__name__}"
            )
        card = row.get("match_card")
        if card is None:
            continue
        if not isinstance(card, dict):
            raise ValueError(
                f"archived result row {index} match_card is not an object: "
                f"{type(card).__name__}"
            )
        raw_code = card.get("documentCode")
        if not isinstance(raw_code, str) or not raw_code.strip():
            raise ValueError(
                f"archived result row {index} match_card missing documentCode"
            )
        cards.append((raw_code.strip(), card))
    return cards


def _canonical_sha256(card: dict[str, Any]) -> str:
    """Canonical JSON SHA-256 matching ``tt_stats.matches.backup_seed``."""
    canonical = json.dumps(card, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def land_archived_results(
    connection: Connection[Any],
    summary: FetchSummary[int],
    payload: Any,
    *,
    unpack: bool = True,
) -> list[int]:
    """Land one event's archived officialresult.json payload in one transaction.

    Upserts non-null ``match_card`` entries into ``ingest_wtt.match_details_raw``
    for missing, 404/empty, or non-``OFFICIAL`` rows (when the archive holds
    ``OFFICIAL``), unpacks players for newly landed rows, and records fetch facts
    in ``ingest_wtt.archived_results_fetches``. Returns ``[event_id]`` when the
    event-level fetch record overwrite guard rejects a transient 404 or shrunken
    partial response.
    """
    if summary.error is not None:
        raise ValueError(
            f"cannot land a failed archived results fetch: {summary.error}"
        )
    if summary.status_code is None or summary.payload_sha256 is None:
        raise ValueError("summary is missing status or payload hash")

    event_id = summary.key
    if summary.status_code == 404:
        rows_total = 0
        cards: list[tuple[str, dict[str, Any]]] = []
    else:
        cards = _extract_cards(payload)
        rows_total = len(payload)

    match_cards_found = len(cards)
    raw_params: list[tuple[Any, ...]] = [
        (
            event_id,
            document_code,
            Jsonb(card),
            _canonical_sha256(card),
            SOURCE,
            summary.fetched_at,
        )
        for document_code, card in cards
    ]
    unpack_params: list[dict[str, Any]] = [
        {"event_id": event_id, "document_code": document_code}
        for document_code, _card in cards
    ]
    unpack_sql = load_sql(UNPACK_PLAYERS_SQL_PATH) if unpack else None

    match_cards_landed = 0
    fetch_blocked = False
    with connection.transaction(), connection.cursor() as cursor:
        if raw_params:
            cursor.executemany(_UPSERT_MATCH_DETAILS_SQL, raw_params, returning=True)
            landed_unpack_params: list[dict[str, Any]] = []
            for index, unpack_param in enumerate(unpack_params):
                if index > 0 and not cursor.nextset():
                    break
                if cursor.fetchone() is not None:
                    landed_unpack_params.append(unpack_param)

            match_cards_landed = len(landed_unpack_params)
            if unpack_sql is not None and landed_unpack_params:
                cursor.executemany(unpack_sql.encode("utf-8"), landed_unpack_params)

        fetch_written = cursor.execute(
            _UPSERT_FETCH_SQL,
            (
                event_id,
                summary.status_code,
                rows_total,
                match_cards_found,
                match_cards_landed,
                summary.payload_sha256,
                summary.fetched_at,
            ),
        ).fetchone()
        fetch_blocked = fetch_written is None

    if fetch_blocked:
        logger.warning(
            "archived_results_overwrite_blocked",
            extra={
                "event_id": event_id,
                "http_status": summary.status_code,
                "rows_total": rows_total,
                "match_cards_found": match_cards_found,
                "reason": summary.reason,
            },
        )
        return [event_id]

    logger.debug(
        "archived_results_landed",
        extra={
            "event_id": event_id,
            "http_status": summary.status_code,
            "rows_total": rows_total,
            "match_cards_found": match_cards_found,
            "match_cards_landed": match_cards_landed,
        },
    )
    return []
