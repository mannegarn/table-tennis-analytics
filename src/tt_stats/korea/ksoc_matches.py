"""Collect KSOC match scorecards (``INF306.do``, ``div.pcView``) into raw table."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.korea_api import KsocClient
from tt_stats.core.clients.korea_routes import KsocGubun, KsocPcntGbn
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KSOC_MATCH
from tt_stats.korea.discover import (
    check_known_ksoc_events,
    parse_ksoc_to_cd_arg,
    validate_optional_limit,
)
from tt_stats.korea.land import (
    KsocMatchKey,
    count_ksoc_match_detail,
    land_ksoc_matches_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_MATCHES_SQL = """
SELECT
    p.to_cd,
    p.kind_cd,
    p.detail_class_cd,
    p.gubun,
    p.match_slot_key,
    p.pcnt_gbn,
    p.rh_cd,
    p.nsl_round,
    p.group_cd,
    p.game_cd,
    p.round_label_ko,
    p.search_vo,
    p.reason
FROM ingest_korea.ksoc_matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_end_date DESC NULLS LAST,
    p.to_cd ASC,
    p.detail_class_cd ASC,
    p.gubun ASC,
    p.match_slot_key ASC;
"""

_EXPLICIT_MATCHES_SQL = """
SELECT DISTINCT ON (
    sr.to_cd,
    sr.detail_class_cd,
    btrim(m.value ->> 'gubun'),
    btrim(m.value ->> 'match_slot_key')
)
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
    END AS search_vo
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
WHERE sr.to_cd = ANY(%(event_ids)s::text[])
  AND jsonb_typeof(m.value) = 'object'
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
ORDER BY
    sr.to_cd ASC,
    sr.detail_class_cd ASC,
    btrim(m.value ->> 'gubun') ASC,
    btrim(m.value ->> 'match_slot_key') ASC,
    sr.kind_cd ASC;
"""


def _row_to_match_key(row: dict[str, Any]) -> KsocMatchKey:
    raw_vo = row.get("search_vo")
    vo_pairs: tuple[tuple[str, str], ...] = ()
    if isinstance(raw_vo, dict):
        vo_pairs = tuple(
            sorted(
                (str(k), str(v))
                for k, v in raw_vo.items()
                if isinstance(k, str) and isinstance(v, str)
            )
        )
    return KsocMatchKey(
        to_cd=str(row["to_cd"]),
        kind_cd=str(row["kind_cd"]),
        detail_class_cd=str(row["detail_class_cd"]),
        gubun=cast(KsocGubun, str(row["gubun"])),
        match_slot_key=str(row["match_slot_key"]),
        pcnt_gbn=cast(KsocPcntGbn, str(row["pcnt_gbn"] or "I")),
        rh_cd=str(row["rh_cd"]) if row.get("rh_cd") else None,
        nsl_round=str(row["nsl_round"]) if row.get("nsl_round") else None,
        group_cd=str(row["group_cd"]) if row.get("group_cd") else None,
        game_cd=str(row["game_cd"]) if row.get("game_cd") else None,
        round_label_ko=(
            str(row["round_label_ko"]) if row.get("round_label_ko") else None
        ),
        search_vo=vo_pairs,
    )


def pending_ksoc_matches(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[KsocMatchKey, str]]:
    """Return ``(KsocMatchKey, reason)`` pairs pending ``INF306.do`` scorecard fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MATCHES_SQL).fetchall()
    queue = [(_row_to_match_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(key: KsocMatchKey, payload: object) -> Checked:
    """Validate one parsed ``INF306.do`` match scorecard JSON object."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for KSOC match {key.entity_key}, "
            f"got {type(payload).__name__}"
        )
    if (
        payload.get("to_cd") != key.to_cd
        or payload.get("detail_class_cd") != key.detail_class_cd
        or payload.get("gubun") != key.gubun
        or payload.get("match_slot_key") != key.match_slot_key
    ):
        raise PayloadShapeError(
            f"KSOC match payload keys mismatch requested {key.entity_key}"
        )
    sets = payload.get("sets")
    if not isinstance(sets, list):
        raise PayloadShapeError(f"KSOC match {key.entity_key} missing 'sets' list")
    problems: list[str] = []
    for idx, item in enumerate(sets):
        if not isinstance(item, dict):
            problems.append(f"sets[{idx}] is not an object")
            continue
        for field_name in ("game_number", "p1_points", "p2_points"):
            val = item.get(field_name)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                problems.append(f"sets[{idx}].{field_name} invalid: {val!r}")

    return Checked(
        received_count=count_ksoc_match_detail(payload),
        error=rows_error(problems),
        facts={
            "sets": len(sets),
            "has_ids": bool(payload.get("p1_id_no") and payload.get("p2_id_no")),
        },
    )


KSOC_MATCHES = Endpoint[KsocMatchKey, KsocClient](
    name="korea_ksoc_matches",
    endpoint=ENDPOINT_KOREA_KSOC_MATCH,
    unit="match",
    found_label="scorecards",
    fetch=lambda client, key: client.fetch_match_detail(
        to_cd=key.to_cd,
        kind_cd=key.kind_cd,
        detail_class_cd=key.detail_class_cd,
        gubun=key.gubun,
        match_slot_key=key.match_slot_key,
        pcnt_gbn=key.pcnt_gbn,
        rh_cd=key.rh_cd,
        nsl_round=key.nsl_round,
        group_cd=key.group_cd,
        game_cd=key.game_cd,
        search_vo=key.search_vo_dict(),
        round_label_ko=key.round_label_ko,
    ),
    check=check_payload,
    raw_table="ingest_korea.ksoc_matches_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[str] | None,
) -> Sequence[tuple[KsocMatchKey, str | None]]:
    if event_ids is None:
        return pending_ksoc_matches(connection)
    requested = check_known_ksoc_events(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_MATCHES_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [(_row_to_match_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-ksoc-matches-collect``."""
    return collector_main(
        KSOC_MATCHES,
        argv,
        description=(
            "Fetch pending KSOC senior singles match scorecards via INF306.do "
            "into ingest_korea.ksoc_matches_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit KSOC to_cd codes whose scheduled matches should be "
            "collected, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=KsocClient,
        land_chunk=land_ksoc_matches_chunk,
        ingest_schema="ingest_korea",
        ids_type=parse_ksoc_to_cd_arg,
        concurrency=lambda settings: settings.korea_ksoc_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
