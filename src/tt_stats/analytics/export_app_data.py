"""Export warehouse marts to compact Parquet snapshots for the Streamlit app.

Run via:
    make app-refresh
or:
    uv run tt-app-export

The exported Parquet files are written to ``app/data/`` (explicitly tracked in
git via ``!app/data/*.parquet`` while other ``*.parquet`` files stay ignored)
so Streamlit Community Cloud can load everything without hitting Postgres.
``dim_players.parquet`` includes only senior-singles players and exports
integer ``age`` at export time rather than ``dob``.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from tt_stats.core.config import Settings, get_settings, project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger

if TYPE_CHECKING:
    from psycopg import Connection

logger = get_logger(__name__)


@dataclass(frozen=True)
class ExportQuery:
    """A named SQL query and its destination Parquet filename."""

    filename: str
    sql: str


# Each entry defines one Parquet snapshot written to app/data/ with a
# deterministic ORDER BY so no-op refreshes never churn binary files in git.
EXPORT_QUERIES: tuple[ExportQuery, ...] = (
    ExportQuery(
        filename="dim_events.parquet",
        sql="""
        SELECT
            event_sk,
            source_event_id,
            source_system,
            event_name,
            event_type,
            event_tier_name,
            event_year,
            start_date,
            end_date,
            duration_days,
            country,
            city,
            continent_code,
            ball_sponsor,
            table_sponsor,
            has_matches,
            has_match_details,
            has_commentary,
            has_sponsors
        FROM marts.dim_events
        ORDER BY event_sk ASC
        """,
    ),
    ExportQuery(
        filename="dim_players.parquet",
        sql="""
        WITH senior_players AS (
            SELECT p1_player_sk AS player_sk
            FROM marts.fct_senior_singles_matches
            WHERE p1_player_sk IS NOT NULL
            UNION
            SELECT p2_player_sk AS player_sk
            FROM marts.fct_senior_singles_matches
            WHERE p2_player_sk IS NOT NULL
        )
        SELECT
            p.player_sk,
            p.ittf_id,
            p.player_name,
            p.country_code,
            p.country_name,
            p.organization_code,
            p.organization_name,
            CASE
                WHEN
                    p.dob IS NOT NULL
                    AND p.dob >= (CURRENT_DATE - INTERVAL '120 years')::date
                    AND p.dob <= CURRENT_DATE
                    THEN EXTRACT(YEAR FROM AGE(CURRENT_DATE, p.dob))::integer
            END AS age,
            p.gender,
            p.hand,
            p.grip,
            p.style,
            p.head_shot,
            p.has_wtt_profile
        FROM marts.dim_players AS p
        INNER JOIN senior_players AS sp
            ON p.player_sk = sp.player_sk
        ORDER BY p.player_sk ASC
        """,
    ),
    ExportQuery(
        filename="fct_senior_singles_matches.parquet",
        sql="""
        SELECT
            match_sk,
            event_sk,
            source_system,
            is_team_rubber,
            p1_player_sk,
            p2_player_sk,
            winner_player_sk,
            loser_player_sk,
            winner_side,
            gender_category,
            round_code,
            round_stage,
            round_order,
            start_date_utc,
            start_date_local,
            match_format,
            best_of,
            scheduled_games,
            max_points_per_game,
            advantage_per_game,
            sudden_death_point,
            decider_game_rule,
            result_type,
            is_default_result,
            is_rating_eligible,
            has_result,
            has_score_anomaly,
            games_won_p1,
            games_won_p2,
            points_won_p1,
            points_won_p2
        FROM marts.fct_senior_singles_matches
        ORDER BY match_sk ASC
        """,
    ),
    ExportQuery(
        filename="fct_team_rubber_results.parquet",
        sql="""
        SELECT
            match_sk,
            event_sk,
            parent_document_code,
            p1_team_result,
            p2_team_result
        FROM marts.fct_team_rubber_results
        ORDER BY match_sk ASC
        """,
    ),
    ExportQuery(
        filename="fct_senior_singles_games.parquet",
        sql="""
        SELECT
            match_sk,
            game_number,
            p1_points,
            p2_points,
            starting_points,
            p1_points_played,
            p2_points_played,
            point_margin,
            winner_side,
            is_valid_game_score,
            is_rating_eligible
        FROM marts.fct_senior_singles_games
        ORDER BY
            match_sk ASC,
            game_number ASC
        """,
    ),
    ExportQuery(
        filename="catalog_matches_by_event_gender.parquet",
        sql="""
        SELECT
            event_sk,
            gender_category,
            discipline,
            is_youth,
            is_para,
            COUNT(*)::bigint AS match_count
        FROM marts.dim_matches
        GROUP BY 1, 2, 3, 4, 5
        ORDER BY 1, 2, 3, 4, 5
        """,
    ),
    ExportQuery(
        filename="fct_glicko_match_ratings.parquet",
        sql="""
        SELECT
            match_sk,
            event_sk,
            gender_category,
            rating_date,
            rating_seq,
            p1_player_sk,
            p2_player_sk,
            ROUND(p1_pre_rating::numeric, 2)::real AS p1_pre_rating,
            ROUND(p1_pre_rd::numeric, 2)::real AS p1_pre_rd,
            ROUND(p1_pre_vol::numeric, 5)::real AS p1_pre_vol,
            ROUND(p1_post_rating::numeric, 2)::real AS p1_post_rating,
            ROUND(p1_post_rd::numeric, 2)::real AS p1_post_rd,
            ROUND(p1_post_vol::numeric, 5)::real AS p1_post_vol,
            ROUND(p2_pre_rating::numeric, 2)::real AS p2_pre_rating,
            ROUND(p2_pre_rd::numeric, 2)::real AS p2_pre_rd,
            ROUND(p2_pre_vol::numeric, 5)::real AS p2_pre_vol,
            ROUND(p2_post_rating::numeric, 2)::real AS p2_post_rating,
            ROUND(p2_post_rd::numeric, 2)::real AS p2_post_rd,
            ROUND(p2_post_vol::numeric, 5)::real AS p2_post_vol,
            ROUND(p1_expected_win_prob::numeric, 4)::real AS p1_expected_win_prob,
            p1_actual_score::real AS p1_actual_score
        FROM analytics.fct_glicko_match_ratings
        ORDER BY
            gender_category ASC,
            rating_seq ASC,
            match_sk ASC
        """,
    ),
    ExportQuery(
        filename="dim_table_brands.parquet",
        sql="""
        SELECT
            table_sponsor,
            table_group,
            notes
        FROM analytics.dim_table_brands
        ORDER BY
            table_group ASC,
            table_sponsor ASC
        """,
    ),
    ExportQuery(
        filename="fct_glicko_set_ratings.parquet",
        sql="""
        SELECT
            match_sk,
            event_sk,
            gender_category,
            rating_date,
            rating_seq,
            p1_player_sk,
            p2_player_sk,
            games_won_p1::smallint AS games_won_p1,
            games_won_p2::smallint AS games_won_p2,
            ROUND(p1_pre_rating::numeric, 2)::real AS p1_pre_rating,
            ROUND(p1_pre_rd::numeric, 2)::real AS p1_pre_rd,
            ROUND(p1_pre_vol::numeric, 5)::real AS p1_pre_vol,
            ROUND(p1_post_rating::numeric, 2)::real AS p1_post_rating,
            ROUND(p1_post_rd::numeric, 2)::real AS p1_post_rd,
            ROUND(p1_post_vol::numeric, 5)::real AS p1_post_vol,
            ROUND(p2_pre_rating::numeric, 2)::real AS p2_pre_rating,
            ROUND(p2_pre_rd::numeric, 2)::real AS p2_pre_rd,
            ROUND(p2_pre_vol::numeric, 5)::real AS p2_pre_vol,
            ROUND(p2_post_rating::numeric, 2)::real AS p2_post_rating,
            ROUND(p2_post_rd::numeric, 2)::real AS p2_post_rd,
            ROUND(p2_post_vol::numeric, 5)::real AS p2_post_vol,
            ROUND(p1_expected_win_prob::numeric, 4)::real AS p1_expected_win_prob,
            ROUND(p1_actual_score::numeric, 4)::real AS p1_actual_score
        FROM analytics.fct_glicko_set_ratings
        ORDER BY
            gender_category ASC,
            rating_seq ASC,
            match_sk ASC
        """,
    ),
    ExportQuery(
        filename="fct_glicko_point_ratings.parquet",
        sql="""
        SELECT
            match_sk,
            event_sk,
            gender_category,
            rating_date,
            rating_seq,
            p1_player_sk,
            p2_player_sk,
            points_won_p1::smallint AS points_won_p1,
            points_won_p2::smallint AS points_won_p2,
            ROUND(p1_pre_rating::numeric, 2)::real AS p1_pre_rating,
            ROUND(p1_pre_rd::numeric, 2)::real AS p1_pre_rd,
            ROUND(p1_pre_vol::numeric, 5)::real AS p1_pre_vol,
            ROUND(p1_post_rating::numeric, 2)::real AS p1_post_rating,
            ROUND(p1_post_rd::numeric, 2)::real AS p1_post_rd,
            ROUND(p1_post_vol::numeric, 5)::real AS p1_post_vol,
            ROUND(p2_pre_rating::numeric, 2)::real AS p2_pre_rating,
            ROUND(p2_pre_rd::numeric, 2)::real AS p2_pre_rd,
            ROUND(p2_pre_vol::numeric, 5)::real AS p2_pre_vol,
            ROUND(p2_post_rating::numeric, 2)::real AS p2_post_rating,
            ROUND(p2_post_rd::numeric, 2)::real AS p2_post_rd,
            ROUND(p2_post_vol::numeric, 5)::real AS p2_post_vol,
            ROUND(p1_expected_win_prob::numeric, 4)::real AS p1_expected_win_prob,
            ROUND(p1_actual_score::numeric, 4)::real AS p1_actual_score
        FROM analytics.fct_glicko_point_ratings
        ORDER BY
            gender_category ASC,
            rating_seq ASC,
            match_sk ASC
        """,
    ),
    # The newest rating of every player.
    ExportQuery(
        filename="player_category_ratings.parquet",
        sql="""
        WITH sides AS (
            SELECT
                category,
                gender_category,
                p1_player_sk AS player_sk,
                p1_post_rating AS rating,
                p1_post_rd AS rd,
                p1_post_vol AS vol,
                rating_date,
                rating_seq
            FROM analytics.fct_category_glicko_ratings
            UNION ALL
            SELECT
                category,
                gender_category,
                p2_player_sk AS player_sk,
                p2_post_rating AS rating,
                p2_post_rd AS rd,
                p2_post_vol AS vol,
                rating_date,
                rating_seq
            FROM analytics.fct_category_glicko_ratings
        )
        SELECT DISTINCT ON (category, gender_category, player_sk)
            category,
            gender_category,
            player_sk,
            ROUND(rating::numeric, 2)::real AS rating,
            ROUND(rd::numeric, 2)::real AS rd,
            ROUND(vol::numeric, 5)::real AS vol,
            rating_date AS last_match_date
        FROM sides
        ORDER BY
            category ASC,
            gender_category ASC,
            player_sk ASC,
            rating_seq DESC
        """,
    ),
    # One row per match and server, the same matches as in the next file. The points on
    # serve of one player are the points the other one received.
    ExportQuery(
        filename="fct_match_serve_points.parquet",
        sql="""
        SELECT
            match_sk,
            player_sk AS server_sk,
            serve_won::smallint AS serve_won,
            serve_lost::smallint AS serve_lost
        FROM marts.fct_player_match_point_stats
        WHERE is_rating_eligible AND serve_won + serve_lost > 0
        ORDER BY
            match_sk ASC,
            player_sk ASC
        """,
    ),
    ExportQuery(
        filename="player_serve_receive_stats.parquet",
        sql="""
        WITH player_source_totals AS (
            SELECT
                p.player_sk,
                p.source_system,
                COUNT(DISTINCT p.match_sk)::bigint AS matches,
                SUM(p.points_played)::bigint AS points_played,
                SUM(p.points_won)::bigint AS points_won,
                SUM(p.points_lost)::bigint AS points_lost,
                SUM(p.serve_points)::bigint AS serve_points,
                SUM(p.serve_won)::bigint AS serve_won,
                SUM(p.serve_lost)::bigint AS serve_lost,
                SUM(p.receive_points)::bigint AS receive_points,
                SUM(p.receive_won)::bigint AS receive_won,
                SUM(p.receive_lost)::bigint AS receive_lost
            FROM marts.fct_player_match_point_stats AS p
            WHERE p.is_rating_eligible
            GROUP BY
                p.player_sk,
                p.source_system
        )
        SELECT
            t.player_sk,
            t.source_system,
            COALESCE(dp.player_name, 'Unknown Player') AS "Player",
            COALESCE(dp.organization_code, '') AS "Organization",
            CASE
                WHEN dp.gender = 'M' THEN 'Men'
                WHEN dp.gender = 'F' THEN 'Women'
                ELSE 'Unknown'
            END AS "Gender",
            COALESCE(NULLIF(BTRIM(dp.style), ''), 'Unknown') AS "Style",
            COALESCE(NULLIF(BTRIM(dp.grip), ''), 'Unknown') AS "Grip",
            COALESCE(NULLIF(BTRIM(dp.hand), ''), 'Unknown') AS "Hand",
            t.matches AS "Matches",
            t.points_played AS "Points Played",
            t.points_won AS "Points Won",
            t.points_lost AS "Points Lost",
            t.serve_points AS "Serve Points",
            t.serve_won AS "Serve Won",
            t.serve_lost AS "Serve Lost",
            t.receive_points AS "Receive Points",
            t.receive_won AS "Receive Won",
            t.receive_lost AS "Receive Lost"
        FROM player_source_totals AS t
        INNER JOIN marts.dim_players AS dp
            ON t.player_sk = dp.player_sk
        ORDER BY
            t.matches DESC,
            t.points_played DESC,
            t.player_sk ASC,
            t.source_system ASC
        """,
    ),
)


LAST_COLLECTED_SQL = """
SELECT MAX(finished_at) AS last_collected_at
FROM (
    SELECT finished_at
    FROM ingest_wtt.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_ttbl.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_ttbl_damen.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_tleague.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_ettu.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_pl_superliga.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_mltt.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_jtta.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_uk.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_china.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_sweden.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_results_ittf.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_utt.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_ukraine.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_russia.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_korea.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_spain.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_multisport.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_germany_dm.ingest_runs
    WHERE status = 'succeeded'
    UNION ALL
    SELECT finished_at
    FROM ingest_usa.ingest_runs
    WHERE status = 'succeeded'
) AS runs
"""

MARTS_BUILT_SQL = """
SELECT built_at_utc
FROM marts.mart_metadata
LIMIT 1
"""

SERVE_RECEIVE_FILENAME = "player_serve_receive_stats.parquet"


def _format_utc(ts: datetime | None) -> str | None:
    if ts is None:
        return None
    return ts.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _fetch_marts_built_at(conn: Connection[Any]) -> datetime | None:
    has_table_row = conn.execute(
        "SELECT to_regclass('marts.mart_metadata') IS NOT NULL AS exists"
    ).fetchone()
    if not has_table_row or not has_table_row["exists"]:
        return None
    row = conn.execute(MARTS_BUILT_SQL).fetchone()
    value = row["built_at_utc"] if row else None
    return value if isinstance(value, datetime) else None


def default_output_dir() -> Path:
    """Return the default ``app/data`` directory at the repository root."""
    return project_root() / "app" / "data"


def export_all(settings: Settings, output_dir: Path | None = None) -> dict[str, int]:
    """Run every export query against Postgres and write Parquet files atomically.

    All Parquet files and ``snapshot_metadata.json`` are written into a sibling
    temporary directory first and moved into ``output_dir`` only after every
    query produces a non-empty DataFrame. Any failure or empty result leaves
    pre-existing files in ``output_dir`` untouched.

    Returns a mapping of ``filename -> row_count`` for logging and tests.
    """
    target_dir = output_dir or default_output_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory(
        prefix=f".{target_dir.name}.tmp-",
        dir=target_dir.parent,
    ) as tmp_dir_name:
        staging_dir = Path(tmp_dir_name)
        staged_files: list[Path] = []

        with get_connection(settings=settings) as conn:
            for item in EXPORT_QUERIES:
                rows = conn.execute(item.sql).fetchall()
                if not rows:
                    raise RuntimeError(
                        f"Export query for {item.filename} returned 0 rows; "
                        "aborting export"
                    )
                df = pl.DataFrame(rows, infer_schema_length=None)
                if df.is_empty() or df.width == 0:
                    raise RuntimeError(
                        f"Export query for {item.filename} produced an empty frame; "
                        "aborting export"
                    )
                staged_path = staging_dir / item.filename
                df.write_parquet(staged_path, compression="zstd")
                staged_files.append(staged_path)
                counts[item.filename] = df.height
                size_kb = staged_path.stat().st_size / 1024
                logger.info(
                    "app_snapshot_exported",
                    extra={
                        "snapshot_filename": item.filename,
                        "rows": df.height,
                        "size_kb": round(size_kb, 1),
                    },
                )

            marts_built_at = _fetch_marts_built_at(conn)
            last_collected_row = conn.execute(LAST_COLLECTED_SQL).fetchone()

        last_collected_raw = (
            last_collected_row["last_collected_at"] if last_collected_row else None
        )
        last_collected_at = (
            last_collected_raw if isinstance(last_collected_raw, datetime) else None
        )
        metadata = {
            "marts_built_at_utc": _format_utc(marts_built_at),
            "last_collected_at_utc": _format_utc(last_collected_at),
            "exported_at_utc": _format_utc(datetime.now(tz=UTC)),
        }
        staged_meta = staging_dir / "snapshot_metadata.json"
        staged_meta.write_text(
            json.dumps(metadata, indent=2) + "\n",
            encoding="utf-8",
        )
        staged_files.append(staged_meta)

        for staged_path in staged_files:
            staged_path.replace(target_dir / staged_path.name)

    return counts


def main() -> int:
    """CLI entry point for ``tt-app-export``."""
    configure_logging()
    settings = get_settings()
    counts = export_all(settings)
    total_rows = sum(counts.values())
    print(  # noqa: T201
        f"Exported {len(counts)} Parquet snapshots ({total_rows:,} rows) "
        f"-> {default_output_dir()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
