"""Local CSV readers for legacy manual seeds and player identity reviews.

When Postgres ``corrections.*`` tables are unavailable (or custom CSV paths are
passed in tests), ``read_seed_pending_summary`` inspects the legacy seed CSVs.
``read_identity_review_summary`` summarizes ``logs/player_identity_review.csv``.
Neither function copies birth dates or private notes into report objects.
"""

from __future__ import annotations

import contextlib
import csv
from pathlib import Path

from tt_stats.health_sections.models import (
    DEFAULT_IDENTITY_REVIEW_CSV_PATH,
    DEFAULT_PROFILES_CSV_PATH,
    DEFAULT_SPONSORS_CSV_PATH,
    BlankManualSponsorRow,
    IdentityReviewSummary,
    PendingIdentityReviewRow,
    SeedPendingSummary,
)


def read_seed_pending_summary(
    sponsors_csv: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv: Path = DEFAULT_PROFILES_CSV_PATH,
) -> SeedPendingSummary:
    """Inspect local seed CSVs for blank sponsor rows and missing player fields."""
    lock_path = sponsors_csv.parent / f".~lock.{sponsors_csv.name}#"
    sponsors_lock_present = lock_path.exists()

    sponsors_csv_exists = sponsors_csv.exists()
    sponsors_total = 0
    sponsor_ids: set[int] = set()
    blank_rows: list[BlankManualSponsorRow] = []

    if sponsors_csv_exists:
        with sponsors_csv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                raw_id = (row.get("event_id") or "").strip()
                if not raw_id:
                    continue
                sponsors_total += 1
                with contextlib.suppress(ValueError):
                    sponsor_ids.add(int(raw_id))
                if not (row.get("table_sponsor") or "").strip():
                    blank_rows.append(
                        BlankManualSponsorRow(
                            event_id=raw_id,
                            start_date=(row.get("start_date") or "").strip(),
                            event_name=(row.get("event_name") or "").strip(),
                        )
                    )

    profiles_csv_exists = profiles_csv.exists()
    profiles_total = 0
    profiles_missing_any = 0

    if profiles_csv_exists:
        with profiles_csv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if not any((val or "").strip() for val in row.values()):
                    continue
                profiles_total += 1
                # Never read or copy dob or player names; count missing fields only.
                if (
                    not (row.get("hand") or "").strip()
                    or not (row.get("grip") or "").strip()
                    or not (row.get("style") or "").strip()
                ):
                    profiles_missing_any += 1

    return SeedPendingSummary(
        sponsors_csv_exists=sponsors_csv_exists,
        sponsors_total=sponsors_total,
        sponsors_event_ids=frozenset(sponsor_ids),
        sponsors_blank_rows=tuple(blank_rows),
        sponsors_lock_present=sponsors_lock_present,
        profiles_csv_exists=profiles_csv_exists,
        profiles_total=profiles_total,
        profiles_missing_any=profiles_missing_any,
    )


def read_identity_review_summary(
    review_csv: Path = DEFAULT_IDENTITY_REVIEW_CSV_PATH,
) -> IdentityReviewSummary:
    """Summarize ``logs/player_identity_review.csv`` without reading DOB or notes."""
    lo_lock = review_csv.parent / f".~lock.{review_csv.name}#"
    xl_lock = review_csv.parent / f"~${review_csv.name}"
    lock_present = lo_lock.exists() or xl_lock.exists()
    if not review_csv.exists():
        return IdentityReviewSummary(csv_exists=False, lock_present=lock_present)

    wtt_rows = 0
    cross_rows = 0
    intra_rows = 0
    lookup_rows = 0
    pending: list[PendingIdentityReviewRow] = []
    try:
        with review_csv.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or "review_type" not in reader.fieldnames:
                return IdentityReviewSummary(
                    csv_exists=True,
                    lock_present=lock_present,
                    error="missing review_type header column",
                )
            for row in reader:
                if not any((v or "").strip() for v in row.values()):
                    continue
                rtype = (row.get("review_type") or "").strip()
                if rtype == "wtt_match":
                    wtt_rows += 1
                elif rtype == "cross_league_match":
                    cross_rows += 1
                elif rtype == "intra_league_dup":
                    intra_rows += 1
                elif rtype == "manual_lookup":
                    lookup_rows += 1
                decision = (row.get("decision") or "").strip()
                manual_ittf_id = (row.get("manual_ittf_id") or "").strip()
                if decision or manual_ittf_id:
                    pending.append(
                        PendingIdentityReviewRow(
                            review_type=rtype,
                            decision=decision,
                            manual_ittf_id=manual_ittf_id,
                            source_system=(row.get("source_system") or "").strip(),
                            source_id=(row.get("source_id") or "").strip(),
                            source_name=(row.get("source_name") or "").strip(),
                            target_system=(row.get("target_system") or "").strip(),
                            target_id=(row.get("target_id") or "").strip(),
                        )
                    )
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        return IdentityReviewSummary(
            csv_exists=True,
            lock_present=lock_present,
            error=str(exc),
        )

    return IdentityReviewSummary(
        csv_exists=True,
        lock_present=lock_present,
        wtt_rows=wtt_rows,
        cross_league_rows=cross_rows,
        intra_league_rows=intra_rows,
        manual_lookup_rows=lookup_rows,
        pending_entries=tuple(pending),
    )
