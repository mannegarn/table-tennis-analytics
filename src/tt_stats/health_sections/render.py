"""Section-by-section Markdown renderer for ``logs/health-report.md``.

``render_health_report`` delegates each major report section (header, at-a-glance
summary, active failed fetches, LIVE matches, dbt run results, and pending manual
items) to a small helper so every section can be read and updated in isolation.
"""

from __future__ import annotations

from collections import Counter

from tt_stats.health_sections.formatting import (
    _fmt_int,
    _fmt_retry_after,
    _fmt_ts,
    _md_cell,
    _md_table,
    _normalize_failure_reason,
)
from tt_stats.health_sections.models import (
    DEFAULT_ERROR_MAX_LEN,
    DEFAULT_MAX_ROWS,
    INGEST_SOURCES,
    DbtResultItem,
    HealthReportData,
    IdentityReviewSummary,
    SeedPendingSummary,
)


def _render_header_section(data: HealthReportData) -> str:
    """Render the report title, UTC timestamp, and database name."""
    return "\n".join(
        [
            "# Pipeline Health Report",
            "",
            f"- **Generated at**: {_fmt_ts(data.generated_at)}",
            f"- **Database**: `{_md_cell(data.db_name)}`",
        ]
    )


def _render_at_a_glance_section(data: HealthReportData) -> str:
    """Render the top summary table across ingest, LIVE matches, dbt, and fixes."""
    total_active_failures = len(data.active_failures)
    active_by_source = Counter(f.source for f in data.active_failures)
    source_names = " / ".join(label for label, _ in INGEST_SOURCES)
    source_counts = " / ".join(
        str(active_by_source[label]) for label, _ in INGEST_SOURCES
    )

    total_live = len(data.live_matches)
    stuck_live = sum(1 for m in data.live_matches if m.in_pending_queue is False)

    dbt = data.dbt_summary
    if dbt.state == "missing":
        dbt_fail_count = "-"
        dbt_fail_status = "no run_results.json yet"
        dbt_warn_count = "-"
        dbt_warn_status = "no run_results.json yet"
    elif dbt.state == "invalid":
        dbt_fail_count = "-"
        dbt_fail_status = "unreadable run_results.json"
        dbt_warn_count = "-"
        dbt_warn_status = "unreadable run_results.json"
    else:
        fail_total = dbt.failed + dbt.errored
        dbt_fail_count = _fmt_int(fail_total)
        dbt_fail_status = "ok" if fail_total == 0 else "needs attention"
        dbt_warn_count = _fmt_int(dbt.warned)
        dbt_warn_status = "ok" if dbt.warned == 0 else "review warnings"

    if data.marts_available:
        missing_sp_count = _fmt_int(len(data.missing_sponsor_events))
        missing_sp_status = (
            "ok" if not data.missing_sponsor_events else "missing table_sponsor"
        )
    else:
        missing_sp_count = "-"
        missing_sp_status = "marts not built yet"

    seeds = data.seed_summary
    if seeds.sponsors_csv_exists:
        blank_sp_count = _fmt_int(len(seeds.sponsors_blank_rows))
        blank_sp_status = (
            "ok" if not seeds.sponsors_blank_rows else "needs manual entry"
        )
    else:
        blank_sp_count = "-"
        blank_sp_status = "CSV not found"

    live_status = "ok"
    if total_live > 0:
        if stuck_live > 0:
            live_status = f"{_fmt_int(stuck_live)} stuck (not queued)"
        else:
            live_status = "queued for retry"

    glance_rows = [
        [
            f"Active failed fetches ({source_names})",
            f"{_fmt_int(total_active_failures)} ({source_counts})",
            "ok" if total_active_failures == 0 else "needs retry or check",
        ],
        [
            "Matches saved as `LIVE` (WTT)",
            _fmt_int(total_live),
            live_status,
        ],
        [
            "dbt test failures / errors",
            dbt_fail_count,
            dbt_fail_status,
        ],
        [
            "dbt test warnings",
            dbt_warn_count,
            dbt_warn_status,
        ],
        [
            "WTT senior events missing `table_sponsor`",
            missing_sp_count,
            missing_sp_status,
        ],
        [
            (
                "Pending `table_sponsor` rows (`corrections.event_sponsor`)"
                if seeds.source == "postgres"
                else "Blank `table_sponsor` rows in manual CSV"
            ),
            blank_sp_count,
            blank_sp_status,
        ],
    ]
    if data.identity_review is not None:
        _append_identity_glance_rows(glance_rows, data.identity_review)

    return "\n".join(
        [
            "## At a Glance",
            "",
            _md_table(["Check", "Count", "Status"], glance_rows),
        ]
    )


def _append_identity_glance_rows(
    glance_rows: list[list[str]],
    id_rev: IdentityReviewSummary,
) -> None:
    """Append player identity review summary rows to the At a Glance table."""
    if not id_rev.csv_exists:
        glance_rows.append(
            [
                "Flagged player identity pairs (WTT / cross-league / dup)",
                "-",
                "CSV not found",
            ]
        )
        glance_rows.append(
            [
                "Unapplied edits in identity review CSV",
                "-",
                "CSV not found",
            ]
        )
    elif id_rev.error:
        glance_rows.append(
            [
                "Flagged player identity pairs (WTT / cross-league / dup)",
                "-",
                "unreadable CSV",
            ]
        )
        glance_rows.append(
            [
                "Unapplied edits in identity review CSV",
                "-",
                "unreadable CSV",
            ]
        )
    else:
        flagged_total = (
            id_rev.wtt_rows + id_rev.cross_league_rows + id_rev.intra_league_rows
        )
        glance_rows.append(
            [
                "Flagged player identity pairs (WTT / cross-league / dup)",
                (
                    f"{_fmt_int(flagged_total)} "
                    f"({id_rev.wtt_rows} / {id_rev.cross_league_rows} / "
                    f"{id_rev.intra_league_rows})"
                ),
                "ok" if flagged_total == 0 else "review CSV",
            ]
        )
        pending_count = len(id_rev.pending_entries)
        glance_rows.append(
            [
                "Unapplied edits in identity review CSV",
                _fmt_int(pending_count),
                "ok" if pending_count == 0 else "run make player-identity-apply",
            ]
        )


def _render_failed_fetches_section(
    data: HealthReportData,
    *,
    max_rows: int,
) -> str:
    """Render grouped active failed fetches and historical per-source counts."""
    failure_lines = ["## Active Failed Fetches", ""]
    if not data.active_failures:
        failure_lines.append("No active failed fetches (latest attempt succeeded).")
    else:
        reason_counts = Counter(
            (f.source, f.endpoint, _normalize_failure_reason(f.error, f.http_status))
            for f in data.active_failures
        )
        grouped = sorted(
            reason_counts.items(),
            key=lambda kv: (-kv[1], kv[0][0], kv[0][1], kv[0][2]),
        )
        grouped_parts = [
            f"{count} x {_md_cell(src)} `{_md_cell(ep)}` ({_md_cell(reason)})"
            for (src, ep, reason), count in grouped
        ]
        failure_lines.append(f"- **Summary by issue:** {'; '.join(grouped_parts)}.")
        failure_lines.append("")

        shown_failures = data.active_failures[:max_rows]
        failure_rows = [
            [
                _md_cell(f.source),
                f"`{_md_cell(f.endpoint)}`",
                f"`{_md_cell(f.entity_key)}`",
                str(f.http_status) if f.http_status is not None else "-",
                _fmt_int(f.failure_count_7d),
                _fmt_ts(f.last_failed_at),
                _fmt_retry_after(f.retry_after, data.generated_at),
                _md_cell(f.error, max_len=DEFAULT_ERROR_MAX_LEN),
            ]
            for f in shown_failures
        ]
        failure_lines.append(
            _md_table(
                [
                    "Source",
                    "Endpoint",
                    "Entity",
                    "HTTP",
                    "Fails (7d)",
                    "Last Failed (UTC)",
                    "Retry After (UTC)",
                    "Error",
                ],
                failure_rows,
            )
        )
        if len(data.active_failures) > max_rows:
            failure_lines.append("")
            failure_lines.append(
                f"_Showing {max_rows} of {len(data.active_failures)} active failures._"
            )

    hist_summary = ", ".join(
        f"{label} {_fmt_int(data.historical_failure_counts.get(label, 0))}"
        for label, _ in INGEST_SOURCES
    )
    failure_lines.append("")
    failure_lines.append(
        "Historical failed attempts in `ingest_runs` (including recovered): "
        f"{hist_summary}."
    )
    return "\n".join(failure_lines)


def _render_live_matches_section(
    data: HealthReportData,
    *,
    max_rows: int,
) -> str:
    """Render WTT match payloads still saved with ``resultStatus = 'LIVE'``."""
    live_lines = ["## Matches Saved as LIVE", ""]
    if not data.live_matches:
        live_lines.append("No matches currently saved with `resultStatus = 'LIVE'`.")
        return "\n".join(live_lines)

    shown_live = data.live_matches[:max_rows]
    live_rows: list[list[str]] = []
    for match in shown_live:
        if match.in_pending_queue is True:
            queue_label = "queued for retry"
        elif match.in_pending_queue is False:
            queue_label = "stuck"
        else:
            queue_label = "unknown"
        live_rows.append(
            [
                str(match.event_id),
                _md_cell(match.event_name),
                match.end_date.isoformat() if match.end_date is not None else "-",
                f"`{_md_cell(match.document_code)}`",
                _fmt_ts(match.fetched_at),
                queue_label,
            ]
        )
    live_lines.append(
        _md_table(
            [
                "Event ID",
                "Event",
                "End Date",
                "Document Code",
                "Fetched (UTC)",
                "Queue Status",
            ],
            live_rows,
        )
    )
    if len(data.live_matches) > max_rows:
        live_lines.append("")
        live_lines.append(
            f"_Showing {max_rows} of {len(data.live_matches)} LIVE matches._"
        )
    return "\n".join(live_lines)


def _render_dbt_results_section(
    data: HealthReportData,
    *,
    max_rows: int,
) -> str:
    """Render dbt test totals, warning/failure summary table, and row samples."""
    dbt = data.dbt_summary
    dbt_lines = ["## Latest dbt Run Results", ""]
    if dbt.state == "missing":
        dbt_lines.append(
            "No `dbt/target/run_results.json` found. "
            "Run `make dbt-build` to generate it."
        )
        return "\n".join(dbt_lines)
    if dbt.state == "invalid":
        dbt_lines.append(
            f"Could not read `dbt/target/run_results.json`: {_md_cell(dbt.error)}."
        )
        return "\n".join(dbt_lines)

    gen_str = _md_cell(dbt.generated_at)
    dbt_lines.append(
        f"- **Generated at**: `{gen_str}`\n"
        f"- **Totals**: {_fmt_int(dbt.passed)} passed, "
        f"{_fmt_int(dbt.succeeded)} models ok, "
        f"{_fmt_int(dbt.warned)} warnings, "
        f"{_fmt_int(dbt.failed)} failed, "
        f"{_fmt_int(dbt.errored)} errors, "
        f"{_fmt_int(dbt.skipped)} skipped."
    )
    dbt_lines.append("")
    if not dbt.items:
        dbt_lines.append("All dbt tests passed with zero warnings.")
        return "\n".join(dbt_lines)

    shown_items = dbt.items[:max_rows]
    dbt_rows = [
        [
            _md_cell(item.status),
            f"`{_md_cell(item.node)}`",
            _fmt_int(item.failures),
            _md_cell(
                item.summary or item.message,
                max_len=DEFAULT_ERROR_MAX_LEN,
            ),
        ]
        for item in shown_items
    ]
    dbt_lines.append(_md_table(["Status", "Test", "Rows", "Summary"], dbt_rows))
    dbt_lines.append("")
    dbt_lines.append(
        "_Full non-identity warning/failure rows: `logs/dbt_warnings.csv` "
        "(player-identity candidates live in "
        "`logs/player_identity_review.csv`)._"
    )
    if len(dbt.items) > max_rows:
        dbt_lines.append("")
        dbt_lines.append(
            f"_Showing {max_rows} of {len(dbt.items)} dbt warnings/failures._"
        )
    for item in shown_items:
        _append_dbt_item_detail(dbt_lines, item)
    return "\n".join(dbt_lines)


def _append_dbt_item_detail(dbt_lines: list[str], item: DbtResultItem) -> None:
    """Append the detail block and redacted sample rows for one dbt test item."""
    has_detail = bool(
        item.sample_rows
        or item.sample_error
        or item.compiled_path
        or (item.unique_id and item.unique_id != item.node)
        or item.status in ("fail", "error", "warn")
    )
    if not has_detail:
        return
    rows_label = (
        f"{_fmt_int(item.failures)} rows"
        if item.failures is not None
        else "no row count"
    )
    dbt_lines.append("")
    dbt_lines.append(
        f"### Details: `{_md_cell(item.node)}` ({_md_cell(item.status)}, {rows_label})"
    )
    dbt_lines.append("")
    node_id_display = _md_cell(item.unique_id or item.node)
    dbt_lines.append(f"- **Node ID:** `{node_id_display}`")
    if item.compiled_path:
        dbt_lines.append(f"- **Compiled SQL:** `{_md_cell(item.compiled_path)}`")
    summary_norm = _md_cell(item.summary)
    message_norm = _md_cell(item.message)
    if item.message.strip() and (
        item.status == "error" or summary_norm != message_norm
    ):
        dbt_lines.append(
            "- **Message:** " + _md_cell(item.message, max_len=DEFAULT_ERROR_MAX_LEN)
        )
    if item.sample_error:
        dbt_lines.append(
            "- **Sample rows:** unavailable ("
            + _md_cell(item.sample_error, max_len=DEFAULT_ERROR_MAX_LEN)
            + ")."
        )
    elif item.sample_rows:
        dbt_lines.append("")
        dbt_lines.append(
            _md_table(
                [_md_cell(col) for col in item.sample_columns],
                [[_md_cell(cell) for cell in row] for row in item.sample_rows],
            )
        )
        if item.failures is not None and item.failures > len(item.sample_rows):
            dbt_lines.append("")
            dbt_lines.append(
                f"_Showing {len(item.sample_rows)} of "
                f"{_fmt_int(item.failures)} matching rows._"
            )


def _render_pending_manual_section(
    data: HealthReportData,
    *,
    max_rows: int,
) -> str:
    """Render missing event sponsors, manual override coverage, and identity CSV."""
    manual_lines = ["## Pending Manual Items", ""]
    _append_missing_sponsors_block(manual_lines, data, max_rows=max_rows)
    _append_sponsor_overrides_block(manual_lines, data.seed_summary, max_rows=max_rows)
    _append_profile_coverage_block(manual_lines, data.seed_summary)
    if data.identity_review is not None:
        _append_identity_review_block(
            manual_lines, data.identity_review, max_rows=max_rows
        )
    return "\n".join(manual_lines)


def _append_missing_sponsors_block(
    manual_lines: list[str],
    data: HealthReportData,
    *,
    max_rows: int,
) -> None:
    """Append the WTT senior singles missing-table-sponsor subsection."""
    manual_lines.append("### WTT Senior Singles Events Missing Table Sponsor")
    manual_lines.append("")
    if not data.marts_available:
        manual_lines.append(
            "Skipped (`marts_wtt.dim_events` or "
            "`marts_wtt.fct_senior_singles_matches` not built yet)."
        )
        return
    if not data.missing_sponsor_events:
        manual_lines.append(
            "All WTT events with senior singles matches have a `table_sponsor`."
        )
        return

    shown_missing = data.missing_sponsor_events[:max_rows]
    missing_rows: list[list[str]] = []
    for ev in shown_missing:
        if ev.in_manual_csv is True:
            in_csv_str = "yes"
        elif ev.in_manual_csv is False:
            in_csv_str = "no"
        else:
            in_csv_str = "unknown"
        missing_rows.append(
            [
                str(ev.event_id),
                ev.start_date.isoformat() if ev.start_date is not None else "-",
                _md_cell(ev.event_name),
                _fmt_int(ev.senior_singles_matches),
                in_csv_str,
            ]
        )
    manual_lines.append(
        _md_table(
            [
                "Event ID",
                "Start Date",
                "Event",
                "Matches",
                (
                    "In Corrections"
                    if data.seed_summary.source == "postgres"
                    else "In Manual CSV"
                ),
            ],
            missing_rows,
        )
    )
    if len(data.missing_sponsor_events) > max_rows:
        manual_lines.append("")
        manual_lines.append(
            f"_Showing {max_rows} of {len(data.missing_sponsor_events)} "
            f"events missing table sponsors._"
        )


def _append_sponsor_overrides_block(
    manual_lines: list[str],
    seeds: SeedPendingSummary,
    *,
    max_rows: int,
) -> None:
    """Append the event sponsor overrides or manual CSV subsection."""
    manual_lines.append("")
    if seeds.source == "postgres":
        manual_lines.append("### Event Sponsor Overrides (`corrections.event_sponsor`)")
    else:
        manual_lines.append("### Manual Sponsors CSV")
    manual_lines.append("")
    if seeds.sponsors_lock_present:
        manual_lines.append(
            "> **Note:** `.~lock.event_sponsors_manual.csv#` is present. "
            "Save and close the file in your spreadsheet app before syncing."
        )
        manual_lines.append("")

    if not seeds.sponsors_csv_exists:
        manual_lines.append("`dbt/seeds/event_sponsors_manual.csv` was not found.")
    elif not seeds.sponsors_blank_rows:
        if seeds.source == "postgres":
            manual_lines.append(
                "0 senior events missing `table_sponsor` "
                f"({_fmt_int(seeds.sponsors_total)} active rows in "
                "`corrections.event_sponsor`)."
            )
        else:
            manual_lines.append(
                f"0 blank `table_sponsor` rows "
                f"(out of {_fmt_int(seeds.sponsors_total)} total)."
            )
    else:
        shown_blank = seeds.sponsors_blank_rows[:max_rows]
        blank_table_rows = [
            [
                _md_cell(row.event_id),
                _md_cell(row.start_date),
                _md_cell(row.event_name),
            ]
            for row in shown_blank
        ]
        manual_lines.append(
            _md_table(["Event ID", "Start Date", "Event"], blank_table_rows)
        )
        if len(seeds.sponsors_blank_rows) > max_rows:
            manual_lines.append("")
            manual_lines.append(
                f"_Showing {max_rows} of {len(seeds.sponsors_blank_rows)} blank rows._"
            )


def _append_profile_coverage_block(
    manual_lines: list[str],
    seeds: SeedPendingSummary,
) -> None:
    """Append the player profile hand/grip/style coverage subsection."""
    manual_lines.append("")
    if seeds.source == "postgres":
        manual_lines.append(
            "### Player Profile Coverage "
            "(`marts.dim_players` + `corrections.player_profile`)"
        )
    else:
        manual_lines.append("### Player Profile Overrides CSV")
    manual_lines.append("")
    if not seeds.profiles_csv_exists:
        if seeds.source == "postgres":
            manual_lines.append("Skipped (`marts.dim_players` not built yet).")
        else:
            manual_lines.append(
                "`dbt/seeds/player_profile_overrides.csv` was not found."
            )
    elif seeds.source == "postgres":
        manual_lines.append(
            f"- {_fmt_int(seeds.profiles_missing_any)} of "
            f"{_fmt_int(seeds.profiles_total)} players still missing `hand`, "
            f"`grip`, or `style`."
        )
    else:
        manual_lines.append(
            f"- {_fmt_int(seeds.profiles_missing_any)} of "
            f"{_fmt_int(seeds.profiles_total)} rows still missing `hand`, "
            f"`grip`, or `style`."
        )


def _append_identity_review_block(
    manual_lines: list[str],
    id_rev: IdentityReviewSummary,
    *,
    max_rows: int,
) -> None:
    """Append the ``logs/player_identity_review.csv`` summary subsection."""
    manual_lines.append("")
    manual_lines.append("### Player Identity Review CSV")
    manual_lines.append("")
    if id_rev.lock_present:
        manual_lines.append(
            "> **Note:** A spreadsheet lock file is present for "
            "`logs/player_identity_review.csv`. Save and close the file "
            "before syncing or applying."
        )
        manual_lines.append("")
    if not id_rev.csv_exists:
        manual_lines.append(
            "`logs/player_identity_review.csv` was not found. "
            "Run `make player-identity-review` to generate it."
        )
        return
    if id_rev.error:
        manual_lines.append(
            f"Could not read `logs/player_identity_review.csv`: "
            f"{_md_cell(id_rev.error)}."
        )
        return

    flagged_total = (
        id_rev.wtt_rows + id_rev.cross_league_rows + id_rev.intra_league_rows
    )
    manual_lines.append(
        f"- **Flagged pairs:** {_fmt_int(flagged_total)} "
        f"({_fmt_int(id_rev.wtt_rows)} `wtt_match`, "
        f"{_fmt_int(id_rev.cross_league_rows)} `cross_league_match`, "
        f"{_fmt_int(id_rev.intra_league_rows)} `intra_league_dup`)."
    )
    manual_lines.append(
        f"- **Unmatched manual lookup anchors:** "
        f"{_fmt_int(id_rev.manual_lookup_rows)} `manual_lookup` rows."
    )
    manual_lines.append(
        f"- **Unapplied filled edits:** "
        f"{_fmt_int(len(id_rev.pending_entries))} rows with `decision` "
        "or `manual_ittf_id`."
    )
    if id_rev.pending_entries:
        manual_lines.append("")
        shown_pending = id_rev.pending_entries[:max_rows]
        pending_rows = [
            [
                f"`{_md_cell(p.review_type)}`",
                _md_cell(p.decision),
                _md_cell(p.manual_ittf_id),
                _md_cell(
                    f"{p.source_system}:{p.source_id} ({p.source_name})"
                    if p.source_name
                    else f"{p.source_system}:{p.source_id}"
                ),
                _md_cell(
                    f"{p.target_system}:{p.target_id}"
                    if p.target_id
                    else p.target_system
                ),
            ]
            for p in shown_pending
        ]
        manual_lines.append(
            _md_table(
                ["Type", "Decision", "Manual ITTF", "Source", "Target"],
                pending_rows,
            )
        )
        if len(id_rev.pending_entries) > max_rows:
            manual_lines.append("")
            manual_lines.append(
                f"_Showing {max_rows} of {len(id_rev.pending_entries)} pending rows._"
            )
        manual_lines.append("")
        manual_lines.append(
            "Run `make player-identity-apply` (or add `FETCH_MISSING=1` "
            "to fetch missing WTT IDs) and then `make dbt-build`."
        )


def render_health_report(
    data: HealthReportData,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
) -> str:
    """Render collected pipeline health data into Markdown."""
    sections = [
        _render_header_section(data),
        _render_at_a_glance_section(data),
        _render_failed_fetches_section(data, max_rows=max_rows),
        _render_live_matches_section(data, max_rows=max_rows),
        _render_dbt_results_section(data, max_rows=max_rows),
        _render_pending_manual_section(data, max_rows=max_rows),
    ]
    return "\n\n".join(sections) + "\n"
