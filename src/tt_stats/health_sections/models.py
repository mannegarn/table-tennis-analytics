"""Constants, paths, regex patterns, and data models for the health report.

Every section of ``logs/health-report.md`` exchanges frozen dataclasses defined
here so database queries, file parsers, and Markdown renderers stay decoupled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from tt_stats.core.config import project_root

# Default input and output locations relative to the repository root.
DEFAULT_OUTPUT_PATH = project_root() / "logs" / "health-report.md"
DEFAULT_RUN_RESULTS_PATH = project_root() / "dbt" / "target" / "run_results.json"
DEFAULT_MANIFEST_PATH = project_root() / "dbt" / "target" / "manifest.json"
DEFAULT_SPONSORS_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "event_sponsors_manual.csv"
)
DEFAULT_PROFILES_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "player_profile_overrides.csv"
)
DEFAULT_IDENTITY_REVIEW_CSV_PATH = (
    project_root() / "logs" / "player_identity_review.csv"
)
DEFAULT_WARNINGS_CSV_PATH = project_root() / "logs" / "dbt_warnings.csv"

# Row caps and text truncation limits for Markdown tables and CSV exports.
DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST = 1000
DEFAULT_MAX_ROWS = 50
DEFAULT_MAX_SAMPLE_ROWS = 5
DEFAULT_ERROR_MAX_LEN = 160

# Identity warning tests already have their own dedicated review workflow,
# so they are excluded from logs/dbt_warnings.csv.
_IDENTITY_WARNING_NODES: frozenset[str] = frozenset(
    {
        "warn_int_player_identity_unmatched_candidates",
        "warn_int_player_identity_cross_league_candidates",
    }
)

# Ordered (display label, Postgres ingest schema) pairs checked for failed runs.
INGEST_SOURCES: tuple[tuple[str, str], ...] = (
    ("WTT", "ingest_wtt"),
    ("TTBL", "ingest_ttbl"),
    ("TTBL Damen", "ingest_ttbl_damen"),
    ("T.League", "ingest_tleague"),
    ("ETTU", "ingest_ettu"),
    ("PL Superliga", "ingest_pl_superliga"),
    ("MLTT", "ingest_mltt"),
    ("JTTA", "ingest_jtta"),
    ("UK", "ingest_uk"),
    ("China", "ingest_china"),
    ("Sweden", "ingest_sweden"),
    ("ITTF Results", "ingest_results_ittf"),
    ("UTT", "ingest_utt"),
    ("Ukraine", "ingest_ukraine"),
    ("Russia", "ingest_russia"),
    ("Korea", "ingest_korea"),
    ("Spain", "ingest_spain"),
    ("Multi-Sport", "ingest_multisport"),
    ("Germany DM", "ingest_germany_dm"),
    ("USA", "ingest_usa"),
)

# Helpers for shortening dbt node IDs, sorting test severities, and redacting DOBs.
_NODE_PREFIXES: tuple[str, ...] = (
    "test.tt_stats.",
    "model.tt_stats.",
    "seed.tt_stats.",
    "snapshot.tt_stats.",
)
_SEVERITY_ORDER: dict[str, int] = {"error": 0, "fail": 1, "warn": 2}
_SENSITIVE_SAMPLE_COLUMNS: frozenset[str] = frozenset(
    {"dob", "date_of_birth", "birth_date", "birthdate"}
)

# Compiled patterns shared across dbt parsers, SQL safety checks, and Markdown cells.
_TRAILING_HASH_RE = re.compile(r"\.[0-9a-f]{10}$")
_REF_RE = re.compile(r"ref\(\s*['\"]([^'\"]+)['\"]\s*\)")
_SOURCE_RE = re.compile(
    r"source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)"
)
_URL_RE = re.compile(r"https?://\S+")
_PIPE_ESCAPE_RE = re.compile(r"(\\*)\|")
_READONLY_SQL_START_RE = re.compile(r"^(?:select|with)(?:$|\s|\()", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FailedFetch:
    """One entity whose most recent ingestion attempt failed."""

    source: str
    endpoint: str
    entity_key: str
    http_status: int | None
    failure_count_7d: int | None
    last_failed_at: datetime | None
    retry_after: datetime | None
    error: str | None


@dataclass(frozen=True, slots=True)
class LiveMatch:
    """One WTT match payload currently saved with ``resultStatus = 'LIVE'``."""

    event_id: int
    event_name: str | None
    end_date: date | None
    document_code: str
    fetched_at: datetime | None
    in_pending_queue: bool | None


@dataclass(frozen=True, slots=True)
class DbtResultItem:
    """One warning, failure, or error entry from dbt ``run_results.json``."""

    status: str
    node: str
    failures: int | None
    message: str
    unique_id: str = ""
    summary: str = ""
    compiled_code: str | None = None
    compiled_path: str | None = None
    sample_columns: tuple[str, ...] = ()
    sample_rows: tuple[tuple[str, ...], ...] = ()
    sample_error: str | None = None


@dataclass(frozen=True, slots=True)
class DbtRunSummary:
    """Parsed summary of the latest local dbt run."""

    state: Literal["ok", "missing", "invalid"]
    generated_at: str | None = None
    passed: int = 0
    succeeded: int = 0
    warned: int = 0
    failed: int = 0
    errored: int = 0
    skipped: int = 0
    items: tuple[DbtResultItem, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class MissingSponsorEvent:
    """One WTT senior singles event with a null or blank ``table_sponsor``."""

    event_id: int
    start_date: date | None
    event_name: str
    senior_singles_matches: int
    in_manual_csv: bool | None


@dataclass(frozen=True, slots=True)
class BlankManualSponsorRow:
    """One event missing a ``table_sponsor`` in corrections or a legacy CSV."""

    event_id: str
    start_date: str
    event_name: str


@dataclass(frozen=True, slots=True)
class SeedPendingSummary:
    """Summary of pending manual edits in ``corrections.*`` or legacy CSVs."""

    sponsors_csv_exists: bool
    sponsors_total: int
    sponsors_event_ids: frozenset[int]
    sponsors_blank_rows: tuple[BlankManualSponsorRow, ...]
    sponsors_lock_present: bool
    profiles_csv_exists: bool
    profiles_total: int
    profiles_missing_any: int
    source: Literal["csv", "postgres"] = "csv"


@dataclass(frozen=True, slots=True)
class PendingIdentityReviewRow:
    """One filled row in ``logs/player_identity_review.csv`` (no DOB or notes)."""

    review_type: str
    decision: str
    manual_ittf_id: str
    source_system: str
    source_id: str
    source_name: str
    target_system: str
    target_id: str


@dataclass(frozen=True, slots=True)
class IdentityReviewSummary:
    """Summary of ``logs/player_identity_review.csv`` for the health report."""

    csv_exists: bool
    lock_present: bool
    wtt_rows: int = 0
    cross_league_rows: int = 0
    intra_league_rows: int = 0
    manual_lookup_rows: int = 0
    pending_entries: tuple[PendingIdentityReviewRow, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class HealthReportData:
    """All inputs rendered into ``logs/health-report.md``."""

    generated_at: datetime
    db_name: str
    active_failures: tuple[FailedFetch, ...]
    historical_failure_counts: dict[str, int]
    live_matches: tuple[LiveMatch, ...]
    dbt_summary: DbtRunSummary
    marts_available: bool
    missing_sponsor_events: tuple[MissingSponsorEvent, ...]
    seed_summary: SeedPendingSummary
    identity_review: IdentityReviewSummary | None = None
