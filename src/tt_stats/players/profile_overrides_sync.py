"""Sync players missing hand/grip/style into player_profile_overrides.csv."""

from __future__ import annotations

import argparse
import csv
import io
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger

logger = get_logger(__name__)

DEFAULT_CSV_PATH = project_root() / "dbt" / "seeds" / "player_profile_overrides.csv"

CSV_FIELDNAMES: tuple[str, ...] = (
    "ittf_id",
    "source_system",
    "source_player_id",
    "player_name",
    "country_code",
    "dob",
    "hand",
    "grip",
    "style",
    "notes",
)

RowKey = tuple[int, str, str]

_MISSING_PROFILES_QUERY = """
select
    p.ittf_id,
    case
        when p.ittf_id is null and t.canonical_ttbl_player_id is not null
            then 'ttbl'
        when p.ittf_id is null and td.canonical_ttbl_damen_player_id is not null
            then 'ttbl_damen'
        when p.ittf_id is null and tl.canonical_tleague_player_id is not null
            then 'tleague'
    end as source_system,
    case
        when p.ittf_id is null
            then coalesce(
                t.canonical_ttbl_player_id,
                td.canonical_ttbl_damen_player_id,
                tl.canonical_tleague_player_id
            )
    end as source_player_id,
    p.player_name,
    coalesce(p.organization_code, p.country_code) as country_code,
    p.dob,
    p.hand,
    p.grip,
    p.style,
    (
        p.hand is null
        or p.grip is null
        or p.style is null
    ) as is_missing_profile
from marts.dim_players as p
left join marts_ttbl.dim_players as t
    on p.player_sk = t.player_sk
left join marts_ttbl_damen.dim_players as td
    on p.player_sk = td.player_sk
left join marts_tleague.dim_players as tl
    on p.player_sk = tl.player_sk
where
    (
        p.ittf_id is not null
        or t.canonical_ttbl_player_id is not null
        or td.canonical_ttbl_damen_player_id is not null
        or tl.canonical_tleague_player_id is not null
    )
    and (
        p.hand is null
        or p.grip is null
        or p.style is null
        or p.ittf_id = any(%s)
        or (
            p.ittf_id is null
            and coalesce(
                'ttbl:' || t.canonical_ttbl_player_id,
                'ttbl_damen:' || td.canonical_ttbl_damen_player_id,
                'tleague:' || tl.canonical_tleague_player_id
            ) = any(%s)
        )
    )
order by
    (p.ittf_id is null) asc,
    p.ittf_id asc nulls last,
    coalesce(
        t.canonical_ttbl_player_id,
        td.canonical_ttbl_damen_player_id,
        tl.canonical_tleague_player_id
    ) asc nulls last
"""

_TTBL_KEY_REDIRECTS_QUERY = """
select distinct
    m.permanent_player_id as raw_player_id,
    t.canonical_ttbl_player_id as canonical_player_id,
    t.ittf_id
from intermediate_ttbl.int_ttbl_player_id_map as m
inner join marts_ttbl.dim_players as t
    on m.canonical_ttbl_player_id = t.canonical_ttbl_player_id
where
    m.permanent_player_id = any(%s)
    and (
        t.ittf_id is not null
        or t.canonical_ttbl_player_id <> m.permanent_player_id
    )
"""

_TTBL_DAMEN_KEY_REDIRECTS_QUERY = """
select distinct
    m.person_id as raw_player_id,
    td.canonical_ttbl_damen_player_id as canonical_player_id,
    td.ittf_id
from intermediate_ttbl_damen.int_ttbl_damen_player_id_map as m
inner join marts_ttbl_damen.dim_players as td
    on m.canonical_ttbl_damen_player_id = td.canonical_ttbl_damen_player_id
where
    m.person_id = any(%s)
    and (
        td.ittf_id is not null
        or td.canonical_ttbl_damen_player_id <> m.person_id
    )
"""

_TLEAGUE_KEY_REDIRECTS_QUERY = """
select distinct
    m.player_id as raw_player_id,
    tl.canonical_tleague_player_id as canonical_player_id,
    tl.ittf_id
from intermediate_tleague.int_tleague_player_id_map as m
inner join marts_tleague.dim_players as tl
    on m.canonical_tleague_player_id = tl.canonical_tleague_player_id
where
    m.player_id = any(%s)
    and (
        tl.ittf_id is not null
        or tl.canonical_tleague_player_id <> m.player_id
    )
"""


@dataclass(frozen=True)
class PlayerProfileMetadata:
    """Warehouse metadata for one player used to backfill/append CSV rows."""

    ittf_id: str | None
    player_name: str
    dob: date | None
    hand: str | None
    grip: str | None
    style: str | None
    is_missing_profile: bool
    source_system: str | None = None
    source_player_id: str | None = None
    country_code: str | None = None


@dataclass(frozen=True)
class SyncResult:
    """Summary of one player-profile-overrides CSV sync."""

    csv_path: Path
    existing_rows: int
    added_rows: int
    backfilled_rows: int
    total_rows: int
    wrote_file: bool
    skipped_reason: str | None = None


def _make_row_key(
    ittf_id: str | None,
    source_system: str | None,
    source_player_id: str | None,
) -> RowKey | None:
    clean_ittf = (ittf_id or "").strip()
    if clean_ittf:
        return (0, clean_ittf, "")
    clean_sys = (source_system or "").strip().lower()
    clean_pid = (source_player_id or "").strip()
    if clean_sys and clean_pid:
        return (1, clean_sys, clean_pid)
    return None


def _sort_key(key: RowKey) -> tuple[int, int, str, str]:
    kind, primary, secondary = key
    if kind == 0:
        if primary.isdigit():
            return (0, int(primary), primary, "")
        return (1, 0, primary, "")
    return (2, 0, primary, secondary)


def read_profile_overrides_csv(csv_path: Path) -> list[dict[str, str]]:
    """Read existing rows from ``player_profile_overrides.csv`` if present."""
    if not csv_path.exists():
        return []
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for line_num, raw in enumerate(reader, start=2):
            cleaned = {k: (v or "").strip() for k, v in raw.items() if k is not None}
            key = _make_row_key(
                cleaned.get("ittf_id"),
                cleaned.get("source_system"),
                cleaned.get("source_player_id"),
            )
            if key is not None:
                rows.append(cleaned)
            elif any(cleaned.values()):
                logger.warning(
                    "Skipping incomplete key on line %d of %s: %r",
                    line_num,
                    csv_path,
                    cleaned,
                )
    return rows


def merge_profile_override_rows(
    existing_rows: Sequence[Mapping[str, str]],
    warehouse_players: Iterable[PlayerProfileMetadata],
    key_redirects: Mapping[RowKey, RowKey] | None = None,
) -> tuple[list[dict[str, str]], int, int]:
    """Merge existing manual rows with players missing hand, grip, or style.

    Rules:
    - Never drop an existing row from the CSV (unless promoted onto its new
      canonical key via ``key_redirects``, preserving all manual fields).
    - Never overwrite non-empty ``player_name``, ``country_code``, ``dob``,
      ``hand``, ``grip``, ``style``, or ``notes`` on existing rows.
    - Backfill blank ``player_name`` / ``country_code`` / ``dob`` on existing
      rows from ``warehouse_players`` when available.
    - Append players with ``is_missing_profile=True`` not yet in the CSV,
      pre-filling any already-known ``country_code``, ``dob``, ``hand``,
      ``grip``, or ``style`` values.
    - Return rows sorted deterministically (ITTF-keyed rows ascending first,
      followed by non-ITTF source-keyed rows), plus ``(added, backfilled)``.
    """
    redirects = key_redirects or {}
    meta_by_key: dict[RowKey, PlayerProfileMetadata] = {}
    for pl in warehouse_players:
        key = _make_row_key(pl.ittf_id, pl.source_system, pl.source_player_id)
        if key is not None:
            meta_by_key[key] = pl

    merged: dict[RowKey, dict[str, str]] = {}
    backfilled = 0

    # Process non-redirected rows first so existing canonical rows keep priority
    # over any superseded source-keyed row being promoted onto the same key.
    ordered_existing: list[tuple[bool, RowKey, Mapping[str, str]]] = []
    for raw in existing_rows:
        ittf_id = raw.get("ittf_id", "").strip()
        source_system = "" if ittf_id else raw.get("source_system", "").strip().lower()
        source_player_id = "" if ittf_id else raw.get("source_player_id", "").strip()
        orig_key = _make_row_key(ittf_id, source_system, source_player_id)
        if orig_key is None:
            continue
        is_redirected = orig_key in redirects and redirects[orig_key] != orig_key
        ordered_existing.append((is_redirected, orig_key, raw))
    ordered_existing.sort(key=lambda item: item[0])

    for is_redirected, orig_key, raw in ordered_existing:
        target_key = redirects.get(orig_key, orig_key)
        is_ittf = target_key[0] == 0
        meta = meta_by_key.get(target_key)

        existing_name = raw.get("player_name", "").strip()
        existing_country = raw.get("country_code", "").strip()
        existing_dob = raw.get("dob", "").strip()

        player_name = existing_name
        if not player_name and meta is not None:
            player_name = meta.player_name

        country_code = existing_country
        if not country_code and meta is not None and meta.country_code:
            country_code = meta.country_code.strip()

        dob_str = existing_dob
        if not dob_str and meta is not None and meta.dob is not None:
            dob_str = meta.dob.isoformat()

        candidate = {
            "ittf_id": target_key[1] if is_ittf else "",
            "source_system": "" if is_ittf else target_key[1],
            "source_player_id": "" if is_ittf else target_key[2],
            "player_name": player_name,
            "country_code": country_code,
            "dob": dob_str,
            "hand": raw.get("hand", "").strip(),
            "grip": raw.get("grip", "").strip(),
            "style": raw.get("style", "").strip(),
            "notes": raw.get("notes", "").strip(),
        }

        if target_key in merged:
            current = merged[target_key]
            changed = False
            for field in (
                "player_name",
                "country_code",
                "dob",
                "hand",
                "grip",
                "style",
                "notes",
            ):
                if not current[field] and candidate[field]:
                    current[field] = candidate[field]
                    changed = True
            if changed or is_redirected:
                backfilled += 1
        else:
            if (
                is_redirected
                or player_name != existing_name
                or country_code != existing_country
                or dob_str != existing_dob
            ):
                backfilled += 1
            merged[target_key] = candidate

    added = 0
    for key in sorted(meta_by_key, key=_sort_key):
        meta = meta_by_key[key]
        if not meta.is_missing_profile or key in merged:
            continue
        is_ittf = key[0] == 0
        merged[key] = {
            "ittf_id": key[1] if is_ittf else "",
            "source_system": "" if is_ittf else key[1],
            "source_player_id": "" if is_ittf else key[2],
            "player_name": meta.player_name,
            "country_code": (meta.country_code or "").strip(),
            "dob": meta.dob.isoformat() if meta.dob else "",
            "hand": meta.hand or "",
            "grip": meta.grip or "",
            "style": meta.style or "",
            "notes": "",
        }
        added += 1

    ordered_rows = [merged[k] for k in sorted(merged, key=_sort_key)]
    return ordered_rows, added, backfilled


def render_profile_overrides_csv(rows: Sequence[Mapping[str, str]]) -> str:
    """Serialize merged rows to deterministic UTF-8 CSV text (LF newlines)."""
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=CSV_FIELDNAMES,
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _required_table_exists(conn: Connection[Any]) -> bool:
    """Return True when unified, TTBL, TTBL Damen, and T.League dim_players exist."""
    row = conn.execute(
        """
        select
            to_regclass('marts.dim_players') is not null
            and to_regclass('marts_ttbl.dim_players') is not null
            and to_regclass('marts_ttbl_damen.dim_players') is not null
            and to_regclass('marts_tleague.dim_players') is not null
                as has_dim_players
        """
    ).fetchone()
    if row is None:
        return False
    return bool(row["has_dim_players"])


def _fetch_source_key_redirects(
    conn: Connection[Any],
    *,
    source_system: str,
    id_map_table: str,
    query: str,
    existing_ids: Sequence[str],
) -> dict[RowKey, RowKey]:
    """Return canonical key redirects for one league's non-ITTF rows."""
    if not existing_ids:
        return {}
    has_map_row = conn.execute(
        "select to_regclass(%s) is not null as has_id_map",
        (id_map_table,),
    ).fetchone()
    if not has_map_row or not bool(has_map_row["has_id_map"]):
        return {}
    rows = conn.execute(query, (list(existing_ids),)).fetchall()
    redirects: dict[RowKey, RowKey] = {}
    for r in rows:
        raw_pid = str(r["raw_player_id"])
        ittf_id = str(r["ittf_id"]).strip() if r["ittf_id"] is not None else ""
        canonical_pid = str(r["canonical_player_id"]).strip()
        if ittf_id:
            redirects[(1, source_system, raw_pid)] = (0, ittf_id, "")
        elif canonical_pid and canonical_pid != raw_pid:
            redirects[(1, source_system, raw_pid)] = (1, source_system, canonical_pid)
    return redirects


def fetch_ttbl_key_redirects(
    conn: Connection[Any],
    existing_ttbl_ids: Sequence[str],
) -> dict[RowKey, RowKey]:
    """Return canonical key redirects for TTBL rows reconciled to ITTF or merged."""
    return _fetch_source_key_redirects(
        conn,
        source_system="ttbl",
        id_map_table="intermediate_ttbl.int_ttbl_player_id_map",
        query=_TTBL_KEY_REDIRECTS_QUERY,
        existing_ids=existing_ttbl_ids,
    )


def fetch_ttbl_damen_key_redirects(
    conn: Connection[Any],
    existing_ttbl_damen_ids: Sequence[str],
) -> dict[RowKey, RowKey]:
    """Return canonical key redirects for TTBL Damen rows reconciled or merged."""
    return _fetch_source_key_redirects(
        conn,
        source_system="ttbl_damen",
        id_map_table="intermediate_ttbl_damen.int_ttbl_damen_player_id_map",
        query=_TTBL_DAMEN_KEY_REDIRECTS_QUERY,
        existing_ids=existing_ttbl_damen_ids,
    )


def fetch_tleague_key_redirects(
    conn: Connection[Any],
    existing_tleague_ids: Sequence[str],
) -> dict[RowKey, RowKey]:
    """Return canonical key redirects for T.League rows reconciled or merged."""
    return _fetch_source_key_redirects(
        conn,
        source_system="tleague",
        id_map_table="intermediate_tleague.int_tleague_player_id_map",
        query=_TLEAGUE_KEY_REDIRECTS_QUERY,
        existing_ids=existing_tleague_ids,
    )


def fetch_player_profile_metadata(
    conn: Connection[Any],
    existing_ittf_ids: Sequence[str],
    existing_source_keys: Sequence[str] = (),
) -> list[PlayerProfileMetadata] | None:
    """Fetch players missing profile attributes plus metadata for existing CSV rows.

    Returns ``None`` if ``marts.dim_players``, ``marts_ttbl.dim_players``,
    ``marts_ttbl_damen.dim_players``, or ``marts_tleague.dim_players`` has not
    been built yet.
    """
    if not _required_table_exists(conn):
        return None
    rows = conn.execute(
        _MISSING_PROFILES_QUERY,
        (list(existing_ittf_ids), list(existing_source_keys)),
    ).fetchall()
    return [
        PlayerProfileMetadata(
            ittf_id=str(r["ittf_id"]) if r["ittf_id"] is not None else None,
            source_system=(
                str(r["source_system"]) if r["source_system"] is not None else None
            ),
            source_player_id=(
                str(r["source_player_id"])
                if r["source_player_id"] is not None
                else None
            ),
            player_name=str(r["player_name"] or ""),
            country_code=(
                str(r["country_code"]) if r["country_code"] is not None else None
            ),
            dob=r["dob"],
            hand=r["hand"],
            grip=r["grip"],
            style=r["style"],
            is_missing_profile=bool(r["is_missing_profile"]),
        )
        for r in rows
    ]


def sync_profile_overrides_csv(
    csv_path: Path = DEFAULT_CSV_PATH,
    conn: Connection[Any] | None = None,
) -> SyncResult:
    """Sync players missing hand/grip/style into ``player_profile_overrides.csv``."""
    existing_rows = read_profile_overrides_csv(csv_path)
    existing_ittf_ids = [
        r["ittf_id"] for r in existing_rows if r.get("ittf_id", "").strip()
    ]
    existing_source_keys = [
        f"{r['source_system'].lower()}:{r['source_player_id']}"
        for r in existing_rows
        if not r.get("ittf_id", "").strip()
        and r.get("source_system", "").strip()
        and r.get("source_player_id", "").strip()
    ]
    existing_ttbl_ids = [
        r["source_player_id"]
        for r in existing_rows
        if not r.get("ittf_id", "").strip()
        and r.get("source_system", "").strip().lower() == "ttbl"
        and r.get("source_player_id", "").strip()
    ]
    existing_ttbl_damen_ids = [
        r["source_player_id"]
        for r in existing_rows
        if not r.get("ittf_id", "").strip()
        and r.get("source_system", "").strip().lower() == "ttbl_damen"
        and r.get("source_player_id", "").strip()
    ]
    existing_tleague_ids = [
        r["source_player_id"]
        for r in existing_rows
        if not r.get("ittf_id", "").strip()
        and r.get("source_system", "").strip().lower() == "tleague"
        and r.get("source_player_id", "").strip()
    ]

    def _fetch(
        active_conn: Connection[Any],
    ) -> tuple[list[PlayerProfileMetadata] | None, dict[RowKey, RowKey]]:
        if not _required_table_exists(active_conn):
            return None, {}
        redirects = {
            **fetch_ttbl_key_redirects(active_conn, existing_ttbl_ids),
            **fetch_ttbl_damen_key_redirects(active_conn, existing_ttbl_damen_ids),
            **fetch_tleague_key_redirects(active_conn, existing_tleague_ids),
        }
        query_ittf_ids = list(
            dict.fromkeys(
                [
                    *existing_ittf_ids,
                    *(k[1] for k in redirects.values() if k[0] == 0),
                ]
            )
        )
        query_source_keys = list(
            dict.fromkeys(
                [
                    *existing_source_keys,
                    *(f"{k[1]}:{k[2]}" for k in redirects.values() if k[0] == 1),
                ]
            )
        )
        meta = fetch_player_profile_metadata(
            active_conn,
            query_ittf_ids,
            query_source_keys,
        )
        return meta, redirects

    if conn is None:
        with get_connection() as managed_conn:
            metadata, key_redirects = _fetch(managed_conn)
    else:
        metadata, key_redirects = _fetch(conn)

    if metadata is None:
        reason = (
            "marts.dim_players, marts_ttbl.dim_players, "
            "marts_ttbl_damen.dim_players, or marts_tleague.dim_players "
            "not built yet"
        )
        logger.warning("Skipping player profile overrides CSV sync: %s", reason)
        return SyncResult(
            csv_path=csv_path,
            existing_rows=len(existing_rows),
            added_rows=0,
            backfilled_rows=0,
            total_rows=len(existing_rows),
            wrote_file=False,
            skipped_reason=reason,
        )

    merged_rows, added, backfilled = merge_profile_override_rows(
        existing_rows,
        metadata,
        key_redirects=key_redirects,
    )
    rendered = render_profile_overrides_csv(merged_rows)
    previous = csv_path.read_text(encoding="utf-8") if csv_path.exists() else ""

    if rendered == previous:
        logger.info(
            "player_profile_overrides.csv already up to date (%d rows)",
            len(merged_rows),
        )
        return SyncResult(
            csv_path=csv_path,
            existing_rows=len(existing_rows),
            added_rows=0,
            backfilled_rows=0,
            total_rows=len(merged_rows),
            wrote_file=False,
        )

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.write_text(rendered, encoding="utf-8")
    logger.info(
        "Synced %s: %d total (+%d added, %d backfilled)",
        csv_path,
        len(merged_rows),
        added,
        backfilled,
    )
    return SyncResult(
        csv_path=csv_path,
        existing_rows=len(existing_rows),
        added_rows=added,
        backfilled_rows=backfilled,
        total_rows=len(merged_rows),
        wrote_file=True,
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Append players missing hand, grip, or style to "
            "dbt/seeds/player_profile_overrides.csv without overwriting manual edits."
        )
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help=f"Target player profile overrides CSV path (default: {DEFAULT_CSV_PATH})",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-player-profile-overrides-sync``."""
    configure_logging()
    args = _parse_args(argv)
    result = sync_profile_overrides_csv(args.csv)
    if result.skipped_reason:
        print(  # noqa: T201
            f"Skipped player profile overrides sync: {result.skipped_reason}"
        )
    elif result.wrote_file:
        print(  # noqa: T201
            f"Synced {result.csv_path}: {result.total_rows} rows "
            f"(+{result.added_rows} added, {result.backfilled_rows} backfilled)"
        )
    else:
        print(  # noqa: T201
            f"{result.csv_path} already up to date ({result.total_rows} rows)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
