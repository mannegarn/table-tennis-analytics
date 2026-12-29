"""Points won on the own serve and on the serve of the opponent, for the web demo.

The counts come from the same table as the Streamlit page Service Win Rate
(``serve_receive.py``). Only matches with a point-by-point record count: WTT, the
Bundesliga (men) and the T.League.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from typing import Literal

import polars as pl

from .best_against import active_players

ServeKind = Literal["serve", "receive"]
SERVE_KINDS: tuple[ServeKind, ...] = ("serve", "receive")

# Fewest points on serve (or when receiving) for a place on a list: about 30 matches.
# With 500 the lists have names on top that rest on 20 matches.
MIN_LIST_POINTS = 1000
# Fewest points of each for the panel on the player page: about 10 matches.
MIN_PLAYER_POINTS = 300

GENDER_OF = {"Men": "men", "Women": "women"}


def serve_points(stats: pl.DataFrame) -> pl.DataFrame:
    """One row per player: matches, and points won and played for both kinds.

    The table has a row per player and source, so the sources are added up. A player
    whose gender is not known ("Unknown") is on neither list.
    """
    return (
        stats.with_columns(
            pl.col("Gender")
            .replace_strict(GENDER_OF, default=None)
            .alias("gender_category")
        )
        .drop_nulls("gender_category")
        .group_by("gender_category", pl.col("player_sk").cast(pl.Int64))
        .agg(
            pl.col("Matches").sum().alias("matches"),
            pl.col("Serve Won").sum().alias("serve_won"),
            pl.col("Serve Points").sum().alias("serve_played"),
            pl.col("Receive Won").sum().alias("receive_won"),
            pl.col("Receive Points").sum().alias("receive_played"),
        )
        .sort("gender_category", "player_sk")
    )


def average_serve_rate(points: pl.DataFrame, gender: str) -> float:
    """Percent of all points won by the player who serves."""
    own = points.filter(pl.col("gender_category") == gender)
    won, played = (int(own[name].sum()) for name in ("serve_won", "serve_played"))
    return round(100.0 * won / played, 1)


def qualified_servers(
    points: pl.DataFrame,
    ratings: pl.DataFrame,
    *,
    min_points: int = MIN_LIST_POINTS,
) -> pl.DataFrame:
    """Active players with enough points of a kind, the best rate first.

    The columns are those of ``qualified_players`` in ``best_against.py``, so the
    page can show both in the same way. The rate to compare with is the other kind:
    receiving for the list of servers, and the other way round.
    """
    active = active_players(ratings)
    tables: list[pl.DataFrame] = []
    for kind, other in (("serve", "receive"), ("receive", "serve")):

        def rate(name: str) -> pl.Expr:
            return (100.0 * pl.col(f"{name}_won") / pl.col(f"{name}_played")).round(1)

        tables.append(
            points.filter(
                (pl.col(f"{kind}_played") >= min_points)
                & (pl.col(f"{other}_played") > 0)
            )
            .join(active, on=["gender_category", "player_sk"], how="semi")
            .select(
                "gender_category",
                pl.lit(kind).alias("kind"),
                "player_sk",
                pl.col(f"{kind}_played").alias("vs_matches"),
                pl.col(f"{kind}_won").alias("vs_wins"),
                rate(kind).alias("vs_win_pct"),
                pl.col(f"{other}_played").alias("baseline_matches"),
                rate(other).alias("baseline_win_pct"),
                pl.lit(False).alias("is_same_group"),
            )
            .sort(
                "gender_category",
                "vs_win_pct",
                "vs_matches",
                "player_sk",
                descending=[False, True, True, False],
            )
        )
    return pl.concat(tables)
