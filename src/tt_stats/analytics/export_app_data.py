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

import numpy as np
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
        filename="fct_senior_singles_games.parquet",
        sql="""
        SELECT
            match_sk,
            game_number,
            p1_points,
            p2_points,
            point_margin,
            winner_side,
            is_valid_game_score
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
        filename="fct_table_type_glicko_match_ratings.parquet",
        sql="""
        SELECT
            match_sk,
            event_sk,
            gender_category,
            table_group,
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
        FROM analytics.fct_table_type_glicko_match_ratings
        ORDER BY
            gender_category ASC,
            table_group ASC,
            rating_seq ASC,
            match_sk ASC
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
) AS runs
"""

MARTS_BUILT_SQL = """
SELECT built_at_utc
FROM marts.mart_metadata
LIMIT 1
"""

SERVE_RECEIVE_FILENAME = "player_serve_receive_stats.parquet"

COMMENTARY_EVENTS_SQL = """
WITH match_players AS (
    SELECT
        m.match_sk,
        m.p1_player_sk,
        m.p2_player_sk,
        UPPER(TRIM(p1.player_family_name || ' ' || p1.player_given_name)) AS p1_fg,
        UPPER(TRIM(p2.player_family_name || ' ' || p2.player_given_name)) AS p2_fg
    FROM marts.fct_senior_singles_matches AS m
    INNER JOIN marts.dim_players AS p1
        ON m.p1_player_sk = p1.player_sk
    INNER JOIN marts.dim_players AS p2
        ON m.p2_player_sk = p2.player_sk
    WHERE
        m.has_result
        AND NOT m.is_default_result
        AND m.result_type = 'played'
        AND m.p1_player_sk IS NOT NULL
        AND m.p2_player_sk IS NOT NULL
),

events AS (
    SELECT
        c.match_sk,
        c.sequence_number,
        c.action_type,
        mp.p1_player_sk,
        mp.p2_player_sk,
        mp.p1_fg,
        mp.p2_fg,
        CASE
            WHEN c.action_type = 'PT' THEN
                UPPER(TRIM(SUBSTRING(c.commentary_text FROM '^Point won by ([^,]+),')))
            WHEN c.action_type = 'SSR' THEN
                UPPER(
                    TRIM(
                        SUBSTRING(
                            c.commentary_text FROM '^Service change: (.+) to serve$'
                        )
                    )
                )
        END AS actor_name
    FROM marts.fct_match_commentary_wtt AS c
    INNER JOIN match_players AS mp
        ON c.match_sk = mp.match_sk
    WHERE c.action_type IN ('PT', 'SSR', 'DPT')
),

tagged AS (
    SELECT
        match_sk,
        sequence_number,
        action_type,
        p1_player_sk,
        p2_player_sk,
        CASE
            WHEN actor_name IS NULL THEN NULL
            WHEN actor_name = 'UNKNOWN PLAYER' THEN 0
            WHEN actor_name = p1_fg THEN 1
            WHEN actor_name = p2_fg THEN 2
            ELSE -1
        END AS raw_side
    FROM events
),

match_flags AS (
    SELECT
        match_sk,
        BOOL_OR(raw_side = 1) AS has_p1,
        BOOL_OR(raw_side = 2) AS has_p2,
        BOOL_OR(raw_side IS NULL AND action_type = 'PT') AS has_null_pt
    FROM tagged
    GROUP BY match_sk
)

SELECT
    t.match_sk,
    t.sequence_number,
    t.action_type,
    t.p1_player_sk,
    t.p2_player_sk,
    CASE
        WHEN t.raw_side IN (0, 1, 2) THEN t.raw_side
        WHEN t.raw_side = -1 AND mf.has_p1 AND NOT mf.has_p2 THEN 2
        WHEN t.raw_side = -1 AND mf.has_p2 AND NOT mf.has_p1 THEN 1
        ELSE t.raw_side
    END AS actor_side
FROM tagged AS t
INNER JOIN match_flags AS mf
    ON t.match_sk = mf.match_sk
WHERE NOT mf.has_null_pt
ORDER BY t.match_sk, t.sequence_number
"""

COMMENTARY_EVENT_SCHEMA: dict[str, pl.DataType] = {
    "match_sk": pl.Int64(),
    "sequence_number": pl.Int32(),
    "action_type": pl.String(),
    "p1_player_sk": pl.Int64(),
    "p2_player_sk": pl.Int64(),
    "actor_side": pl.Int8(),
}


def resolve_commentary_points(events: pl.DataFrame) -> pl.DataFrame:
    """Resolve server/receiver per point and cancel DPT-deleted points per match.

    Walks ``PT``, ``SSR``, and ``DPT`` commentary rows ordered by
    ``(match_sk, sequence_number)``, infers the opening server before the first
    ``SSR`` (accounting for ``UNKNOWN PLAYER`` toggles), flips service on
    subsequent ``SSR`` events, and pops deleted points on ``DPT``.
    """
    if events.is_empty():
        return pl.DataFrame(
            schema={
                "match_sk": pl.Int64(),
                "p1_player_sk": pl.Int64(),
                "p2_player_sk": pl.Int64(),
                "actor_side": pl.Int8(),
                "server_side": pl.Int8(),
            }
        )

    ordered = events.sort(["match_sk", "sequence_number"])
    m_arr = ordered["match_sk"].to_numpy()
    at_arr = ordered["action_type"].to_numpy()
    side_arr = ordered["actor_side"].fill_null(-99).to_numpy()

    n = len(m_arr)
    keep_pt = np.zeros(n, dtype=bool)
    server_arr = np.zeros(n, dtype=np.int8)

    i = 0
    while i < n:
        j = i
        ms = m_arr[i]
        while j < n and m_arr[j] == ms:
            j += 1

        # Infer opening server before first SSR (many matches log PT before first SSR).
        cur_server = 0
        unknown_ssr_before = 0
        for k in range(i, j):
            if at_arr[k] == "SSR":
                s_val = int(side_arr[k])
                if s_val in (1, 2):
                    cur_server = (3 - s_val) if (unknown_ssr_before % 2 == 0) else s_val
                    break
                unknown_ssr_before += 1

        if cur_server != 0:
            pt_stack: list[int] = []
            for k in range(i, j):
                act = at_arr[k]
                if act == "SSR":
                    s_val = int(side_arr[k])
                    cur_server = s_val if s_val in (1, 2) else (3 - cur_server)
                elif act == "PT":
                    s_val = int(side_arr[k])
                    if s_val in (1, 2):
                        server_arr[k] = cur_server
                        keep_pt[k] = True
                        pt_stack.append(k)
                elif act == "DPT" and pt_stack:
                    keep_pt[pt_stack.pop()] = False
        i = j

    return (
        ordered.with_columns(
            pl.Series("server_side", server_arr),
            pl.Series("keep_pt", keep_pt),
        )
        .filter(pl.col("keep_pt"))
        .select("match_sk", "p1_player_sk", "p2_player_sk", "actor_side", "server_side")
    )


def _clean_profile_attr(col_name: str, alias: str) -> pl.Expr:
    cleaned = pl.col(col_name).cast(pl.String).str.strip_chars()
    return (
        pl.when(cleaned.is_null() | (cleaned == ""))
        .then(pl.lit("Unknown"))
        .otherwise(cleaned)
        .alias(alias)
    )


def build_player_serve_receive_stats(
    events: pl.DataFrame,
    players: pl.DataFrame,
) -> pl.DataFrame:
    """Aggregate commentary-level point outcomes into per-player serve/receive stats."""
    pts = resolve_commentary_points(events)
    if pts.is_empty():
        return pl.DataFrame()

    p1_pts = pts.select(
        pl.col("match_sk"),
        pl.col("p1_player_sk").alias("player_sk"),
        (pl.col("actor_side") == 1).cast(pl.UInt32).alias("won"),
        (pl.col("server_side") == 1).cast(pl.UInt32).alias("served"),
        ((pl.col("server_side") == 1) & (pl.col("actor_side") == 1))
        .cast(pl.UInt32)
        .alias("serve_won"),
        (pl.col("server_side") == 2).cast(pl.UInt32).alias("received"),
        ((pl.col("server_side") == 2) & (pl.col("actor_side") == 1))
        .cast(pl.UInt32)
        .alias("receive_won"),
    )
    p2_pts = pts.select(
        pl.col("match_sk"),
        pl.col("p2_player_sk").alias("player_sk"),
        (pl.col("actor_side") == 2).cast(pl.UInt32).alias("won"),
        (pl.col("server_side") == 2).cast(pl.UInt32).alias("served"),
        ((pl.col("server_side") == 2) & (pl.col("actor_side") == 2))
        .cast(pl.UInt32)
        .alias("serve_won"),
        (pl.col("server_side") == 1).cast(pl.UInt32).alias("received"),
        ((pl.col("server_side") == 1) & (pl.col("actor_side") == 2))
        .cast(pl.UInt32)
        .alias("receive_won"),
    )

    norm_players = players.select(
        pl.col("player_sk").cast(pl.Int64),
        pl.col("player_name").fill_null("Unknown Player").alias("Player"),
        pl.col("organization_code").fill_null("").alias("Organization"),
        pl.when(pl.col("gender") == "M")
        .then(pl.lit("Men"))
        .when(pl.col("gender") == "F")
        .then(pl.lit("Women"))
        .otherwise(pl.lit("Unknown"))
        .alias("Gender"),
        _clean_profile_attr("style", "Style"),
        _clean_profile_attr("grip", "Grip"),
        _clean_profile_attr("hand", "Hand"),
    )

    return (
        pl.concat([p1_pts, p2_pts])
        .group_by("player_sk")
        .agg(
            pl.col("match_sk").n_unique().cast(pl.Int64).alias("Matches"),
            pl.len().cast(pl.Int64).alias("Points Played"),
            pl.col("won").sum().cast(pl.Int64).alias("Points Won"),
            pl.col("served").sum().cast(pl.Int64).alias("Serve Points"),
            pl.col("serve_won").sum().cast(pl.Int64).alias("Serve Won"),
            pl.col("received").sum().cast(pl.Int64).alias("Receive Points"),
            pl.col("receive_won").sum().cast(pl.Int64).alias("Receive Won"),
        )
        .with_columns(
            (pl.col("Points Played") - pl.col("Points Won")).alias("Points Lost"),
            (pl.col("Serve Points") - pl.col("Serve Won")).alias("Serve Lost"),
            (pl.col("Receive Points") - pl.col("Receive Won")).alias("Receive Lost"),
        )
        .join(norm_players, on="player_sk", how="inner")
        .select(
            "player_sk",
            "Player",
            "Organization",
            "Gender",
            "Style",
            "Grip",
            "Hand",
            "Matches",
            "Points Played",
            "Points Won",
            "Points Lost",
            "Serve Points",
            "Serve Won",
            "Serve Lost",
            "Receive Points",
            "Receive Won",
            "Receive Lost",
        )
        .sort(["Matches", "Points Played", "player_sk"], descending=[True, True, False])
    )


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
            exported_frames: dict[str, pl.DataFrame] = {}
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
                exported_frames[item.filename] = df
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

            commentary_rows = conn.execute(COMMENTARY_EVENTS_SQL).fetchall()
            if not commentary_rows:
                raise RuntimeError(
                    f"Export query for {SERVE_RECEIVE_FILENAME} returned 0 rows; "
                    "aborting export"
                )
            commentary_events = pl.DataFrame(
                commentary_rows,
                schema=COMMENTARY_EVENT_SCHEMA,
            )
            sr_df = build_player_serve_receive_stats(
                commentary_events,
                exported_frames["dim_players.parquet"],
            )
            if sr_df.is_empty() or sr_df.width == 0:
                raise RuntimeError(
                    f"Export aggregation for {SERVE_RECEIVE_FILENAME} produced an "
                    "empty frame; aborting export"
                )
            sr_staged_path = staging_dir / SERVE_RECEIVE_FILENAME
            sr_df.write_parquet(sr_staged_path, compression="zstd")
            staged_files.append(sr_staged_path)
            counts[SERVE_RECEIVE_FILENAME] = sr_df.height
            logger.info(
                "app_snapshot_exported",
                extra={
                    "snapshot_filename": SERVE_RECEIVE_FILENAME,
                    "rows": sr_df.height,
                    "size_kb": round(sr_staged_path.stat().st_size / 1024, 1),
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
