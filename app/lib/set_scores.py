"""The points of every set of a match, such as "11-8 9-11 11-5 11-7".

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import polars as pl


def set_scores(matches: pl.DataFrame, games: pl.DataFrame) -> pl.DataFrame:
    """One row per match and player: ``sets``, with the points of that player first.

    A match is left out if its sets do not add up to its result, for example when
    one set is missing. Half a match would contradict the "3-1" next to it.
    """
    played = games.filter(pl.col("is_valid_game_score"))

    def side(own: int, other: int) -> pl.DataFrame:
        points = pl.format(
            "{}-{}", pl.col(f"p{own}_points"), pl.col(f"p{other}_points")
        )
        sets = played.group_by("match_sk").agg(
            points.sort_by("game_number").str.join(" ").alias("sets"),
            (pl.col("winner_side") == own).sum().alias("won"),
            (pl.col("winner_side") == other).sum().alias("lost"),
        )
        return (
            matches.join(sets, on="match_sk", how="inner")
            .filter(
                (pl.col("won") == pl.col(f"games_won_p{own}"))
                & (pl.col("lost") == pl.col(f"games_won_p{other}"))
            )
            .select(
                "match_sk",
                pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("player_sk"),
                "sets",
            )
        )

    return pl.concat([side(1, 2), side(2, 1)])
