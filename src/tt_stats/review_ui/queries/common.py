"""Shared display labels, read-only SQL helpers, and correction enrichments.

What this file owns:
- Read-only PostgreSQL execution helpers (`_readonly_scope`, `_run_readonly_query`)
  used across every Review UI tab.
- Human-readable source, table, action, and column labels (`TABLE_LABELS`,
  `LOG_ACTION_LABELS`, `format_source_label`, `field_label`).
- Identity candidate comparison pills (`describe_identity_fields`) and player
  cluster / profile override lookups (`_fetch_player_identity_keys`,
  `_load_active_profile_maps`, `_match_active_profile`).

Key design choices:
- Every query runs inside `SET TRANSACTION READ ONLY` with a strict
  `statement_timeout` (15s default, 10s for search) and `SET LOCAL jit = off`
  so ad-hoc dashboard queries never pay PostgreSQL LLVM JIT compile latency on
  mid-sized warehouse catalogs.
- Exact birth dates (`dob`) are returned only to localhost HTML templates for
  manual verification and are never logged or included in text summaries.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date
from typing import Any

import psycopg
from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.profile_keys import _discover_id_map_tables
from tt_stats.corrections.repository import list_corrections
from tt_stats.players.identity_review import _classify_override_row

logger = get_logger(__name__)

_READONLY_TIMEOUT_MS = "15000ms"
_SEARCH_TIMEOUT_MS = "10000ms"
_SCORE_WARNING_ROW_CAP = 500
_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")

# Used only when dbt/target/manifest.json has not been generated yet.
FALLBACK_REVIEW_SOURCES: tuple[str, ...] = (
    "wtt",
    "ttbl",
    "ttbl_damen",
    "tleague",
    "ettu",
    "pl_superliga",
    "mltt",
    "jtta",
    "uk",
    "china",
    "sweden",
    "results_ittf",
    "utt",
    "ukraine",
    "russia",
    "korea",
    "spain",
    "multisport",
    "germany_dm",
    "usa",
)

# Shared CTE SQL for counting senior singles matches per unified player_sk.
_PLAYER_MATCH_COUNTS_SQL = """
    SELECT player_sk, COUNT(*) AS matches_played
    FROM (
        SELECT p1_player_sk AS player_sk FROM marts.fct_senior_singles_matches
        UNION ALL
        SELECT p2_player_sk AS player_sk FROM marts.fct_senior_singles_matches
    ) AS u
    GROUP BY player_sk
"""
_EMPTY_PLAYER_MATCH_COUNTS_SQL = """
    SELECT NULL::bigint AS player_sk, 0::bigint AS matches_played WHERE FALSE
"""

# The same words name each kind of fix on every page and in every message.
TABLE_LABELS: dict[str, str] = {
    "player_identity": "Player link",
    "player_profile": "Player details",
    "event_sponsor": "Sponsor",
    "league_match_score": "League score",
    "wtt_match_score": "WTT score",
    "wtt_match_format": "WTT format",
    "wtt_match_player": "WTT match player",
    "wtt_deduced_match": "WTT deduced match",
    "wtt_player_alias": "WTT player merge",
    "dismissal": "Dismissed warning",
    "snapshot": "Backup",
}

# change_log.action values in plain words. The stored values stay the same.
LOG_ACTION_LABELS: dict[str, str] = {
    "insert": "Saved",
    "update": "Edited",
    "revert": "Undone",
    "reactivate": "Redone",
    "promote": "Moved to ITTF ID",
    "delete": "Deleted",
    "restore": "Restored from backup",
}

# Short words kept in capitals when a column name is turned into words.
_FIELD_WORD_CAPS: dict[str, str] = {
    "id": "ID",
    "ittf": "ITTF",
    "wtt": "WTT",
    "dob": "DOB",
    "sk": "SK",
}

_SOURCE_LABELS: dict[str, str] = {
    "wtt": "WTT",
    "ittf": "ITTF",
    "ttbl": "TTBL",
    "ttbl_damen": "TTBL Damen",
    "tleague": "T.League",
    "ettu": "ETTU",
    "pl_superliga": "PL Superliga",
    "mltt": "MLTT",
    "jtta": "JTTA",
    "uk": "UK",
    "china": "China",
    "sweden": "Sweden",
    "results_ittf": "ITTF Results",
    "utt": "UTT",
    "ukraine": "Ukraine",
    "russia": "Russia",
    "korea": "Korea",
    "spain": "Spain",
    "multisport": "Multi-Sport & Euro Majors",
    "germany_dm": "Germany DM",
    "usa": "USA",
}


def table_label(table_name: str) -> str:
    """Return the plain name for a corrections table, for pages and messages."""
    return TABLE_LABELS.get(table_name, table_name)


def field_label(column: str) -> str:
    """Turn a column name into words: ``target_ittf_id`` -> ``Target ITTF ID``."""
    words = [w for w in column.strip().split("_") if w]
    if not words:
        return column
    out = [_FIELD_WORD_CAPS.get(w.lower(), w.lower()) for w in words]
    first = out[0]
    out[0] = first if first.isupper() else first[:1].upper() + first[1:]
    return " ".join(out)


def format_source_label(source_system: str) -> str:
    """Return a readable display label for any known or future source system."""
    key = source_system.strip().lower()
    if key in _SOURCE_LABELS:
        return _SOURCE_LABELS[key]
    return key.replace("_", " ").upper()


def _parse_iso_date(raw: str) -> date | None:
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_birth_year(raw: str) -> int | None:
    text = raw.strip()
    if not text:
        return None
    if len(text) == 4 and text.isascii() and text.isdigit():
        year = int(text)
        return year if 1900 <= year <= 2100 else None
    parsed = _parse_iso_date(text)
    return parsed.year if parsed is not None else None


def _dob_diff_label(src_dob: str, tgt_dob: str) -> str:
    d1 = _parse_iso_date(src_dob)
    d2 = _parse_iso_date(tgt_dob)
    if d1 is not None and d2 is not None:
        if d1.month == d2.month and d1.day == d2.day and d1.year != d2.year:
            years = abs(d1.year - d2.year)
            return f"Differs ({years} yr)"
        days = abs((d1 - d2).days)
        if days <= 31:
            return f"Differs ({days}d)"
    return "Differs"


def describe_identity_fields(
    row: Mapping[str, str],
) -> dict[str, tuple[str, str] | None]:
    """Return per-field ``(pill_tone, label)`` badges for an identity candidate row."""
    reason = (row.get("match_reason") or "").strip().lower()
    review_type = (row.get("review_type") or "").strip().lower()
    src_name = (row.get("source_name") or "").strip()
    tgt_name = (row.get("target_name") or "").strip()
    src_dob = (row.get("source_dob") or "").strip()
    tgt_dob = (row.get("target_dob") or "").strip()
    src_country = (row.get("source_country") or "").strip()
    tgt_country = (row.get("target_country") or "").strip()
    same_country = (row.get("same_country") or "").strip().lower()
    try:
        siblings = int(row.get("sibling_count") or "1")
    except ValueError:
        siblings = 1

    # 1. Name
    if not src_name or not tgt_name:
        name_pill: tuple[str, str] = ("muted", "Missing")
    elif "fuzzy" in reason or "subset" in reason:
        name_pill = ("warn", "Similar")
    elif "name" in reason and "surname" not in reason:
        name_pill = ("good", "Matches")
    elif "surname" in reason:
        name_pill = ("warn", "Same surname")
    elif reason in ("dob_country", "dob"):
        name_pill = ("bad", "Differs")
    elif src_name.casefold() == tgt_name.casefold():
        name_pill = ("good", "Matches")
    else:
        name_pill = ("bad", "Differs")

    # 2. Birth date (or 4-digit birth year for year-only sources).
    src_iso = _parse_iso_date(src_dob)
    tgt_iso = _parse_iso_date(tgt_dob)
    src_year = _parse_birth_year(src_dob)
    tgt_year = _parse_birth_year(tgt_dob)
    dob_exact_match = False
    if src_dob and tgt_dob:
        if src_iso is not None and tgt_iso is not None:
            if src_iso == tgt_iso:
                dob_pill: tuple[str, str] = ("good", "Matches")
                dob_exact_match = True
            else:
                dob_pill = ("bad", _dob_diff_label(src_dob, tgt_dob))
        elif src_year is not None and tgt_year is not None:
            if src_year == tgt_year:
                dob_pill = ("good", "Year matches")
            else:
                years = abs(src_year - tgt_year)
                dob_pill = ("bad", f"Year differs ({years} yr)")
        elif src_dob == tgt_dob:
            dob_pill = ("good", "Matches")
            dob_exact_match = True
        else:
            dob_pill = ("bad", "Differs")
    elif not src_dob and tgt_dob:
        dob_pill = (
            "muted",
            "No league DOB" if review_type == "wtt_match" else "Missing DOB",
        )
    elif src_dob and not tgt_dob:
        dob_pill = (
            "muted",
            "No WTT DOB" if review_type == "wtt_match" else "Missing DOB",
        )
    else:
        dob_pill = ("muted", "No DOB")

    # 3. Country
    country_pill: tuple[str, str] | None = None
    if same_country == "true":
        country_pill = ("good", "Matches")
    elif same_country == "false" and src_country and tgt_country:
        country_pill = ("bad", "Differs")
    elif src_country and tgt_country:
        country_pill = (
            ("good", "Matches")
            if src_country.upper() == tgt_country.upper()
            else ("bad", "Differs")
        )
    elif src_country or tgt_country:
        country_pill = ("muted", "Missing")

    # 4. Gender, only for rows that carry target_gender.
    src_gender = (row.get("gender") or "").strip().upper()
    tgt_gender = (row.get("target_gender") or "").strip().upper()
    gender_pill: tuple[str, str] | None = None
    if "target_gender" not in row:
        pass
    elif src_gender and tgt_gender:
        gender_pill = (
            ("good", "Matches") if src_gender == tgt_gender else ("bad", "Differs")
        )
    elif src_gender or tgt_gender:
        gender_pill = ("muted", "Missing")

    # 5. If every field matches, explain why dbt held it back from auto-matching.
    all_match = (
        name_pill[0] == "good"
        and dob_exact_match
        and (country_pill is None or country_pill[0] == "good")
        and (gender_pill is None or gender_pill[0] == "good")
    )
    conflict_pill: tuple[str, str] | None = None
    if all_match:
        if siblings > 1:
            conflict_pill = (
                "warn",
                "Multiple WTT IDs"
                if review_type == "wtt_match"
                else "Multiple matches",
            )
        else:
            conflict_pill = ("warn", "Needs check")

    return {
        "name": name_pill,
        "dob": dob_pill,
        "country": country_pill,
        "gender": gender_pill,
        "conflict": conflict_pill,
    }


def _regclass_exists(conn: Connection[Any], qualified_name: str) -> bool:
    row = conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL AS exists;",
        (qualified_name,),
    ).fetchone()
    return bool(row and row["exists"])


@contextmanager
def _readonly_scope(
    conn: Connection[Any],
    *,
    timeout_ms: str = _READONLY_TIMEOUT_MS,
) -> Iterator[Connection[Any]]:
    """Run one or more read-only queries with timeout and JIT disabled."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(sql.Literal(timeout_ms))
        )
        conn.execute("SET LOCAL jit = off;")
        yield conn


def _run_readonly_query(
    conn: Connection[Any],
    query: str | sql.Composed,
    params: Sequence[Any] | None = None,
    *,
    timeout_ms: str = _READONLY_TIMEOUT_MS,
) -> list[dict[str, Any]]:
    """Run one read-only SQL query with an explicit timeout and JIT disabled."""
    with _readonly_scope(conn, timeout_ms=timeout_ms):
        cur = (
            conn.execute(query)
            if params is None
            else conn.execute(query, tuple(params))
        )
        return [dict(row) for row in cur.fetchall()]


def _escape_like(text: str) -> str:
    """Escape LIKE/ILIKE wildcards so user queries match literal text."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _annotate_wtt_target_profile(
    conn: Connection[Any], rows: Sequence[dict[str, str]]
) -> None:
    """Add the WTT side's gender and organization to WTT candidate rows."""
    for r in rows:
        r.setdefault("target_gender", "")
        r.setdefault("target_org", "")
    ids = sorted({r["target_id"] for r in rows if r.get("target_id")})
    if not ids or not _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        return
    try:
        found = _run_readonly_query(
            conn,
            """
            SELECT ittf_id,
                   COALESCE(gender, '') AS gender,
                   COALESCE(organization_code, '') AS organization_code
            FROM intermediate_wtt.int_wtt_player_catalog
            WHERE ittf_id = ANY(%s);
            """,
            [ids],
        )
    except psycopg.Error as exc:
        logger.warning("WTT catalog lookup failed: %s", type(exc).__name__)
        return
    by_id = {str(f["ittf_id"]): f for f in found}
    for r in rows:
        hit = by_id.get(r.get("target_id", ""))
        if hit is not None:
            r["target_gender"] = str(hit["gender"]).strip()
            r["target_org"] = str(hit["organization_code"]).strip()


def _format_league_score_summary(rec: Mapping[str, Any]) -> str:
    bits = [
        str(rec[c])
        for c in ("result_code", "overall_scores", "results_game_scores")
        if rec.get(c)
    ]
    return ", ".join(bits) if bits else "saved"


def _format_wtt_score_summary(rec: Mapping[str, Any]) -> str:
    bits = [
        str(rec[c]) for c in ("overall_scores", "results_game_scores") if rec.get(c)
    ]
    return ", ".join(bits) if bits else "saved"


def _format_profile_override_summary(rec: Mapping[str, Any]) -> str:
    """Return a DOB-free summary of populated fields on one profile override."""
    bits: list[str] = []
    for col in ("hand", "grip", "style", "country_code"):
        val = str(rec.get(col) or "").strip()
        if val:
            bits.append(f"{col}={val}")
    if rec.get("dob") is not None:
        bits.append("dob=set")
    return ", ".join(bits)


def _load_active_profile_maps(
    conn: Connection[Any],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """Return active ``corrections.player_profile`` rows indexed by ITTF and source."""
    by_ittf: dict[str, dict[str, Any]] = {}
    by_source: dict[tuple[str, str], dict[str, Any]] = {}
    if not _regclass_exists(conn, "corrections.player_profile"):
        return by_ittf, by_source
    with _readonly_scope(conn):
        for rec in list_corrections(conn, "player_profile", status="active"):
            if rec.get("ittf_id"):
                by_ittf[str(rec["ittf_id"])] = rec
            else:
                src = str(rec.get("source_system") or "").lower()
                spid = str(rec.get("source_player_id") or "")
                if src and spid:
                    by_source[(src, spid)] = rec
    return by_ittf, by_source


def _match_active_profile(
    *,
    ittf_id: str,
    anchor_source_system: str,
    anchor_source_player_id: str,
    member_keys: Sequence[tuple[str, str]],
    by_ittf: Mapping[str, dict[str, Any]],
    by_source: Mapping[tuple[str, str], dict[str, Any]],
) -> dict[str, Any] | None:
    """Find an active `player_profile` override by ITTF ID, anchor, or member key."""
    if ittf_id and ittf_id in by_ittf:
        return by_ittf[ittf_id]
    if anchor_source_system and anchor_source_player_id:
        anc = by_source.get((anchor_source_system, anchor_source_player_id))
        if anc is not None:
            return anc
    for mk in member_keys:
        found = by_source.get(mk)
        if found is not None:
            return found
    return None


def _profile_key_query(rec: Mapping[str, Any]) -> str:
    """Return a DOB-free prefixed key for exact Saved fixes filtering."""
    if rec.get("ittf_id"):
        return f"ittf:{rec['ittf_id']}"
    src = str(rec.get("source_system") or "").lower()
    spid = str(rec.get("source_player_id") or "")
    return f"{src}:{spid}" if src and spid else spid


def _identity_has_mart_excluded(conn: Connection[Any]) -> bool:
    """Return True when intermediate.int_player_identity exposes is_mart_excluded."""
    rows = _run_readonly_query(
        conn,
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'intermediate'
          AND table_name = 'int_player_identity'
          AND column_name = 'is_mart_excluded'
        LIMIT 1;
        """,
    )
    return bool(rows)


def _fetch_player_identity_keys(
    conn: Connection[Any],
    player_sks: Sequence[int],
) -> tuple[dict[int, tuple[str, str]], dict[int, list[tuple[str, str]]]]:
    """Fetch anchors and all canonical + intra-league merged raw keys per player_sk."""
    anchors_by_sk: dict[int, tuple[str, str]] = {}
    members_by_sk: dict[int, list[tuple[str, str]]] = {}
    if not player_sks or not _regclass_exists(conn, "intermediate.int_player_identity"):
        return anchors_by_sk, members_by_sk

    id_rows = _run_readonly_query(
        conn,
        """
        SELECT
            player_sk,
            source_system,
            canonical_source_player_id,
            anchor_source_system,
            anchor_source_player_id
        FROM intermediate.int_player_identity
        WHERE player_sk = ANY(%s)
        ORDER BY player_sk, source_priority ASC, canonical_source_player_id ASC;
        """,
        (list(player_sks),),
    )
    sk_by_canon: dict[tuple[str, str], set[int]] = {}
    canon_by_league: dict[str, set[str]] = {}
    for ir in id_rows:
        psk = int(ir["player_sk"])
        src = str(ir["source_system"]).lower()
        cpid = str(ir["canonical_source_player_id"])
        members_by_sk.setdefault(psk, []).append((src, cpid))
        sk_by_canon.setdefault((src, cpid), set()).add(psk)
        canon_by_league.setdefault(src, set()).add(cpid)
        if psk not in anchors_by_sk:
            anc_sys = str(ir.get("anchor_source_system") or "").lower()
            anc_pid = str(ir.get("anchor_source_player_id") or "")
            if anc_sys and anc_pid:
                anchors_by_sk[psk] = (anc_sys, anc_pid)

    if canon_by_league:
        with _readonly_scope(conn):
            for (
                league,
                schema,
                table,
                raw_col,
                canonical_col,
            ) in _discover_id_map_tables(conn):
                cids = sorted(canon_by_league.get(league, ()))
                if not cids:
                    continue
                q = sql.SQL(
                    """
                    SELECT DISTINCT
                        {raw_col}::text AS raw_id,
                        {canon_col}::text AS canonical_id
                    FROM {tbl}
                    WHERE {canon_col}::text = ANY(%s)
                      AND {raw_col}::text <> {canon_col}::text;
                    """
                ).format(
                    raw_col=sql.Identifier(raw_col),
                    canon_col=sql.Identifier(canonical_col),
                    tbl=sql.Identifier(schema, table),
                )
                for r in conn.execute(q, (cids,)).fetchall():
                    raw_id = str(r["raw_id"] or "")
                    cid = str(r["canonical_id"] or "")
                    if not raw_id or not cid:
                        continue
                    for psk in sk_by_canon.get((league, cid), ()):
                        key = (league, raw_id)
                        mlist = members_by_sk.setdefault(psk, [])
                        if key not in mlist:
                            mlist.append(key)

    return anchors_by_sk, members_by_sk


def _format_identity_saved_badge(row: Mapping[str, Any]) -> str:
    kind = _classify_override_row(
        {
            "source_system": str(row.get("source_system") or ""),
            "source_player_id": str(row.get("source_player_id") or ""),
            "target_ittf_id": str(row.get("target_ittf_id") or ""),
            "target_source_system": str(row.get("target_source_system") or ""),
            "target_source_player_id": str(row.get("target_source_player_id") or ""),
        }
    )
    if kind == "wtt_link":
        return f"ittf:{row.get('target_ittf_id')}"
    if kind == "wtt_block":
        return "WTT blocked (NONE)"
    if kind == "cross_block":
        return "Cross-league blocked (NONE/NONE)"
    if kind == "dual_block":
        return "Dual blocked (NONE / NONE/NONE)"
    if kind == "cross_link":
        return f"{row.get('target_source_system')}:{row.get('target_source_player_id')}"
    if kind == "intra_merge":
        return f"merged -> {row.get('target_source_player_id')}"
    return "saved"
