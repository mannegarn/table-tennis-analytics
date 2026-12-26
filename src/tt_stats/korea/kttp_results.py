"""Collect KTTP competition results (``cp_result``) into ``kttp_results_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.korea_api import KttpClient
from tt_stats.core.clients.korea_routes import KttpCompetitionType
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KTTP_RESULTS
from tt_stats.korea.discover import (
    parse_kttp_comp_key_arg,
    validate_optional_limit,
)
from tt_stats.korea.land import (
    KttpCompetitionKey,
    count_kttp_results_cards,
    land_kttp_results_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_KTTP_RESULTS_SQL = """
SELECT
    p.competition_key,
    p.competition_num,
    p.competition_type,
    p.competition_year,
    p.competition_name_ko,
    p.reason
FROM ingest_korea.kttp_results_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'current_year_stale' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_year_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.competition_year DESC,
    p.competition_num DESC;
"""

_EXPLICIT_KTTP_COMPS_SQL = """
SELECT
    kt.competition_key,
    kt.competition_num,
    kt.competition_type,
    kt.competition_year,
    kt.competition_name_ko
FROM ingest_korea.kttp_competition_targets AS kt
WHERE kt.competition_key = ANY(%(comp_keys)s::text[])
ORDER BY kt.competition_year DESC, kt.competition_num DESC;
"""


def _row_to_comp_key(row: dict[str, Any]) -> KttpCompetitionKey:
    return KttpCompetitionKey(
        competition_key=str(row["competition_key"]),
        competition_num=int(row["competition_num"]),
        competition_type=cast(KttpCompetitionType, str(row["competition_type"])),
        competition_year=int(row["competition_year"]),
        competition_name_ko=str(row["competition_name_ko"]),
    )


def pending_kttp_results(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[KttpCompetitionKey, str]]:
    """Return ``(KttpCompetitionKey, reason)`` pairs pending ``cp_result`` fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_KTTP_RESULTS_SQL).fetchall()
    queue = [(_row_to_comp_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(key: KttpCompetitionKey, payload: object) -> Checked:
    """Validate one parsed KTTP ``cp_result`` competition JSON object."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for KTTP results {key.competition_key}, "
            f"got {type(payload).__name__}"
        )
    if payload.get("competition_key") != key.competition_key:
        raise PayloadShapeError(
            f"KTTP results competition_key {payload.get('competition_key')!r} "
            f"!= requested {key.competition_key!r}"
        )
    cards = payload.get("cards")
    if not isinstance(cards, list):
        raise PayloadShapeError(
            f"KTTP results {key.competition_key} missing 'cards' list"
        )
    total_count = payload.get("total_count")
    if isinstance(total_count, bool) or not isinstance(total_count, int):
        raise PayloadShapeError(
            f"KTTP results {key.competition_key} missing integer 'total_count'"
        )
    if len(cards) != total_count:
        raise PayloadShapeError(
            f"KTTP results {key.competition_key} len(cards)={len(cards)} "
            f"!= total_count={total_count}"
        )

    problems: list[str] = []
    seen_card_keys: set[str] = set()
    doubles_count = 0
    for idx, card in enumerate(cards):
        if not isinstance(card, dict):
            problems.append(f"cards[{idx}] is not an object")
            continue
        ckey = card.get("card_key")
        if not isinstance(ckey, str) or not ckey.strip() or "|" in ckey:
            problems.append(f"cards[{idx}].card_key invalid: {ckey!r}")
        elif ckey in seen_card_keys:
            problems.append(f"duplicate card_key {ckey!r}")
        else:
            seen_card_keys.add(ckey)
        if card.get("is_doubles") is True:
            doubles_count += 1

    count = count_kttp_results_cards(payload)
    return Checked(
        received_count=count,
        error=rows_error(problems),
        facts={
            "singles_cards": count - doubles_count,
            "doubles_cards": doubles_count,
        },
    )


KTTP_RESULTS = Endpoint[KttpCompetitionKey, KttpClient](
    name="korea_kttp_results",
    endpoint=ENDPOINT_KOREA_KTTP_RESULTS,
    unit="competition",
    found_label="cards",
    fetch=lambda client, key: client.fetch_competition_results(
        competition_year=key.competition_year,
        competition_num=key.competition_num,
        competition_type=key.competition_type,
        competition_name_ko=key.competition_name_ko,
    ),
    check=check_payload,
    raw_table="ingest_korea.kttp_results_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    settings: Settings,
    event_keys: list[str] | None,
) -> Sequence[tuple[KttpCompetitionKey, str | None]]:
    if event_keys is None:
        if not settings.korea_include_kttp:
            return []
        return pending_kttp_results(connection)
    deduped = list(dict.fromkeys(event_keys))
    rows = connection.execute(
        _EXPLICIT_KTTP_COMPS_SQL,
        {"comp_keys": deduped},
    ).fetchall()
    by_key = {str(row["competition_key"]): _row_to_comp_key(row) for row in rows}
    unknown = [ck for ck in deduped if ck not in by_key]
    if unknown:
        raise ValueError(
            f"Unknown KTTP competition_key(s) not in "
            f"ingest_korea.kttp_competition_targets: {unknown}; "
            "run tt-korea-discover first"
        )
    return [(by_key[ck], None) for ck in deduped]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-kttp-results-collect``."""
    return collector_main(
        KTTP_RESULTS,
        argv,
        description=(
            "Fetch pending KTTP competition results (cp_result) into "
            "ingest_korea.kttp_results_raw."
        ),
        ids_flag="--event-keys",
        ids_help=(
            "Explicit pipe-free KTTP competition keys (e.g. 23-T 16-L) to "
            "collect, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=KttpClient,
        land_chunk=land_kttp_results_chunk,
        ingest_schema="ingest_korea",
        ids_type=parse_kttp_comp_key_arg,
        concurrency=lambda settings: settings.korea_kttp_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
