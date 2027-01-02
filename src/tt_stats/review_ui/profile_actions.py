"""Step 7 player profile override actions with strict DOB privacy.

Validates every ``corrections.player_profile`` write against PostgreSQL CHECK
constraints, ``assert_player_profile_overrides_valid.sql``, and canonical player
keys in ``marts.dim_players`` / ``intermediate.int_player_identity``.

Privacy invariant: exact birth dates (``dob``) are NEVER logged, NEVER included
in flash messages or validation errors, and NEVER placed in URLs or
``corrections.change_log``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.corrections.profile_keys import _discover_id_map_tables
from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    reactivate_correction,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.review_ui.data import _regclass_exists, table_label
from tt_stats.review_ui.identity_actions import (
    ITTF_ID_RE,
    ITTF_ID_RULE,
    IdentityActionResult,
)

_READONLY_TIMEOUT_MS = "15000ms"
_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00\r\n\t]")
_DISALLOWED_LEAGUES = frozenset({"wtt", "ittf", "none"})
_MIN_DOB = date(1900, 1, 1)

VALID_HANDS: tuple[str, ...] = ("Left", "Right")
VALID_GRIPS: tuple[str, ...] = ("Shakehand", "Penhold")
VALID_STYLES: tuple[str, ...] = ("Attacker", "Defender")
COUNTRY_CODE_RE = re.compile(r"^[A-Z]{3}$")

ProfileKey = tuple[str, str]  # ("ittf", ittf_id) or (source_system, source_player_id)


def _clean(raw: Any) -> str:
    if raw is None:
        return ""
    return str(raw).strip()


def _format_profile_key(key: ProfileKey) -> str:
    return f"{key[0]}:{key[1]}"


def format_profile_summary(
    *,
    hand: Any = None,
    grip: Any = None,
    style: Any = None,
    country_code: Any = None,
    dob: Any = None,
) -> str:
    """Return a DOB-free summary of populated profile override fields."""
    parts: list[str] = []
    if _clean(hand):
        parts.append(f"hand={_clean(hand)}")
    if _clean(grip):
        parts.append(f"grip={_clean(grip)}")
    if _clean(style):
        parts.append(f"style={_clean(style)}")
    if _clean(country_code):
        parts.append(f"country_code={_clean(country_code).upper()}")
    if dob is not None and (not isinstance(dob, str) or bool(dob.strip())):
        parts.append("dob=set")
    return ", ".join(parts)


def parse_dob_strict(
    raw: Any,
    *,
    today: date | None = None,
) -> tuple[date | None, str | None]:
    """Parse an optional ISO ``YYYY-MM-DD`` DOB without echoing raw input on error."""
    if raw is None:
        return None, None
    if isinstance(raw, datetime):
        parsed = raw.date()
    elif isinstance(raw, date):
        parsed = raw
    else:
        text = _clean(raw)
        if not text:
            return None, None
        if not _ISO_DATE_RE.fullmatch(text):
            return None, "dob must be an ISO YYYY-MM-DD date."
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            return None, "dob is not a valid calendar date."

    upper_bound = today if today is not None else date.today()
    if parsed < _MIN_DOB:
        return None, "dob must be on or after 1900-01-01."
    if parsed > upper_bound:
        return None, "dob cannot be in the future."
    return parsed, None


def _note_contains_dob(note: str, dob_val: date) -> bool:
    """Return True if ``note`` repeats ``dob_val`` in any common date format."""
    y, m, d = dob_val.year, dob_val.month, dob_val.day
    variants = {
        f"{y:04d}-{m:02d}-{d:02d}",
        f"{y:04d}/{m:02d}/{d:02d}",
        f"{y:04d}.{m:02d}.{d:02d}",
        f"{y:04d}{m:02d}{d:02d}",
        f"{d:02d}/{m:02d}/{y:04d}",
        f"{d:02d}.{m:02d}.{y:04d}",
        f"{d:02d}-{m:02d}-{y:04d}",
        f"{m:02d}/{d:02d}/{y:04d}",
        f"{m:02d}-{d:02d}-{y:04d}",
        f"{d}/{m}/{y:04d}",
        f"{d}.{m}.{y:04d}",
        f"{m}/{d}/{y:04d}",
    }
    return any(tok in note for tok in variants)


def _expand_member_keys_with_raw_ids(
    conn: Connection[Any],
    members: set[ProfileKey],
) -> None:
    """Expand ``members`` with merged-away intra-league raw IDs."""
    by_league: dict[str, list[str]] = {}
    for src, pid in members:
        if src != "ittf":
            by_league.setdefault(src, []).append(pid)
    if not by_league:
        return

    for league, schema, table, raw_col, canonical_col in _discover_id_map_tables(conn):
        canon_ids = by_league.get(league)
        if not canon_ids:
            continue
        query = sql.SQL(
            """
            SELECT DISTINCT {raw_col}::text AS raw_id
            FROM {tbl}
            WHERE {canon_col}::text = ANY(%s);
            """
        ).format(
            raw_col=sql.Identifier(raw_col),
            canon_col=sql.Identifier(canonical_col),
            tbl=sql.Identifier(schema, table),
        )
        for r in conn.execute(query, (canon_ids,)).fetchall():
            raw_id = str(r["raw_id"] or "")
            if raw_id:
                members.add((league, raw_id))


def _resolve_raw_to_canonical_league_id(
    conn: Connection[Any],
    source_system: str,
    source_player_id: str,
) -> str | None:
    """Resolve an intra-league merged raw ID via ``int_<league>_player_id_map``."""
    for league, schema, table, raw_col, canonical_col in _discover_id_map_tables(conn):
        if league != source_system:
            continue
        query = sql.SQL(
            """
            SELECT {canon_col}::text AS canonical_id
            FROM {tbl}
            WHERE {raw_col}::text = %s
            LIMIT 1;
            """
        ).format(
            canon_col=sql.Identifier(canonical_col),
            raw_col=sql.Identifier(raw_col),
            tbl=sql.Identifier(schema, table),
        )
        row = conn.execute(query, (source_player_id,)).fetchone()
        if row is not None and row.get("canonical_id"):
            return str(row["canonical_id"])
    return None


def _resolve_player_sk_and_keys(
    conn: Connection[Any],
    *,
    ittf_id: str | None,
    source_system: str | None,
    source_player_id: str | None,
) -> tuple[int | None, ProfileKey | None, frozenset[ProfileKey], str | None]:
    """Verify player existence and return ``(player_sk, canonical, members, err)``."""
    if not _regclass_exists(conn, "marts.dim_players"):
        return (
            None,
            None,
            frozenset(),
            "marts.dim_players is not built yet. Run 'make dbt-build' first.",
        )

    has_identity = _regclass_exists(conn, "intermediate.int_player_identity")

    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        conn.execute("SET LOCAL jit = off;")

        if ittf_id is not None:
            resolved_ittf_id = ittf_id
            has_wtt_alias = _regclass_exists(conn, "corrections.wtt_player_alias")
            if has_wtt_alias and ittf_id.isdigit():
                alias_row = conn.execute(
                    """
                    SELECT canonical_ittf_id::text AS canonical_id
                    FROM corrections.wtt_player_alias
                    WHERE status = 'active' AND alias_ittf_id = %s
                    LIMIT 1;
                    """,
                    (int(ittf_id),),
                ).fetchone()
                if alias_row is not None:
                    resolved_ittf_id = str(alias_row["canonical_id"])
            row = conn.execute(
                "SELECT player_sk FROM marts.dim_players WHERE ittf_id = %s LIMIT 1;",
                (resolved_ittf_id,),
            ).fetchone()
            if row is None:
                return (
                    None,
                    None,
                    frozenset(),
                    f"ITTF player {ittf_id} was not found in marts.dim_players.",
                )
            player_sk = int(row["player_sk"])
            canonical_key: ProfileKey = ("ittf", resolved_ittf_id)
            members: set[ProfileKey] = {canonical_key, ("ittf", ittf_id)}
            if has_wtt_alias and resolved_ittf_id.isdigit():
                sib_rows = conn.execute(
                    """
                    SELECT alias_ittf_id::text AS alias_id
                    FROM corrections.wtt_player_alias
                    WHERE status = 'active' AND canonical_ittf_id = %s;
                    """,
                    (int(resolved_ittf_id),),
                ).fetchall()
                for sr in sib_rows:
                    members.add(("ittf", str(sr["alias_id"])))
            if has_identity:
                id_rows = conn.execute(
                    """
                    SELECT source_system, canonical_source_player_id
                    FROM intermediate.int_player_identity
                    WHERE player_sk = %s;
                    """,
                    (player_sk,),
                ).fetchall()
                for ir in id_rows:
                    members.add(
                        (
                            str(ir["source_system"]).lower(),
                            str(ir["canonical_source_player_id"]),
                        )
                    )
                _expand_member_keys_with_raw_ids(conn, members)
            return player_sk, canonical_key, frozenset(members), None

        if source_system is None or source_player_id is None:
            return (
                None,
                None,
                frozenset(),
                "Provide either ittf_id alone OR both source_system and "
                "source_player_id.",
            )
        if not has_identity:
            return (
                None,
                None,
                frozenset(),
                "intermediate.int_player_identity is not built yet. "
                "Run 'make dbt-build' first.",
            )

        lookup_pid = source_player_id
        id_row = conn.execute(
            """
            SELECT
                player_sk,
                ittf_id,
                anchor_source_system,
                anchor_source_player_id
            FROM intermediate.int_player_identity
            WHERE source_system = %s
              AND canonical_source_player_id = %s
            LIMIT 1;
            """,
            (source_system, lookup_pid),
        ).fetchone()
        if id_row is None:
            resolved_canon = _resolve_raw_to_canonical_league_id(
                conn, source_system, source_player_id
            )
            if resolved_canon is not None and resolved_canon != source_player_id:
                id_row = conn.execute(
                    """
                    SELECT
                        player_sk,
                        ittf_id,
                        anchor_source_system,
                        anchor_source_player_id
                    FROM intermediate.int_player_identity
                    WHERE source_system = %s
                      AND canonical_source_player_id = %s
                    LIMIT 1;
                    """,
                    (source_system, resolved_canon),
                ).fetchone()
        if id_row is None:
            return (
                None,
                None,
                frozenset(),
                f"League player {source_system}:{source_player_id} was not found "
                "in intermediate.int_player_identity.",
            )

        player_sk = int(id_row["player_sk"])
        if id_row.get("ittf_id"):
            canonical_key = ("ittf", str(id_row["ittf_id"]))
        else:
            canonical_key = (
                str(id_row["anchor_source_system"]).lower(),
                str(id_row["anchor_source_player_id"]),
            )
        members = {canonical_key, (source_system, source_player_id)}
        all_id_rows = conn.execute(
            """
            SELECT source_system, canonical_source_player_id, ittf_id
            FROM intermediate.int_player_identity
            WHERE player_sk = %s;
            """,
            (player_sk,),
        ).fetchall()
        for ir in all_id_rows:
            members.add(
                (
                    str(ir["source_system"]).lower(),
                    str(ir["canonical_source_player_id"]),
                )
            )
            if ir.get("ittf_id"):
                members.add(("ittf", str(ir["ittf_id"])))
        _expand_member_keys_with_raw_ids(conn, members)
        return player_sk, canonical_key, frozenset(members), None


def _row_profile_key(row: Mapping[str, Any]) -> ProfileKey:
    if row.get("ittf_id"):
        return ("ittf", str(row["ittf_id"]))
    return (
        str(row.get("source_system") or "").lower(),
        str(row.get("source_player_id") or ""),
    )


def _validate_player_profile_payload(
    conn: Connection[Any],
    *,
    ittf_id_raw: Any = None,
    source_system_raw: Any = None,
    source_player_id_raw: Any = None,
    dob_raw: Any = None,
    hand_raw: Any = None,
    grip_raw: Any = None,
    style_raw: Any = None,
    country_code_raw: Any = None,
    note_raw: Any = None,
    require_canonical_key: bool = True,
    allow_same_key_replace: bool = True,
    exclude_correction_id: int | None = None,
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    """Validate one ``corrections.player_profile`` write without ever leaking DOB."""
    errors: list[str] = []

    ittf_id = _clean(ittf_id_raw) or None
    src_sys = _clean(source_system_raw).lower() or None
    src_pid = _clean(source_player_id_raw) or None

    has_ittf = ittf_id is not None
    has_any_src = src_sys is not None or src_pid is not None
    has_full_src = src_sys is not None and src_pid is not None

    if not ((has_ittf and not has_any_src) or (not has_ittf and has_full_src)):
        errors.append(
            "Provide either ittf_id alone OR both source_system and "
            "source_player_id (never both)."
        )
    else:
        if ittf_id is not None and not ITTF_ID_RE.fullmatch(ittf_id):
            errors.append(f"ITTF ID {ittf_id} is not valid. {ITTF_ID_RULE}.")
        if src_sys is not None and (
            not _SAFE_IDENT_RE.fullmatch(src_sys) or src_sys in _DISALLOWED_LEAGUES
        ):
            errors.append(f"Invalid league source_system {src_sys!r}.")
        if src_pid is not None and _CONTROL_CHAR_RE.search(src_pid):
            errors.append("source_player_id cannot contain tabs, NUL, or line breaks.")

    hand = _clean(hand_raw) or None
    if hand is not None and hand not in VALID_HANDS:
        errors.append(
            f"Invalid hand {hand!r} (expected one of {', '.join(VALID_HANDS)})."
        )

    grip = _clean(grip_raw) or None
    if grip is not None and grip not in VALID_GRIPS:
        errors.append(
            f"Invalid grip {grip!r} (expected one of {', '.join(VALID_GRIPS)})."
        )

    style = _clean(style_raw) or None
    if style is not None and style not in VALID_STYLES:
        errors.append(
            f"Invalid style {style!r} (expected one of {', '.join(VALID_STYLES)})."
        )

    raw_country_code = _clean(country_code_raw)
    country_code = raw_country_code.upper() if raw_country_code else None
    if country_code is not None and not COUNTRY_CODE_RE.fullmatch(country_code):
        errors.append(
            f"Invalid country_code {country_code!r} "
            "(expected 3-letter uppercase IOC code, e.g. JAM, ENG, KOR)."
        )

    dob_val, dob_err = parse_dob_strict(dob_raw)
    if dob_err:
        errors.append(dob_err)

    note = _clean(note_raw) or None
    if note is not None and "\x00" in note:
        errors.append("note cannot contain NUL characters.")
    elif dob_val is not None and note is not None and _note_contains_dob(note, dob_val):
        errors.append(
            "Do not repeat the birth date inside note "
            "(notes are stored in the change log)."
        )

    if (
        dob_val is None
        and hand is None
        and grip is None
        and style is None
        and country_code is None
    ):
        errors.append(
            "Provide at least one of hand, grip, style, country_code, or dob "
            "(or click Undo to remove an existing override)."
        )

    if errors:
        return None, tuple(errors)

    requested_key: ProfileKey = (
        ("ittf", ittf_id) if ittf_id is not None else (str(src_sys), str(src_pid))
    )

    _, canonical_key, member_keys, res_err = _resolve_player_sk_and_keys(
        conn,
        ittf_id=ittf_id,
        source_system=src_sys,
        source_player_id=src_pid,
    )
    if res_err or canonical_key is None:
        return None, (res_err or "Player could not be verified in marts.",)

    if require_canonical_key and requested_key != canonical_key:
        return (
            None,
            (
                f"Player {_format_profile_key(requested_key)} resolves to "
                f"canonical key {_format_profile_key(canonical_key)}. Save the "
                f"profile override under {_format_profile_key(canonical_key)} instead.",
            ),
        )

    # Check active rows for either same-key collision (stale two-tab save or redo)
    # or cross-key duplicate targeting the exact same player_sk.
    for active in list_corrections(conn, "player_profile", status="active"):
        active_id = int(active["correction_id"])
        if exclude_correction_id is not None and active_id == exclude_correction_id:
            continue
        active_key = _row_profile_key(active)
        if active_key == requested_key:
            if not allow_same_key_replace:
                same_vals = (
                    active.get("dob") == dob_val
                    and active.get("hand") == hand
                    and active.get("grip") == grip
                    and active.get("style") == style
                    and active.get("country_code") == country_code
                    and active.get("note") == note
                )
                if exclude_correction_id is None and same_vals:
                    # Identical duplicate submit -> let save_correction no-op.
                    continue
                return (
                    None,
                    (
                        f"Player {_format_profile_key(requested_key)} already has an "
                        f"active profile override (#{active_id}). Reload the page and "
                        f"use Edit details (or edit #{active_id} on Saved fixes).",
                    ),
                )
            continue
        if active_key in member_keys:
            return (
                None,
                (
                    f"This player already has an active profile override "
                    f"(#{active_id}) under {_format_profile_key(active_key)}. "
                    f"Edit or undo #{active_id} on Saved fixes "
                    "(or run make rebuild-all to promote its key).",
                ),
            )

    payload: dict[str, Any] = {
        "ittf_id": ittf_id,
        "source_system": src_sys,
        "source_player_id": src_pid,
        "dob": dob_val,
        "hand": hand,
        "grip": grip,
        "style": style,
        "country_code": country_code,
        "note": note,
    }
    return payload, ()


def save_player_profile_action(
    conn: Connection[Any],
    *,
    ittf_id: str = "",
    source_system: str = "",
    source_player_id: str = "",
    dob: Any = "",
    hand: str = "",
    grip: str = "",
    style: str = "",
    country_code: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one ``corrections.player_profile`` override."""
    payload, errors = _validate_player_profile_payload(
        conn,
        ittf_id_raw=ittf_id,
        source_system_raw=source_system,
        source_player_id_raw=source_player_id,
        dob_raw=dob,
        hand_raw=hand,
        grip_raw=grip,
        style_raw=style,
        country_code_raw=country_code,
        note_raw=note,
        require_canonical_key=True,
        allow_same_key_replace=False,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid player profile override.",
        )

    try:
        saved = save_correction(
            conn,
            "player_profile",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    key_label = _format_profile_key(_row_profile_key(payload))
    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes needed for player profile {key_label}.",
            table_name="player_profile",
            correction_id=saved.correction_id,
            changed=False,
        )

    summary = format_profile_summary(
        hand=payload["hand"],
        grip=payload["grip"],
        style=payload["style"],
        country_code=payload["country_code"],
        dob=payload["dob"],
    )
    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"{verb} profile override for {key_label} ({summary}).",
        table_name="player_profile",
        correction_id=saved.correction_id,
        changed=True,
    )


# Save all on Player details: the page lists at most 50 players.
MAX_PROFILE_BATCH_ROWS = 100


@dataclass(frozen=True, slots=True)
class ProfileBatchRow:
    """One Player details row sent by the Save all form.

    ``correction_id`` is set when the row edits a saved fix; otherwise the
    row adds a new fix keyed by ``ittf_id`` or ``source_system`` plus
    ``source_player_id``. ``label`` is the player name, for messages only.
    """

    label: str = ""
    correction_id: int | None = None
    bad_correction_id: bool = False
    ittf_id: str = ""
    source_system: str = ""
    source_player_id: str = ""
    dob: str = ""
    hand: str = ""
    grip: str = ""
    style: str = ""
    country_code: str = ""
    note: str = ""


def _row_matches_saved_fix(existing: Mapping[str, Any], row: ProfileBatchRow) -> bool:
    """True when the row shows exactly what the saved fix already holds."""
    dob_val, dob_err = parse_dob_strict(row.dob)
    if dob_err:
        return False
    return (
        (_clean(existing.get("hand")) or None) == (_clean(row.hand) or None)
        and (_clean(existing.get("grip")) or None) == (_clean(row.grip) or None)
        and (_clean(existing.get("style")) or None) == (_clean(row.style) or None)
        and (_clean(existing.get("country_code")) or None)
        == (_clean(row.country_code).upper() or None)
        and (_clean(existing.get("note")) or None) == (_clean(row.note) or None)
        and existing.get("dob") == dob_val
    )


def save_player_profiles_batch(
    conn: Connection[Any],
    rows: Sequence[ProfileBatchRow],
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Save every changed Player details row, all or nothing.

    Unchanged rows are skipped: a new row with nothing filled in, or an edit
    row that matches its saved fix. Every changed row is checked first, each
    check in its own read-only transaction. Only if all pass are they written
    in one transaction (one History entry per row, as a single save makes),
    and the backup file is written once after the commit.

    Returns the result and the positions in ``rows`` that counted as changed,
    so a failed save can put back only what was typed there. Messages never
    contain a birth date.
    """
    if len(rows) > MAX_PROFILE_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Nothing was saved: at most {MAX_PROFILE_BATCH_ROWS} "
                "players per save.",
            ),
            (),
        )

    changed: list[int] = []
    errors: list[str] = []
    payloads: list[tuple[int, dict[str, Any]]] = []

    for i, row in enumerate(rows):
        label = _clean(row.label)[:80] or f"Row {i + 1}"
        if row.bad_correction_id:
            changed.append(i)
            errors.append(f"{label}: invalid fix number.")
            continue
        if row.correction_id is None:
            if not any(
                _clean(v)
                for v in (
                    row.hand,
                    row.grip,
                    row.style,
                    row.country_code,
                    row.dob,
                    row.note,
                )
            ):
                continue
            changed.append(i)
            payload, errs = _validate_player_profile_payload(
                conn,
                ittf_id_raw=row.ittf_id,
                source_system_raw=row.source_system,
                source_player_id_raw=row.source_player_id,
                dob_raw=row.dob,
                hand_raw=row.hand,
                grip_raw=row.grip,
                style_raw=row.style,
                country_code_raw=row.country_code,
                note_raw=row.note,
                require_canonical_key=True,
                allow_same_key_replace=False,
            )
        else:
            existing = get_correction(conn, "player_profile", row.correction_id)
            if existing is not None and _row_matches_saved_fix(existing, row):
                continue
            changed.append(i)
            if existing is None:
                errors.append(f"{label}: fix #{row.correction_id} was not found.")
                continue
            if existing.get("status") != "active":
                errors.append(
                    f"{label}: fix #{row.correction_id} was undone meanwhile. "
                    "Reload the page."
                )
                continue
            payload, errs = _validate_player_profile_payload(
                conn,
                ittf_id_raw=existing.get("ittf_id"),
                source_system_raw=existing.get("source_system"),
                source_player_id_raw=existing.get("source_player_id"),
                dob_raw=row.dob,
                hand_raw=row.hand,
                grip_raw=row.grip,
                style_raw=row.style,
                country_code_raw=row.country_code,
                note_raw=row.note,
                require_canonical_key=False,
                allow_same_key_replace=True,
                exclude_correction_id=row.correction_id,
            )
        if errs or payload is None:
            errors.append(f"{label}: {' '.join(errs) or 'not valid.'}")
            continue
        payloads.append((i, payload))

    if not changed:
        return (
            IdentityActionResult(ok=True, kind="ok", message="No changes to save."),
            (),
        )

    # Two rows for the same player would overwrite each other.
    seen: dict[ProfileKey, int] = {}
    for i, payload in payloads:
        key = _row_profile_key(payload)
        if key in seen:
            errors.append(
                f"{_clean(rows[i].label) or f'Row {i + 1}'}: the same player as "
                f"{_clean(rows[seen[key]].label) or f'row {seen[key] + 1}'}."
            )
        seen.setdefault(key, i)

    if errors:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message="Nothing was saved. Fix these, then save again: "
                + " | ".join(errors),
            ),
            tuple(changed),
        )

    saved_labels: list[str] = []
    try:
        with conn.transaction():
            for i, payload in payloads:
                res = save_correction(
                    conn, "player_profile", payload, auto_export=False
                )
                if res.changed:
                    saved_labels.append(
                        _clean(rows[i].label)
                        or _format_profile_key(_row_profile_key(payload))
                    )
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(changed),
        )

    if not saved_labels:
        return (
            IdentityActionResult(ok=True, kind="ok", message="No changes to save."),
            (),
        )
    export_snapshot(conn, snapshot_path=snapshot_path)
    count = len(saved_labels)
    noun = "player" if count == 1 else "players"
    return (
        IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"Saved details for {count} {noun}: {', '.join(saved_labels)}.",
            table_name="player_profile",
            changed=True,
        ),
        (),
    )


def edit_player_profile_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    dob: Any = "",
    hand: str = "",
    grip: str = "",
    style: str = "",
    country_code: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.player_profile`` row."""
    existing = get_correction(conn, "player_profile", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Player profile override #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )

    payload, errors = _validate_player_profile_payload(
        conn,
        ittf_id_raw=existing.get("ittf_id"),
        source_system_raw=existing.get("source_system"),
        source_player_id_raw=existing.get("source_player_id"),
        dob_raw=dob,
        hand_raw=hand,
        grip_raw=grip,
        style_raw=style,
        country_code_raw=country_code,
        note_raw=note,
        require_canonical_key=False,
        allow_same_key_replace=True,
        exclude_correction_id=correction_id,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid player profile edit.",
        )

    try:
        saved = save_correction(
            conn,
            "player_profile",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    key_label = _format_profile_key(_row_profile_key(payload))
    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"No changes made to player profile #{correction_id} ({key_label})."
            ),
            table_name="player_profile",
            correction_id=saved.correction_id,
            changed=False,
        )

    summary = format_profile_summary(
        hand=payload["hand"],
        grip=payload["grip"],
        style=payload["style"],
        country_code=payload["country_code"],
        dob=payload["dob"],
    )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Updated profile override for {key_label} ({summary}).",
        table_name="player_profile",
        correction_id=saved.correction_id,
        changed=True,
    )


def redo_player_profile_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Re-validate and reactivate a reverted ``corrections.player_profile`` row."""
    row = get_correction(conn, "player_profile", correction_id)
    if row is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Player profile override #{correction_id} was not found.",
        )
    if row.get("status") == "active":
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"Correction #{correction_id} is already active.",
            table_name="player_profile",
            correction_id=correction_id,
            changed=False,
        )

    _, errors = _validate_player_profile_payload(
        conn,
        ittf_id_raw=row.get("ittf_id"),
        source_system_raw=row.get("source_system"),
        source_player_id_raw=row.get("source_player_id"),
        dob_raw=row.get("dob"),
        hand_raw=row.get("hand"),
        grip_raw=row.get("grip"),
        style_raw=row.get("style"),
        country_code_raw=row.get("country_code"),
        note_raw=row.get("note"),
        require_canonical_key=True,
        allow_same_key_replace=False,
        exclude_correction_id=correction_id,
    )
    if errors:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Cannot reactivate #{correction_id}: " + " ".join(errors),
        )

    try:
        res = reactivate_correction(
            conn,
            "player_profile",
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=(
            f"Redone: {table_label('player_profile')} #{correction_id} ({res.row_key})."
        ),
        table_name="player_profile",
        correction_id=correction_id,
        changed=res.changed,
    )
