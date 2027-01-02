"""Sponsor, player profile gap, and WTT duplicate queues for the To Fix tab.

What this file owns:
- `_fetch_pending_sponsors` & `fetch_sponsor_brand_suggestions`: senior WTT
  events in `marts_wtt.dim_events` missing `table_sponsor` (with graceful
  staging fallback before `fct_senior_singles_matches` is built).
- `_fetch_pending_profiles`: players in `marts.dim_players` missing `hand`,
  `grip`, or `style`, ordered by senior singles match count and split by
  `PROFILE_FILTERS` (`all`, `no_ittf`, `details`) and rated-match presence.
- `_fetch_wtt_duplicate_candidates`: candidate duplicate WTT ITTF ID pairs in
  `marts_wtt.dim_players` sharing `(dob, gender, organization_code)` plus exact
  or overlapping normalized Latin name tokens, excluding pairs already merged
  in `corrections.wtt_player_alias` or dismissed in `corrections.dismissal`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from psycopg import Connection, sql

from tt_stats.review_ui.queries.common import (
    _EMPTY_PLAYER_MATCH_COUNTS_SQL,
    _PLAYER_MATCH_COUNTS_SQL,
    _fetch_player_identity_keys,
    _format_identity_saved_badge,
    _format_profile_override_summary,
    _load_active_profile_maps,
    _match_active_profile,
    _profile_key_query,
    _regclass_exists,
    _run_readonly_query,
)

# Player details filters: every gap, league-only players with no ITTF ID,
# or players with an ITTF ID who only lack hand, grip or style.
PROFILE_FILTERS: tuple[str, ...] = ("all", "no_ittf", "details")

_SPONSOR_QUEUE_RELATIONS = (
    "marts_wtt.dim_events",
    "staging_wtt.stg_match_details",
    "corrections.event_sponsor",
)

_PROFILE_GAPS_SQL = """
    SELECT
        p.player_sk,
        COALESCE(p.ittf_id, '') AS ittf_id,
        COALESCE(p.player_name, '') AS player_name,
        COALESCE(p.country_code, '') AS country_code,
        COALESCE(p.gender, '') AS gender,
        p.dob,
        COALESCE(p.hand, '') AS hand,
        COALESCE(p.grip, '') AS grip,
        COALESCE(p.style, '') AS style,
        COALESCE(mc.matches_played, 0) AS matches_played,
        (p.ittf_id IS NULL OR btrim(p.ittf_id) = '') AS no_ittf_id
    FROM marts.dim_players AS p
    LEFT JOIN match_counts AS mc ON mc.player_sk = p.player_sk
    WHERE p.hand IS NULL OR btrim(p.hand) = ''
       OR p.grip IS NULL OR btrim(p.grip) = ''
       OR p.style IS NULL OR btrim(p.style) = ''
"""


@dataclass(frozen=True, slots=True)
class PendingSponsorItem:
    """One senior WTT event missing a ``table_sponsor``."""

    event_id: int
    event_name: str
    start_date: str
    ball_sponsor: str
    senior_singles_matches: int
    existing_note: str = ""


@dataclass(frozen=True, slots=True)
class PendingProfileItem:
    """One active player missing ``hand``, ``grip``, or ``style``."""

    player_sk: int
    ittf_id: str
    player_name: str
    country_code: str
    gender: str
    dob: str
    hand: str
    grip: str
    style: str
    matches_played: int
    anchor_source_system: str = ""
    anchor_source_player_id: str = ""
    active_profile_id: int | None = None
    active_profile_summary: str = ""
    active_profile_fills_missing: bool = False
    active_profile_needs_rebuild: bool = False
    active_profile_key_query: str = ""
    active_profile_key_label: str = ""
    override_dob: str = ""
    override_hand: str = ""
    override_grip: str = ""
    override_style: str = ""
    override_country_code: str = ""
    override_note: str = ""
    is_wtt_blocked: bool = False
    active_identity_id: int | None = None
    active_identity_summary: str = ""
    active_identity_unfetched: str = ""


@dataclass(frozen=True, slots=True)
class ProfileQueueCounts:
    """Player details counts. 'rated' means at least 1 rated singles match."""

    rated_all: int = 0
    rated_no_ittf: int = 0
    rated_details: int = 0
    any_all: int = 0
    any_no_ittf: int = 0
    any_details: int = 0
    match_counts_available: bool = True

    def count_for(self, profile_filter: str, *, include_unrated: bool) -> int:
        """Players in view for one filter."""
        prefix = "any" if include_unrated else "rated"
        name = profile_filter if profile_filter in PROFILE_FILTERS else "all"
        return int(getattr(self, f"{prefix}_{name}"))

    @property
    def tab_count(self) -> int:
        """Number on the To fix tab: rated players, or all if not countable."""
        return self.rated_all if self.match_counts_available else self.any_all

    @property
    def unrated_count(self) -> int:
        """Players missing details who have no rated match."""
        return self.any_all - self.rated_all


@dataclass(frozen=True, slots=True)
class WttDuplicatePairView:
    """One candidate duplicate WTT player pair (same DOB, gender, org + name)."""

    id_a: str
    name_a: str
    senior_a: int
    bio_a: str
    id_b: str
    name_b: str
    senior_b: int
    bio_b: str
    org: str
    gender: str
    birth_year: str
    match_reason: str  # "exact_name" | "name_overlap"
    has_photo_a: bool = False
    has_photo_b: bool = False


def fetch_sponsor_brand_suggestions(conn: Connection[Any]) -> tuple[str, ...]:
    """Return sorted distinct equipment sponsor brands for local autocomplete."""
    brands: set[str] = set()
    if _regclass_exists(conn, "corrections.event_sponsor"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT DISTINCT table_sponsor AS brand
            FROM corrections.event_sponsor
            WHERE table_sponsor IS NOT NULL
            UNION
            SELECT DISTINCT ball_sponsor AS brand
            FROM corrections.event_sponsor
            WHERE ball_sponsor IS NOT NULL;
            """,
        ):
            val = str(r.get("brand") or "").strip()
            if val:
                brands.add(val)
    if _regclass_exists(conn, "marts_wtt.dim_events"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT DISTINCT table_sponsor AS brand
            FROM marts_wtt.dim_events
            WHERE table_sponsor IS NOT NULL AND btrim(table_sponsor) <> ''
            UNION
            SELECT DISTINCT ball_sponsor AS brand
            FROM marts_wtt.dim_events
            WHERE ball_sponsor IS NOT NULL AND btrim(ball_sponsor) <> '';
            """,
        ):
            val = str(r.get("brand") or "").strip()
            if val:
                brands.add(val)
    if _regclass_exists(conn, "seeds.sponsor_domains"):
        for r in _run_readonly_query(
            conn,
            "SELECT DISTINCT sponsor_name AS brand FROM seeds.sponsor_domains "
            "WHERE sponsor_name IS NOT NULL;",
        ):
            val = str(r.get("brand") or "").strip()
            if val:
                brands.add(val)
    return tuple(sorted(brands, key=str.lower))


def _missing_sponsor_relations(conn: Connection[Any]) -> tuple[str, ...]:
    return tuple(r for r in _SPONSOR_QUEUE_RELATIONS if not _regclass_exists(conn, r))


def _fetch_pending_sponsors(conn: Connection[Any]) -> list[PendingSponsorItem]:
    if _missing_sponsor_relations(conn):
        return []

    has_mart = _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches")
    if has_mart:
        query = """
            WITH senior_events AS (
                SELECT DISTINCT d.event_id
                FROM staging_wtt.stg_match_details AS d
                WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
                  AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
                UNION
                SELECT DISTINCT e_m.source_event_id AS event_id
                FROM marts_wtt.fct_senior_singles_matches AS f
                INNER JOIN marts_wtt.dim_events AS e_m
                    ON e_m.event_sk = f.event_sk
            ),
            match_counts AS (
                SELECT
                    e_m.source_event_id AS event_id,
                    COUNT(f.match_sk) AS singles_matches
                FROM marts_wtt.fct_senior_singles_matches AS f
                INNER JOIN marts_wtt.dim_events AS e_m
                    ON e_m.event_sk = f.event_sk
                GROUP BY e_m.source_event_id
            )
            SELECT
                e.source_event_id::bigint AS event_id,
                e.event_name,
                e.start_date,
                COALESCE(c.ball_sponsor, e.ball_sponsor, '') AS ball_sponsor,
                COALESCE(c.note, '') AS existing_note,
                COALESCE(mc.singles_matches, 0) AS singles_matches
            FROM marts_wtt.dim_events AS e
            INNER JOIN senior_events AS s
                ON e.source_event_id = s.event_id
            LEFT JOIN corrections.event_sponsor AS c
                ON c.event_id = e.source_event_id
               AND c.status = 'active'
            LEFT JOIN match_counts AS mc
                ON mc.event_id = e.source_event_id
            WHERE c.table_sponsor IS NULL
              AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
            ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC;
        """
    else:
        query = """
            WITH senior_events AS (
                SELECT DISTINCT d.event_id
                FROM staging_wtt.stg_match_details AS d
                WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
                  AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
            )
            SELECT
                e.source_event_id::bigint AS event_id,
                e.event_name,
                e.start_date,
                COALESCE(c.ball_sponsor, e.ball_sponsor, '') AS ball_sponsor,
                COALESCE(c.note, '') AS existing_note,
                0 AS singles_matches
            FROM marts_wtt.dim_events AS e
            INNER JOIN senior_events AS s
                ON e.source_event_id = s.event_id
            LEFT JOIN corrections.event_sponsor AS c
                ON c.event_id = e.source_event_id
               AND c.status = 'active'
            WHERE c.table_sponsor IS NULL
              AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
            ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC;
        """

    rows = _run_readonly_query(conn, query)
    return [
        PendingSponsorItem(
            event_id=int(r["event_id"]),
            event_name=str(r["event_name"] or ""),
            start_date=(
                r["start_date"].isoformat() if r.get("start_date") is not None else ""
            ),
            ball_sponsor=str(r["ball_sponsor"] or ""),
            senior_singles_matches=int(r["singles_matches"] or 0),
            existing_note=str(r["existing_note"] or ""),
        )
        for r in rows
    ]


def _fetch_pending_profiles(
    conn: Connection[Any],
    *,
    built_at_utc: datetime | None = None,
    active_pi_by_key: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    profile_filter: str = "all",
    include_unrated: bool = False,
    limit: int = 50,
) -> tuple[list[PendingProfileItem], int, ProfileQueueCounts]:
    """Players missing hand, grip or style, for the Player details section."""
    if profile_filter not in PROFILE_FILTERS:
        profile_filter = "all"
    if not _regclass_exists(conn, "marts.dim_players"):
        return [], 0, ProfileQueueCounts()

    has_matches = _regclass_exists(conn, "marts.fct_senior_singles_matches")
    if not has_matches:
        include_unrated = True
    match_counts_sql = (
        _PLAYER_MATCH_COUNTS_SQL if has_matches else _EMPTY_PLAYER_MATCH_COUNTS_SQL
    )
    ctes = sql.SQL("WITH match_counts AS ({mc}), gaps AS ({gaps}) ").format(
        mc=sql.SQL(match_counts_sql), gaps=sql.SQL(_PROFILE_GAPS_SQL)
    )

    count_rows = _run_readonly_query(
        conn,
        ctes
        + sql.SQL(
            """
            SELECT
                COUNT(*) FILTER (WHERE matches_played > 0) AS rated_all,
                COUNT(*) FILTER (WHERE matches_played > 0 AND no_ittf_id)
                    AS rated_no_ittf,
                COUNT(*) FILTER (WHERE matches_played > 0 AND NOT no_ittf_id)
                    AS rated_details,
                COUNT(*) AS any_all,
                COUNT(*) FILTER (WHERE no_ittf_id) AS any_no_ittf,
                COUNT(*) FILTER (WHERE NOT no_ittf_id) AS any_details
            FROM gaps;
            """
        ),
    )
    c = count_rows[0] if count_rows else {}
    counts = ProfileQueueCounts(
        rated_all=int(c.get("rated_all") or 0),
        rated_no_ittf=int(c.get("rated_no_ittf") or 0),
        rated_details=int(c.get("rated_details") or 0),
        any_all=int(c.get("any_all") or 0),
        any_no_ittf=int(c.get("any_no_ittf") or 0),
        any_details=int(c.get("any_details") or 0),
        match_counts_available=has_matches,
    )
    total = counts.count_for(profile_filter, include_unrated=include_unrated)
    if total == 0:
        return [], 0, counts

    rows = _run_readonly_query(
        conn,
        ctes
        + sql.SQL(
            """
            SELECT *
            FROM gaps
            WHERE (%s::boolean OR matches_played > 0)
              AND (
                  %s::text = 'all'
                  OR (%s::text = 'no_ittf' AND no_ittf_id)
                  OR (%s::text = 'details' AND NOT no_ittf_id)
              )
            ORDER BY matches_played DESC, player_name ASC
            LIMIT %s;
            """
        ),
        (include_unrated, profile_filter, profile_filter, profile_filter, limit),
    )

    sks = [int(r["player_sk"]) for r in rows]
    anchors_by_sk, members_by_sk = _fetch_player_identity_keys(conn, sks)
    blocked_sks: set[int] = set()
    if sks and _regclass_exists(conn, "intermediate.int_player_identity"):
        for br in _run_readonly_query(
            conn,
            """
            SELECT DISTINCT player_sk
            FROM intermediate.int_player_identity
            WHERE player_sk = ANY(%s)
              AND is_wtt_blocked;
            """,
            (sks,),
        ):
            blocked_sks.add(int(br["player_sk"]))
    by_ittf, by_source = _load_active_profile_maps(conn)
    pi_lookup = active_pi_by_key or {}

    items: list[PendingProfileItem] = []
    for r in rows:
        psk = int(r["player_sk"])
        iid = str(r["ittf_id"] or "")
        anc_sys, anc_pid = anchors_by_sk.get(psk, ("", ""))
        active_id_row = (
            pi_lookup.get((anc_sys, anc_pid)) if anc_sys and anc_pid else None
        )
        active_id_cid: int | None = None
        active_id_sum = ""
        active_id_unfetched = ""
        if active_id_row is not None:
            active_id_cid = int(active_id_row["correction_id"])
            active_id_sum = _format_identity_saved_badge(active_id_row)
            tgt_ittf = str(active_id_row.get("target_ittf_id") or "")
            if tgt_ittf and tgt_ittf in unfetched_wtt_ids:
                active_id_unfetched = tgt_ittf
        matched = _match_active_profile(
            ittf_id=iid,
            anchor_source_system=anc_sys,
            anchor_source_player_id=anc_pid,
            member_keys=members_by_sk.get(psk, ()),
            by_ittf=by_ittf,
            by_source=by_source,
        )
        p_hand = str(r["hand"] or "")
        p_grip = str(r["grip"] or "")
        p_style = str(r["style"] or "")

        ov_cid: int | None = None
        ov_sum = ""
        ov_fills = False
        ov_needs_rebuild = False
        ov_key_q = ""
        ov_dob = ""
        ov_hand = ""
        ov_grip = ""
        ov_style = ""
        ov_country_code = ""
        ov_note = ""
        if matched is not None:
            ov_cid = int(matched["correction_id"])
            ov_sum = _format_profile_override_summary(matched)
            ov_key_q = _profile_key_query(matched)
            raw_ov_dob = matched.get("dob")
            ov_dob = (
                raw_ov_dob.isoformat()
                if isinstance(raw_ov_dob, date)
                else (str(raw_ov_dob) if raw_ov_dob is not None else "")
            )
            ov_hand = str(matched.get("hand") or "")
            ov_grip = str(matched.get("grip") or "")
            ov_style = str(matched.get("style") or "")
            ov_country_code = str(matched.get("country_code") or "")
            ov_note = str(matched.get("note") or "")
            ov_fills = bool(
                (ov_hand or p_hand) and (ov_grip or p_grip) and (ov_style or p_style)
            )
            raw_upd = matched.get("updated_at")
            upd_utc: datetime | None = None
            if isinstance(raw_upd, datetime):
                upd_utc = (
                    raw_upd.astimezone(UTC)
                    if raw_upd.tzinfo
                    else raw_upd.replace(tzinfo=UTC)
                )
            ov_needs_rebuild = (
                built_at_utc is None
                or upd_utc is None
                or upd_utc > built_at_utc
                or ov_fills
            )

        items.append(
            PendingProfileItem(
                player_sk=psk,
                ittf_id=iid,
                player_name=str(r["player_name"] or ""),
                country_code=str(r["country_code"] or ""),
                gender=str(r["gender"] or ""),
                dob=r["dob"].isoformat() if r.get("dob") is not None else "",
                hand=p_hand,
                grip=p_grip,
                style=p_style,
                matches_played=int(r["matches_played"] or 0),
                anchor_source_system=anc_sys,
                anchor_source_player_id=anc_pid,
                active_profile_id=ov_cid,
                active_profile_summary=ov_sum,
                active_profile_fills_missing=ov_fills,
                active_profile_needs_rebuild=ov_needs_rebuild,
                active_profile_key_query=ov_key_q,
                active_profile_key_label=ov_key_q,
                override_dob=ov_dob,
                override_hand=ov_hand,
                override_grip=ov_grip,
                override_style=ov_style,
                override_country_code=ov_country_code,
                override_note=ov_note,
                is_wtt_blocked=psk in blocked_sks,
                active_identity_id=active_id_cid,
                active_identity_summary=active_id_sum,
                active_identity_unfetched=active_id_unfetched,
            )
        )
    return items, total, counts


def _wtt_name_tokens(name: str) -> frozenset[str]:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    cleaned = re.sub(r"[^a-z0-9]+", " ", folded.lower()).strip()
    return frozenset(t for t in cleaned.split() if len(t) >= 2)


def _fetch_wtt_duplicate_candidates(
    conn: Connection[Any],
) -> tuple[WttDuplicatePairView, ...]:
    """List WTT pairs with identical (dob, gender, org) and exact/overlapping names."""
    if not _regclass_exists(conn, "marts_wtt.dim_players"):
        return ()

    aliased_ids: set[str] = set()
    if _regclass_exists(conn, "corrections.wtt_player_alias"):
        for r in _run_readonly_query(
            conn,
            "SELECT alias_ittf_id::text AS id FROM corrections.wtt_player_alias "
            "WHERE status = 'active';",
        ):
            aliased_ids.add(str(r["id"]))

    dismissed_keys: set[str] = set()
    if _regclass_exists(conn, "corrections.dismissal"):
        for r in _run_readonly_query(
            conn,
            "SELECT item_key FROM corrections.dismissal "
            "WHERE status = 'active' AND check_name = 'wtt_possible_duplicates' "
            "AND source_system = 'wtt';",
        ):
            dismissed_keys.add(str(r["item_key"]))

    senior_counts: dict[str, int] = {}
    if _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT player_id::text AS id, count(*) AS cnt
            FROM (
                SELECT p1_player_id AS player_id
                FROM marts_wtt.fct_senior_singles_matches
                UNION ALL
                SELECT p2_player_id
                FROM marts_wtt.fct_senior_singles_matches
            ) t
            GROUP BY 1;
            """,
        ):
            senior_counts[str(r["id"])] = int(r["cnt"])

    rows = _run_readonly_query(
        conn,
        """
        SELECT
            a.ittf_id AS id_a,
            a.player_name AS name_a,
            a.hand AS hand_a,
            a.grip AS grip_a,
            a.style AS style_a,
            (a.head_shot IS NOT NULL AND btrim(a.head_shot) <> '') AS has_photo_a,
            b.ittf_id AS id_b,
            b.player_name AS name_b,
            b.hand AS hand_b,
            b.grip AS grip_b,
            b.style AS style_b,
            (b.head_shot IS NOT NULL AND btrim(b.head_shot) <> '') AS has_photo_b,
            a.organization_code AS org,
            a.gender,
            extract(year from a.dob)::int::text AS birth_year
        FROM marts_wtt.dim_players AS a
        INNER JOIN marts_wtt.dim_players AS b
            ON a.ittf_id < b.ittf_id
           AND a.dob IS NOT NULL
           AND a.dob = b.dob
           AND a.gender IN ('M', 'F')
           AND a.gender = b.gender
           AND a.organization_code IS NOT NULL
           AND a.organization_code = b.organization_code;
        """,
    )

    def _bio(hand: Any, grip: Any, style: Any) -> str:
        bits = [str(v).strip() for v in (hand, grip, style) if v]
        return " / ".join(bits) if bits else "-"

    out: list[WttDuplicatePairView] = []
    for r in rows:
        id_a = str(r["id_a"])
        id_b = str(r["id_b"])
        if id_a in aliased_ids or id_b in aliased_ids:
            continue
        pair_key = "|".join(sorted((id_a, id_b)))
        if pair_key in dismissed_keys:
            continue
        name_a = str(r["name_a"] or "")
        name_b = str(r["name_b"] or "")
        tok_a = _wtt_name_tokens(name_a)
        tok_b = _wtt_name_tokens(name_b)
        if not tok_a or not tok_b:
            continue
        if tok_a == tok_b:
            reason = "exact_name"
        elif tok_a & tok_b:
            reason = "name_overlap"
        else:
            continue
        out.append(
            WttDuplicatePairView(
                id_a=id_a,
                name_a=name_a,
                senior_a=senior_counts.get(id_a, 0),
                bio_a=_bio(r["hand_a"], r["grip_a"], r["style_a"]),
                id_b=id_b,
                name_b=name_b,
                senior_b=senior_counts.get(id_b, 0),
                bio_b=_bio(r["hand_b"], r["grip_b"], r["style_b"]),
                org=str(r["org"] or ""),
                gender=str(r["gender"] or ""),
                birth_year=str(r["birth_year"] or ""),
                match_reason=reason,
                has_photo_a=bool(r.get("has_photo_a")),
                has_photo_b=bool(r.get("has_photo_b")),
            )
        )

    out.sort(
        key=lambda p: (
            0 if p.match_reason == "exact_name" else 1,
            0 if (p.senior_a > 0 and p.senior_b > 0) else 1,
            -(p.senior_a + p.senior_b),
            p.org,
            p.id_a,
        )
    )
    return tuple(out)
