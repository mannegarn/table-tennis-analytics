"""Generate a Markdown summary of all data currently stored in PostgreSQL.

Public CLI and re-export facade for ``tt-update-summary`` (``make update-summary``),
which writes ``docs/data-summary.md``.

Section queries and Markdown renderers are organized by domain under
``tt_stats.summary_sections``:
- ``helpers``: read-only SQL utilities and Markdown table/number formatters
- ``overview``: database header plus WTT and ITTF coverage and profile tables
- ``sources_europe``: European domestic leagues and national championships
- ``sources_asia_americas``: Asian and Americas domestic leagues and nationals
- ``sources_international``: ETTU, ITTF Results, and Multi-Sport / Euro Majors
- ``marts_and_ratings``: ``WAREHOUSE_SCHEMAS``, ``ingest_runs`` histories,
  unified ``marts.*`` and Glicko-2 counts, table inventory, and report assembly
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.summary_sections import (
    WAREHOUSE_SCHEMAS,
    _coverage_row,
    _fetch_all,
    _fetch_one,
    _field_completeness_rows,
    _fmt_int,
    _fmt_pair,
    _fmt_pct,
    _format_ingest_run_rows,
    _md_table,
    _regclass_exists,
    build_summary_markdown,
)

logger = get_logger(__name__)

DEFAULT_OUTPUT_PATH = project_root() / "docs" / "data-summary.md"


def write_summary(output_path: Path = DEFAULT_OUTPUT_PATH) -> Path:
    """Connect to PostgreSQL, generate the summary, and write it to disk."""
    with get_connection() as conn:
        markdown = build_summary_markdown(conn)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(markdown, encoding="utf-8")
    logger.info("Wrote database summary to %s", output_path)
    return output_path


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for ``tt-update-summary``."""
    parser = argparse.ArgumentParser(
        description="Generate a Markdown summary of all data in PostgreSQL."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Output Markdown path (default: {DEFAULT_OUTPUT_PATH})",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-update-summary``."""
    configure_logging()
    args = _parse_args(argv)
    output_path = write_summary(args.output)
    print(f"Summary written to {output_path}")  # noqa: T201
    return 0


__all__ = [
    "DEFAULT_OUTPUT_PATH",
    "WAREHOUSE_SCHEMAS",
    "_coverage_row",
    "_fetch_all",
    "_fetch_one",
    "_field_completeness_rows",
    "_fmt_int",
    "_fmt_pair",
    "_fmt_pct",
    "_format_ingest_run_rows",
    "_md_table",
    "_parse_args",
    "_regclass_exists",
    "build_summary_markdown",
    "main",
    "write_summary",
]


if __name__ == "__main__":
    raise SystemExit(main())
