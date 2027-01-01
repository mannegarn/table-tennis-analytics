"""Review row builders, canonical keep-ID ranking, and refresh decision merging.

Formats raw candidate rows from dbt warning queries into human-reviewable rows
shared by both ``logs/player_identity_review.csv`` and the Review UI:

- ``wtt_match`` (:func:`_build_wtt_review_row`): pairs an unmatched league
  player against a WTT candidate profile.
- ``cross_league_match`` (:func:`_build_cross_league_review_row`): pairs two
  players across different non-WTT leagues according to source priority,
  suggesting either a direct ``target_ittf_id`` propagation or linking the
  lower-priority anchor onto the higher-priority anchor.
- ``intra_league_dup`` (:func:`_build_intra_league_review_row`): pairs two IDs
  inside the same league and chooses which ID should be kept as canonical using
  :func:`_intra_rank_key` (existing override target first, then existing
  override source, exact DOB presence, richer bio attributes, higher season/ID
  counts, and finally smaller numeric/lexicographic player ID).
- Refresh preservation (:func:`merge_review_rows`): carries forward human
  ``decision``, ``manual_ittf_id``, and ``notes`` entries across CSV rebuilds
  while clearing stale decisions if the suggested keep direction or cross-league
  action changed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from tt_stats.players.identity_planning.csv_io import _preservation_key
from tt_stats.players.identity_planning.models import (
    _INTRA_ATTR_COLS,
    _INTRA_COUNT_COLS,
    _INTRA_TEAM_COLS,
    REVIEW_FIELDNAMES,
    OverrideKey,
    ReviewKey,
    _clean_text,
    _format_birth_date_or_year,
    _format_dob,
    _id_sort_key,
    _same_country,
)

# ---------------------------------------------------------------------------
# Intra-league duplicate canonical key selection & detail formatting
# ---------------------------------------------------------------------------


def _intra_rank_key(
    league: str,
    player_id: str,
    has_dob: bool,
    profile: Mapping[str, Any],
    override_sources: set[OverrideKey],
    override_targets: set[OverrideKey],
) -> tuple[int, int, int, int, int, str]:
    """Score an intra-league player ID; higher leading tuple elements prefer keeping.

    Priority order for keeping an ID as canonical:
        1. Already targeted by an active override (prevents 2-hop chains).
        2. Already has an active outgoing override row.
        3. Has an exact date of birth.
        4. Has more populated profile attributes (hand, grip, style, etc.).
        5. Covers more historical seasons or raw source IDs.
    """
    key = (league, player_id)
    is_target = 1 if key in override_targets else 0
    is_source = 1 if key in override_sources else 0
    dob_flag = 1 if has_dob or profile.get("dob") is not None else 0
    attr_count = sum(
        1 for col in _INTRA_ATTR_COLS if _clean_text(profile.get(col)) != ""
    )
    id_count = sum(
        int(profile[col])
        for col in _INTRA_COUNT_COLS
        if isinstance(profile.get(col), int) and not isinstance(profile.get(col), bool)
    )
    return (is_target, is_source, dob_flag, attr_count, id_count, player_id)


def _format_intra_details(
    profile: Mapping[str, Any],
    has_dob: bool,
    is_override_target: bool,
    is_override_source: bool,
) -> str:
    """Summarize override flags, DOB status, playing style, counts, and latest club."""
    parts: list[str] = []
    if is_override_target:
        parts.append("override_target")
    if is_override_source:
        parts.append("has_override")
    parts.append(
        "has_dob"
        if (has_dob or profile.get("dob") is not None)
        else (
            f"birth_year={_clean_text(profile.get('birth_year'))}"
            if _clean_text(profile.get("birth_year"))
            else "no_dob"
        )
    )
    for col in ("hand", "grip", "style"):
        val = _clean_text(profile.get(col))
        if val:
            parts.append(val)
    for col in _INTRA_COUNT_COLS:
        val_raw = profile.get(col)
        if isinstance(val_raw, int) and not isinstance(val_raw, bool):
            parts.append(f"{col}={val_raw}")
    for col in _INTRA_TEAM_COLS:
        val = _clean_text(profile.get(col))
        if val:
            parts.append(f"team={val}")
            break
    return "; ".join(parts)


def _intra_match_reason(row: Mapping[str, Any]) -> str:
    """Explain why ``players_possible_duplicates`` paired two intra-league IDs."""
    reasons: list[str] = []
    d1 = _format_dob(row.get("player_1_dob"))
    d2 = _format_dob(row.get("player_2_dob"))
    c1 = _clean_text(row.get("player_1_country"))
    c2 = _clean_text(row.get("player_2_country"))
    if d1 and d2 and d1 == d2 and c1 and c2 and c1.upper() == c2.upper():
        reasons.append("dob_country")
    e1 = _clean_text(row.get("player_1_extra_name"))
    e2 = _clean_text(row.get("player_2_extra_name"))
    if e1 and e2 and e1 == e2:
        reasons.append("extra_exact_name")
    fuzzy = _clean_text(row.get("fuzzy_match_reason"))
    if not reasons and fuzzy:
        reasons.append(fuzzy)
    if not reasons:
        reasons.append("name_tokens")
    return "+".join(reasons)


# ---------------------------------------------------------------------------
# Candidate review row builders
# ---------------------------------------------------------------------------


def _build_wtt_review_row(r: Mapping[str, Any]) -> dict[str, str]:
    """Convert one ``warn_int_player_identity_unmatched_candidates`` row."""
    src_sys = _clean_text(r.get("source_system")).lower()
    src_id = _clean_text(r.get("canonical_source_player_id"))
    src_country = _clean_text(r.get("source_country_code_ioc"))
    tgt_id = _clean_text(r.get("candidate_ittf_id"))
    tgt_country = _clean_text(r.get("candidate_wtt_country"))
    tgt_org = _clean_text(r.get("candidate_wtt_org"))
    src_details = []
    name_ja = _clean_text(r.get("source_name_ja"))
    if name_ja:
        src_details.append(f"ja={name_ja}")
    tgt_details = []
    if tgt_org:
        tgt_details.append(f"org={tgt_org}")
    sql_same_country = r.get("same_country")
    if isinstance(sql_same_country, bool):
        same_country_str = "true" if sql_same_country else "false"
    elif src_country and (tgt_country or tgt_org):
        targets = {c.upper() for c in (tgt_country, tgt_org) if c}
        same_country_str = "true" if src_country.upper() in targets else "false"
    else:
        same_country_str = _same_country(src_country, tgt_country)
    return {
        "review_type": "wtt_match",
        "decision": "",
        "source_system": src_sys,
        "source_id": src_id,
        "source_name": _clean_text(r.get("source_full_name")),
        "source_country": src_country,
        "source_dob": _format_birth_date_or_year(
            r.get("source_dob"), r.get("source_birth_year")
        ),
        "source_details": "; ".join(src_details),
        "target_system": "wtt",
        "target_id": tgt_id,
        "target_name": _clean_text(r.get("candidate_wtt_name")),
        "target_country": tgt_country,
        "target_dob": _format_dob(r.get("candidate_wtt_dob")),
        "target_details": "; ".join(tgt_details),
        "gender": _clean_text(r.get("gender")),
        "match_reason": _clean_text(r.get("match_reason")),
        "suggested_action": "link_to_wtt",
        "same_country": same_country_str,
        "override_preview": f"yes: ittf={tgt_id} | no: NONE (WTT only)",
        "notes": "",
    }


def _build_cross_league_review_row(r: Mapping[str, Any]) -> dict[str, str]:
    """Convert one ``warn_int_player_identity_cross_league_candidates`` row."""
    hi_sys = _clean_text(r.get("higher_source_system")).lower()
    hi_id = _clean_text(r.get("higher_player_id"))
    hi_name = _clean_text(r.get("higher_full_name"))
    hi_dob = _format_birth_date_or_year(r.get("higher_dob"), r.get("higher_birth_year"))
    hi_country = _clean_text(r.get("higher_country_ioc"))
    hi_ittf = _clean_text(r.get("higher_ittf_id"))

    lo_sys = _clean_text(r.get("lower_source_system")).lower()
    lo_id = _clean_text(r.get("lower_player_id"))
    lo_name = _clean_text(r.get("lower_full_name"))
    lo_dob = _format_birth_date_or_year(r.get("lower_dob"), r.get("lower_birth_year"))
    lo_country = _clean_text(r.get("lower_country_ioc"))
    lo_ittf = _clean_text(r.get("lower_ittf_id"))
    lo_size = _clean_text(r.get("lower_cluster_size"))

    action = _clean_text(r.get("suggested_action"))
    same_c = _same_country(hi_country, lo_country)
    gender = _clean_text(r.get("gender"))
    reason = _clean_text(r.get("match_reason"))

    if action == "set_target_ittf_id_on_lower":
        return {
            "review_type": "cross_league_match",
            "decision": "",
            "source_system": lo_sys,
            "source_id": lo_id,
            "source_name": lo_name,
            "source_country": lo_country,
            "source_dob": lo_dob,
            "source_details": f"cluster_size={lo_size}" if lo_size else "",
            "target_system": "wtt",
            "target_id": hi_ittf,
            "target_name": hi_name,
            "target_country": hi_country,
            "target_dob": hi_dob,
            "target_details": f"via {hi_sys}:{hi_id} (ittf={hi_ittf})",
            "gender": gender,
            "match_reason": reason,
            "suggested_action": action,
            "same_country": same_c,
            "override_preview": f"yes: ittf={hi_ittf} (no: manual)",
            "notes": "",
        }
    if action == "set_target_ittf_id_on_higher":
        return {
            "review_type": "cross_league_match",
            "decision": "",
            "source_system": hi_sys,
            "source_id": hi_id,
            "source_name": hi_name,
            "source_country": hi_country,
            "source_dob": hi_dob,
            "source_details": "higher-priority anchor",
            "target_system": "wtt",
            "target_id": lo_ittf,
            "target_name": lo_name,
            "target_country": lo_country,
            "target_dob": lo_dob,
            "target_details": (
                f"via {lo_sys}:{lo_id} (ittf={lo_ittf}, cluster_size={lo_size})"
            ),
            "gender": gender,
            "match_reason": reason,
            "suggested_action": action,
            "same_country": same_c,
            "override_preview": f"yes: ittf={lo_ittf} (no: manual)",
            "notes": "",
        }
    if action == "repoint_lower_cluster_members_to_higher":
        preview = "manual only (multi-member cluster)"
    else:
        preview = f"yes: {hi_sys}:{hi_id} | no: NONE/NONE (global)"

    return {
        "review_type": "cross_league_match",
        "decision": "",
        "source_system": lo_sys,
        "source_id": lo_id,
        "source_name": lo_name,
        "source_country": lo_country,
        "source_dob": lo_dob,
        "source_details": f"cluster_size={lo_size}" if lo_size else "",
        "target_system": hi_sys,
        "target_id": hi_id,
        "target_name": hi_name,
        "target_country": hi_country,
        "target_dob": hi_dob,
        "target_details": f"ittf={hi_ittf}" if hi_ittf else "",
        "gender": gender,
        "match_reason": reason,
        "suggested_action": action,
        "same_country": same_c,
        "override_preview": preview,
        "notes": "",
    }


def _build_intra_league_review_row(
    league: str,
    r: Mapping[str, Any],
    profiles: Mapping[str, Mapping[str, Any]],
    override_sources: set[OverrideKey],
    override_targets: set[OverrideKey],
) -> dict[str, str]:
    """Orient an intra-league pair so ``source_id`` merges into ``target_id``."""
    p1_id = _clean_text(r.get("player_1_id"))
    p2_id = _clean_text(r.get("player_2_id"))
    p1_prof = profiles.get(p1_id, {})
    p2_prof = profiles.get(p2_id, {})
    p1_exact_dob = _format_dob(r.get("player_1_dob") or p1_prof.get("dob"))
    p2_exact_dob = _format_dob(r.get("player_2_dob") or p2_prof.get("dob"))
    p1_dob = _format_birth_date_or_year(p1_exact_dob, p1_prof.get("birth_year"))
    p2_dob = _format_birth_date_or_year(p2_exact_dob, p2_prof.get("birth_year"))
    p1_rank = _intra_rank_key(
        league, p1_id, bool(p1_exact_dob), p1_prof, override_sources, override_targets
    )
    p2_rank = _intra_rank_key(
        league, p2_id, bool(p2_exact_dob), p2_prof, override_sources, override_targets
    )

    # Compare without the trailing player_id element so a tie keeps the smaller
    # ID (numerically for integer IDs such as Polish/ETTU IDs, lexicographically else).
    keep_p1 = (
        p1_rank[:-1] > p2_rank[:-1]
        if p1_rank[:-1] != p2_rank[:-1]
        else _id_sort_key(p1_id) < _id_sort_key(p2_id)
    )
    p1_country = _clean_text(
        r.get("player_1_country")
        or p1_prof.get("nationality")
        or p1_prof.get("country_code")
    )
    p2_country = _clean_text(
        r.get("player_2_country")
        or p2_prof.get("nationality")
        or p2_prof.get("country_code")
    )
    p1_side = (
        p1_id,
        _clean_text(r.get("player_1_name")),
        p1_dob,
        bool(p1_exact_dob),
        p1_country,
        p1_prof,
    )
    p2_side = (
        p2_id,
        _clean_text(r.get("player_2_name")),
        p2_dob,
        bool(p2_exact_dob),
        p2_country,
        p2_prof,
    )
    keep_side, drop_side = (p1_side, p2_side) if keep_p1 else (p2_side, p1_side)
    keep_id, keep_name, keep_dob, keep_exact_dob, keep_country, keep_prof = keep_side
    drop_id, drop_name, drop_dob, drop_exact_dob, drop_country, drop_prof = drop_side

    drop_details = _format_intra_details(
        drop_prof,
        drop_exact_dob,
        (league, drop_id) in override_targets,
        (league, drop_id) in override_sources,
    )
    keep_details = _format_intra_details(
        keep_prof,
        keep_exact_dob,
        (league, keep_id) in override_targets,
        (league, keep_id) in override_sources,
    )
    return {
        "review_type": "intra_league_dup",
        "decision": "",
        "source_system": league,
        "source_id": drop_id,
        "source_name": drop_name,
        "source_country": drop_country,
        "source_dob": drop_dob,
        "source_details": f"MERGE_AWAY; {drop_details}",
        "target_system": league,
        "target_id": keep_id,
        "target_name": keep_name,
        "target_country": keep_country,
        "target_dob": keep_dob,
        "target_details": f"KEEP; {keep_details}",
        "gender": _clean_text(r.get("gender")),
        "match_reason": _intra_match_reason(r),
        "suggested_action": "merge_source_into_target",
        "same_country": _same_country(drop_country, keep_country),
        "override_preview": f"yes: merge into {league}:{keep_id} (no: unsupported)",
        "notes": "",
    }


# ---------------------------------------------------------------------------
# Refresh decision and note preservation
# ---------------------------------------------------------------------------


def _index_previous_review_rows(
    existing_rows: Sequence[Mapping[str, str]],
    warnings: list[str],
) -> tuple[
    dict[ReviewKey, dict[str, str]],
    dict[OverrideKey, list[tuple[ReviewKey, dict[str, str]]]],
]:
    """Index prior review CSV rows by preservation key and cross-league source."""
    prev_by_key: dict[ReviewKey, dict[str, str]] = {}
    prev_cross_by_src: dict[OverrideKey, list[tuple[ReviewKey, dict[str, str]]]] = (
        defaultdict(list)
    )
    for row in existing_rows:
        cleaned = {k: _clean_text(row.get(k)) for k in REVIEW_FIELDNAMES}
        key = _preservation_key(cleaned)
        existing_prev = prev_by_key.get(key)
        if existing_prev is not None:
            warnings.append(
                f"Duplicate existing review row for {cleaned['review_type']} "
                f"{cleaned['source_system']}:{cleaned['source_id']} -> "
                f"{cleaned['target_system']}:{cleaned['target_id']}; "
                "kept non-empty decision/manual_ittf_id/notes."
            )
            for field in ("decision", "manual_ittf_id", "notes"):
                if not existing_prev[field] and cleaned[field]:
                    existing_prev[field] = cleaned[field]
            continue
        prev_by_key[key] = cleaned
        if cleaned["review_type"] == "cross_league_match":
            prev_cross_by_src[
                (cleaned["source_system"].lower(), cleaned["source_id"])
            ].append((key, cleaned))
    return prev_by_key, prev_cross_by_src


def _apply_preserved_fields_to_fresh_row(
    row: dict[str, str],
    prev: dict[str, str] | None,
    *,
    fresh_keys: set[ReviewKey],
    prev_cross_by_src: Mapping[OverrideKey, list[tuple[ReviewKey, dict[str, str]]]],
    warnings: list[str],
) -> int:
    """Copy valid prior decision/manual_ittf_id/notes onto ``row``; return 1 if kept."""
    if prev is not None:
        has_prior = bool(prev["decision"] or prev["manual_ittf_id"] or prev["notes"])
        if (
            row["review_type"] == "intra_league_dup"
            and prev["source_id"] != row["source_id"]
            and has_prior
        ):
            warnings.append(
                f"Recommended keep direction flipped for {row['source_system']} "
                f"pair ({row['source_id']}, {row['target_id']}); cleared prior "
                "decision and kept notes."
            )
            row["notes"] = prev["notes"]
            return 1 if prev["notes"] else 0
        if (
            row["review_type"] == "cross_league_match"
            and prev["suggested_action"] != row["suggested_action"]
            and has_prior
        ):
            warnings.append(
                f"Suggested action changed for {row['source_system']}:"
                f"{row['source_id']} ({prev['suggested_action']} -> "
                f"{row['suggested_action']}); cleared prior decision "
                "and kept notes."
            )
            row["manual_ittf_id"] = prev["manual_ittf_id"]
            row["notes"] = prev["notes"]
            return 1 if (prev["notes"] or prev["manual_ittf_id"]) else 0

        row["decision"] = prev["decision"]
        row["manual_ittf_id"] = prev["manual_ittf_id"]
        row["notes"] = prev["notes"]
        return 1 if has_prior else 0

    if row["review_type"] == "cross_league_match":
        unmatched_prevs = [
            p
            for p_key, p in prev_cross_by_src.get(
                (row["source_system"].lower(), row["source_id"]),
                [],
            )
            if p_key not in fresh_keys
        ]
        if len(unmatched_prevs) == 1 and unmatched_prevs[0]["notes"]:
            row["notes"] = unmatched_prevs[0]["notes"]
            warnings.append(
                f"Target changed for cross-league row {row['source_system']}:"
                f"{row['source_id']}; kept prior notes and cleared decision."
            )
            return 1
    return 0


def merge_review_rows(
    fresh_rows: Sequence[Mapping[str, str]],
    existing_rows: Sequence[Mapping[str, str]],
    *,
    keep_unmatched_manual: bool = False,
    wtt_matched_keys: set[OverrideKey] | None = None,
) -> tuple[list[dict[str, str]], int, list[str]]:
    """Preserve prior ``decision``, ``manual_ittf_id``, and ``notes`` on refresh."""
    warnings: list[str] = []
    prev_by_key, prev_cross_by_src = _index_previous_review_rows(
        existing_rows, warnings
    )
    fresh_keys = {
        _preservation_key({k: _clean_text(f.get(k)) for k in REVIEW_FIELDNAMES})
        for f in fresh_rows
    }
    matched_keys: set[ReviewKey] = set()
    preserved_count = 0
    merged: list[dict[str, str]] = []

    for fresh in fresh_rows:
        row = {k: _clean_text(fresh.get(k)) for k in REVIEW_FIELDNAMES}
        key = _preservation_key(row)
        prev = prev_by_key.get(key)
        if prev is not None:
            matched_keys.add(key)
        preserved_count += _apply_preserved_fields_to_fresh_row(
            row,
            prev,
            fresh_keys=fresh_keys,
            prev_cross_by_src=prev_cross_by_src,
            warnings=warnings,
        )
        merged.append(row)

    matched_wtt = wtt_matched_keys or set()
    for key, prev in prev_by_key.items():
        if key in matched_keys:
            continue
        has_prior = bool(prev["decision"] or prev["manual_ittf_id"] or prev["notes"])
        if not has_prior:
            continue
        src_key = (prev["source_system"].lower(), prev["source_id"])
        if (
            keep_unmatched_manual
            and prev["review_type"] == "manual_lookup"
            and src_key not in matched_wtt
        ):
            merged.append(prev)
            preserved_count += 1
            continue
        warnings.append(
            f"Removed resolved review row {prev['review_type']} "
            f"{prev['source_system']}:{prev['source_id']} -> "
            f"{prev['target_system']}:{prev['target_id']} "
            f"(had decision={prev['decision']!r}, "
            f"manual_ittf_id={prev['manual_ittf_id']!r})."
        )

    return merged, preserved_count, warnings
