"""Section-by-section HTML renderers for the static repo status page.

Each section renderer takes typed dataclasses from ``models`` and returns an
HTML fragment; ``render_html`` combines them with ``REPORT_CSS`` into one
self-contained HTML document.
"""

from __future__ import annotations

from tt_stats.repo_status_sections.html_primitives import (
    REPORT_CSS,
    _esc,
    _layer_color,
    _render_bar_row,
    _render_card,
    _render_stacked_language_bar,
    _render_svg_bar_chart,
)
from tt_stats.repo_status_sections.models import (
    LANGUAGE_COLORS,
    ArtifactStats,
    DbStats,
    GitStats,
    RepoStatus,
    _fmt_bytes,
    _fmt_int,
    _fmt_pct,
    _fmt_ratio,
)


def _render_top_cards(status: RepoStatus) -> str:
    """Render the six headline KPI cards at the top of the report."""
    py = status.python
    dbt = status.dbt
    dbt_models = dbt.staging_models + dbt.intermediate_models + dbt.marts_models
    test_ratio = _fmt_ratio(py.test_code_lines, py.source_code_lines)
    typed_pct = _fmt_pct(py.typed_return_defs, py.total_defs)

    top_card_items = [
        _render_card(
            "Lines of code",
            _fmt_int(status.code_lines),
            f"{_fmt_int(status.total_lines)} total incl. blanks & comments",
        ),
        _render_card(
            "Tracked text files",
            _fmt_int(status.counted_files),
            f"{len(status.languages)} languages · {status.total_tracked_files} tracked",
        ),
        _render_card(
            "Python defs",
            _fmt_int(py.total_defs),
            f"{py.classes} classes · {typed_pct} return-typed",
        ),
        _render_card(
            "dbt models",
            _fmt_int(dbt_models),
            f"{dbt.staging_models} stg · {dbt.intermediate_models} int "
            f"· {dbt.marts_models} mart",
        ),
        _render_card(
            "Tests & ratio",
            _fmt_int(py.test_functions),
            f"{test_ratio} test/src lines · {dbt.singular_tests} SQL tests",
        ),
        _render_card(
            "CLI & schema",
            _fmt_int(status.cli_scripts),
            f"{status.make_targets} make targets · {status.migration_files} migrations",
        ),
    ]
    return f'<div class="cards">{"".join(top_card_items)}</div>'


def _render_scale_section(status: RepoStatus) -> str:
    """Render the engineering capability checklist (built vs not built yet)."""
    present_rows = []
    missing_rows = []
    for item in status.checklist:
        li = (
            "<li>"
            f'<span class="badge {"badge-yes" if item.present else "badge-no"}">'
            f"{'Built' if item.present else 'Not yet'}</span>"
            f"<div><strong>{_esc(item.label)}</strong>"
            f'<div class="muted small">{_esc(item.detail)}</div></div>'
            "</li>"
        )
        if item.present:
            present_rows.append(li)
        else:
            missing_rows.append(li)

    dbt_total = (
        status.dbt.staging_models
        + status.dbt.intermediate_models
        + status.dbt.marts_models
    )
    context_blurb = (
        f"This repo has {_fmt_int(status.code_lines)} lines of non-blank code "
        f"across {status.counted_files} tracked text files, "
        f"{dbt_total} dbt models, {status.migration_files} SQL migrations, "
        f"{status.cli_scripts} CLI commands, and "
        f"{_fmt_int(status.python.test_functions)} Python test functions. "
        "By scope and discipline, it sits solidly in serious solo/portfolio "
        "data-platform territory: larger and much better tested than a typical "
        "weekend script, while intentionally simpler than a multi-team cloud SaaS."
    )
    return (
        "<section>"
        "<h2>Scale check: home project vs production system</h2>"
        f'<p class="lead">{_esc(context_blurb)}</p>'
        '<div class="two-col">'
        '<div class="panel"><h3>What this repo actually has</h3>'
        f'<ul class="checklist">{"".join(present_rows)}</ul></div>'
        '<div class="panel"><h3>Not built yet (typical of big production systems)</h3>'
        f'<ul class="checklist">{"".join(missing_rows)}</ul></div>'
        "</div></section>"
    )


def _render_languages_section(status: RepoStatus) -> str:
    """Render the line-count table by language and the excluded-files footnote."""
    lang_rows = "".join(
        "<tr>"
        f'<td><i class="swatch" style="background:'
        f'{LANGUAGE_COLORS.get(lang.language, "#8b949e")}"></i>'
        f"{_esc(lang.language)}</td>"
        f'<td class="num">{lang.files}</td>'
        f'<td class="num">{_fmt_int(lang.total_lines)}</td>'
        f'<td class="num">{_fmt_int(lang.blank_lines)}</td>'
        f'<td class="num">{_fmt_int(lang.comment_lines)}</td>'
        f'<td class="num"><strong>{_fmt_int(lang.code_lines)}</strong></td>'
        f'<td class="num">{_fmt_pct(lang.code_lines, status.code_lines)}</td>'
        "</tr>"
        for lang in status.languages
    )
    excluded_note = (
        f"Excluded from code totals: {status.excluded.lockfiles} lockfiles "
        f"({_fmt_int(status.excluded.lockfile_lines)} lines), "
        f"{status.excluded.binary_files} binary assets, "
        f"{status.excluded.marker_files} empty marker files (.gitkeep, py.typed), "
        f"and {status.excluded.generated_files} generated report file(s). "
        "Private folders (such as Guidance_files/) and local dbt seeds are "
        "not tracked in git and are not read."
    )
    return f"""  <section>
    <h2>Code by language</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Language</th>
            <th class="num">Files</th>
            <th class="num">Total</th>
            <th class="num">Blank</th>
            <th class="num">Comment</th>
            <th class="num">Code</th>
            <th class="num">Share</th>
          </tr>
        </thead>
        <tbody>{lang_rows}</tbody>
      </table>
    </div>
    <p class="muted small">{_esc(excluded_note)}</p>
  </section>"""


def _render_areas_section(status: RepoStatus) -> str:
    """Render code breakdown by top-level pipeline area and dbt layout cards."""
    dbt = status.dbt
    max_area_code = max((a.code_lines for a in status.areas), default=1) or 1
    area_bars = "".join(
        _render_bar_row(
            a.area,
            f"{_fmt_int(a.code_lines)} lines · {a.files} files",
            (a.code_lines / max_area_code) * 100,
            "#3178c6",
            sub=f" · {a.description}" if a.description else "",
        )
        for a in status.areas
    )
    sources_sub = (
        ", ".join(dbt.source_folders) + f" · {dbt.local_seed_files} local CSV seeds"
    )
    dbt_summary_cards = (
        '<div class="mini-grid">'
        f"{_render_card('Macros', _fmt_int(dbt.macros), 'shared Jinja SQL helpers')}"
        + _render_card(
            "Singular SQL tests", _fmt_int(dbt.singular_tests), "dbt/tests/*.sql"
        )
        + _render_card(
            "YAML data tests",
            _fmt_int(dbt.generic_test_refs),
            f"parsed across {dbt.yaml_files} YAML files",
        )
        + _render_card(
            "Sources & seeds", _fmt_int(len(dbt.source_folders)), sources_sub
        )
        + "</div>"
    )
    return f"""  <section>
    <h2>Code by pipeline area</h2>
    <div class="panel">{area_bars}</div>
    <div class="panel">
      <h3>dbt warehouse layout</h3>
      {dbt_summary_cards}
    </div>
  </section>"""


def _render_python_anatomy_section(status: RepoStatus) -> str:
    """Render Python AST metrics, largest files, longest functions, and imports."""
    py = status.python
    typed_pct = _fmt_pct(py.typed_return_defs, py.total_defs)

    py_cards = (
        '<div class="mini-grid">'
        + _render_card(
            "Functions / methods",
            _fmt_int(py.total_defs),
            f"{py.functions} fn · {py.async_functions} async · {py.methods} methods",
        )
        + _render_card("Classes", _fmt_int(py.classes), f"{py.dataclasses} dataclasses")
        + _render_card(
            "Avg def length",
            f"{py.avg_func_lines:.1f} lines",
            f"{typed_pct} have return annotations",
        )
        + _render_card(
            "TODO / FIXME",
            _fmt_int(py.todo_count),
            f"{py.test_files} test files · {py.test_functions} test_* defs",
        )
        + "</div>"
    )
    largest_file_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(f.relpath)}</code></td>"
        f"<td>{_esc(f.language)}</td>"
        f'<td class="num">{_fmt_int(f.code_lines)}</td>'
        f'<td class="num">{_fmt_int(f.total_lines)}</td>'
        "</tr>"
        for f in status.largest_files
    )
    longest_fn_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(fn.name)}()</code></td>"
        f"<td><code>{_esc(fn.relpath)}:{fn.start_line}</code></td>"
        f'<td class="num">{fn.line_count}</td>'
        "</tr>"
        for fn in py.longest_functions
    )
    import_pills = "".join(
        f'<span class="pill">{_esc(name)} <strong>{count}</strong></span>'
        for name, count in py.top_imports
    )

    return f"""  <section>
    <h2>Python &amp; codebase anatomy</h2>
    {py_cards}
    <div class="two-col">
      <div class="panel">
        <h3>Largest source files (code lines)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>File</th>
                <th>Lang</th>
                <th class="num">Code</th>
                <th class="num">Total</th>
              </tr>
            </thead>
            <tbody>{largest_file_rows}</tbody>
          </table>
        </div>
      </div>
      <div class="panel">
        <h3>Longest Python defs (excl. tests)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Function</th><th>Location</th><th class="num">Lines</th></tr>
            </thead>
            <tbody>{longest_fn_rows}</tbody>
          </table>
        </div>
      </div>
    </div>
    <div class="panel">
      <h3>Most-imported top-level Python modules (import statements)</h3>
      <div class="pills">{import_pills}</div>
    </div>
  </section>"""


def _render_db_section(db: DbStats, artifacts: ArtifactStats) -> str:
    """Render PostgreSQL catalog size/schema/table breakdowns and disk snapshots."""
    pq_sub = (
        f"{_fmt_int(artifacts.parquet_rows)} rows · "
        f"{_fmt_bytes(artifacts.parquet_bytes)}"
    )
    pq_card = _render_card(
        "Parquet files (app/data)", _fmt_int(artifacts.parquet_files), pq_sub
    )
    json_card = _render_card(
        "Web JSON (web/public/data)",
        _fmt_int(artifacts.web_json_files),
        _fmt_bytes(artifacts.web_json_bytes),
    )
    artifact_card = (
        '<div class="panel artifact-strip">'
        "<h3>Exported snapshots on disk (read by front ends)</h3>"
        f'<div class="mini-grid">{pq_card}{json_card}</div></div>'
    )
    if not db.available:
        return (
            "<section><h2>Database footprint (PostgreSQL)</h2>"
            f'<div class="notice">Database stats unavailable: {_esc(db.error)}. '
            "Start Docker Postgres and re-run <code>make repo-status</code> "
            "to include table and row counts.</div>"
            f"{artifact_card}</section>"
        )

    mig_sub = (
        f"{db.migrations_applied} migrations applied"
        if db.migrations_applied is not None
        else "catalog snapshot"
    )
    db_size_card = _render_card(
        "Database size",
        _fmt_bytes(db.total_bytes),
        f"{db.database} · Postgres {db.version}",
    )
    tables_card = _render_card(
        "Tables",
        _fmt_int(db.total_tables),
        f"{db.total_views} views · {db.total_matviews} matviews",
    )
    rows_card = _render_card(
        "Estimated rows",
        _fmt_int(db.total_rows_est),
        "from pg_stat_user_tables / pg_class",
    )
    schemas_card = _render_card("Schemas", _fmt_int(len(db.schemas)), mig_sub)
    cards = (
        f'<div class="cards">{db_size_card}{tables_card}{rows_card}{schemas_card}</div>'
    )

    schema_rows = []
    max_schema_bytes = max((s.total_bytes for s in db.schemas), default=1) or 1
    schema_bars = []
    for s in db.schemas:
        pct = (s.total_bytes / max_schema_bytes) * 100
        schema_bars.append(
            _render_bar_row(
                s.schema,
                f"{_fmt_bytes(s.total_bytes)} · {_fmt_int(s.rows_est)} rows",
                pct,
                _layer_color(s.layer),
                sub=f" · {s.layer}",
            )
        )
        schema_rows.append(
            "<tr>"
            f"<td><code>{_esc(s.schema)}</code></td>"
            f"<td>{_esc(s.layer)}</td>"
            f'<td class="num">{s.tables}</td>'
            f'<td class="num">{s.views}</td>'
            f'<td class="num">{_fmt_int(s.rows_est)}</td>'
            f'<td class="num">{_fmt_bytes(s.table_bytes)}</td>'
            f'<td class="num">{_fmt_bytes(s.index_bytes)}</td>'
            f'<td class="num"><strong>{_fmt_bytes(s.total_bytes)}</strong></td>'
            "</tr>"
        )

    table_rows = []
    for t in db.largest_tables:
        idx_share = _fmt_pct(t.index_bytes, t.total_bytes)
        table_rows.append(
            "<tr>"
            f"<td><code>{_esc(t.schema)}.{_esc(t.table)}</code></td>"
            f'<td class="num">{_fmt_int(t.rows_est)}</td>'
            f'<td class="num">{_fmt_bytes(t.table_bytes)}</td>'
            f'<td class="num">{_fmt_bytes(t.index_bytes)} ({idx_share})</td>'
            f'<td class="num">{_fmt_bytes(t.toast_bytes)}</td>'
            f'<td class="num"><strong>{_fmt_bytes(t.total_bytes)}</strong></td>'
            "</tr>"
        )

    return (
        "<section>"
        "<h2>Database footprint (PostgreSQL)</h2>"
        '<p class="muted small">Row counts are catalog estimates '
        "(<code>pg_stat_user_tables</code> / <code>pg_class</code>) for instant "
        "read-only reporting. Exact coverage counts live in "
        "<code>docs/data-summary.md</code>.</p>"
        f"{cards}"
        f'<div class="panel"><h3>Size by schema</h3>{"".join(schema_bars)}</div>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>Schema</th><th>Layer</th><th class='num'>Tables</th>"
        "<th class='num'>Views</th><th class='num'>Rows (est.)</th>"
        "<th class='num'>Heap</th><th class='num'>Indexes</th>"
        "<th class='num'>Total</th></tr></thead>"
        f"<tbody>{''.join(schema_rows)}</tbody></table></div>"
        '<div class="panel"><h3>Top 15 largest tables</h3>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>Table</th><th class='num'>Rows (est.)</th><th class='num'>Heap</th>"
        "<th class='num'>Indexes</th><th class='num'>TOAST</th>"
        "<th class='num'>Total</th></tr></thead>"
        f"<tbody>{''.join(table_rows)}</tbody></table></div></div>"
        f"{artifact_card}"
        "</section>"
    )


def _render_git_section(git: GitStats) -> str:
    """Render commit totals, monthly/weekday/hour SVG charts, and top file churn."""
    if not git.available:
        return (
            "<section><h2>Git history &amp; momentum</h2>"
            '<div class="notice">Git history is unavailable (shallow clone or '
            "no commits found).</div></section>"
        )

    commits_card = _render_card(
        "Commits",
        _fmt_int(git.total_commits),
        f"{git.first_date} to {git.last_date}",
    )
    age_card = _render_card(
        "Repo age",
        f"{git.span_days} days",
        f"{git.active_days} active coding days",
    )
    streak_card = _render_card(
        "Longest streak",
        f"{git.longest_streak_days} days",
        f"{git.avg_per_active_day:.1f} commits / active day",
    )
    rhythm_card = _render_card(
        "Peak rhythm",
        git.busiest_weekday,
        f"most commits around {git.busiest_hour:02d}:00",
    )
    cards = (
        f'<div class="cards">{commits_card}{age_card}{streak_card}{rhythm_card}</div>'
    )

    monthly_items = [(m.month[2:], m.commits) for m in git.monthly_commits]
    monthly_svg = _render_svg_bar_chart(
        monthly_items,
        width=640,
        height=175,
        color="#2da44e",
        label_every=max(len(monthly_items) // 8, 1),
        aria_label="Commits per month",
    )
    weekday_svg = _render_svg_bar_chart(
        git.weekday_counts,
        width=320,
        height=165,
        color="#3178c6",
        aria_label="Commits by weekday",
    )
    hour_items = [(f"{h:02d}", count) for h, count in enumerate(git.hour_counts)]
    hour_svg = _render_svg_bar_chart(
        hour_items,
        width=480,
        height=165,
        color="#e38c00",
        label_every=3,
        aria_label="Commits by hour of day",
    )

    churn_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(c.relpath)}</code></td>"
        f'<td class="num">{c.commits}</td>'
        "</tr>"
        for c in git.top_churn_files
    )

    return (
        "<section>"
        "<h2>Git history &amp; momentum</h2>"
        f"{cards}"
        f'<div class="panel"><h3>Commits per month</h3>{monthly_svg}</div>'
        '<div class="two-col">'
        f'<div class="panel"><h3>Commits by weekday</h3>{weekday_svg}</div>'
        f'<div class="panel"><h3>Commits by hour (author timezone)</h3>{hour_svg}</div>'
        "</div>"
        '<div class="panel"><h3>Top 10 most-changed files (churn)</h3>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>File</th><th class='num'>Commits</th></tr></thead>"
        f"<tbody>{churn_rows}</tbody></table></div></div>"
        "</section>"
    )


def render_html(status: RepoStatus) -> str:
    """Render a RepoStatus snapshot into one self-contained HTML document."""
    top_cards = _render_top_cards(status)
    language_bar = _render_stacked_language_bar(status)
    scale_section = _render_scale_section(status)
    languages_section = _render_languages_section(status)
    areas_section = _render_areas_section(status)
    python_section = _render_python_anatomy_section(status)
    db_section = _render_db_section(status.db, status.artifacts)
    git_section = _render_git_section(status.git)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PingPongStats Repo Status</title>
<style>
{REPORT_CSS}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>PingPongStats Repo Status</h1>
      <div class="muted small">
        Curiosity snapshot of codebase scale, database footprint, and git history.
        Not a KPI.
      </div>
    </div>
    <div class="muted small">Generated {_esc(status.generated_at)}</div>
  </header>

  {top_cards}
  <div class="panel">
    <h3>Language mix (by code lines)</h3>
    {language_bar}
  </div>

  {scale_section}

{languages_section}

{areas_section}

{python_section}

  {db_section}
  {git_section}

  <footer>
    Regenerate anytime with <code>make repo-status</code>
    (or <code>uv run tt-repo-status --skip-db</code> when Docker Postgres is stopped).
    Only aggregate code, git, and catalog counts are included.
  </footer>
</div>
</body>
</html>
"""
