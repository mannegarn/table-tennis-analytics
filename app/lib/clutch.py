"""How often players win when it matters: finals, deciding games and games at deuce.

Each one is compared with the player's other matches or games of the same sort, so
the two never overlap (as in ``win_rates_against.py``).

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from typing import Literal

import polars as pl

ClutchKind = Literal["finals", "deciders", "deuce"]
# finals: the final of a singles event. Compared with its earlier rounds and groups.
# deciders: matches that went to the last possible game (the fifth, or the seventh).
#   Compared with matches that were over before it.
# deuce: games that reached 10-10. Compared with games that did not.
CLUTCH_KINDS: tuple[ClutchKind, ...] = ("finals", "deciders", "deuce")

DEUCE_POINTS = 10

# Win chances before the match, grouped in steps of 5 points (``clutch_expected``).
CHANCE_BANDS = 20


def _sides(rows: pl.DataFrame) -> pl.DataFrame:
    """One row per player from rows with p1, p2, winner_side and ``is_clutch``."""
    return pl.concat(
        [
            rows.select(
                "match_sk",
                "gender_category",
                pl.col(f"p{side}_player_sk").cast(pl.Int64).alias("player_sk"),
                "is_clutch",
                (pl.col("winner_side") == side).alias("won"),
            )
            for side in (1, 2)
        ]
    )


def counted_matches(matches: pl.DataFrame) -> pl.DataFrame:
    """Rated matches that were played to the end and have a winner."""
    return matches.filter(
        pl.col("is_rating_eligible").fill_null(False)
        & pl.col("has_result").fill_null(False)
        & ~pl.col("is_default_result").fill_null(True)
        & (pl.col("result_type") == "played")
        & pl.col("winner_side").is_in([1, 2])
        & pl.col("p1_player_sk").is_not_null()
        & pl.col("p2_player_sk").is_not_null()
    )


def _clutch_rows(
    matches: pl.DataFrame, games: pl.DataFrame
) -> dict[ClutchKind, pl.DataFrame]:
    """The matches or games that count for each kind, with ``is_clutch``."""
    valid = counted_matches(matches)
    most = pl.max_horizontal("games_won_p1", "games_won_p2")
    least = pl.min_horizontal("games_won_p1", "games_won_p2")
    # Fixed-game formats (MLTT and WTT Mixed Team World Cup fixed_3_games,
    # World Cup fixed_4_games, ETTU Women club fixed_3_games) play all scheduled
    # games even after 2-0, so a 2-1 score is not a best-of deciding game.
    decider_eligible = most.is_not_null() & least.is_not_null()
    if "match_format" in valid.columns:
        decider_eligible = decider_eligible & ~pl.col("match_format").fill_null(
            ""
        ).str.starts_with("fixed_")
    who = ("match_sk", "gender_category", "p1_player_sk", "p2_player_sk")
    return {
        "finals": valid.filter(~pl.col("is_team_rubber").fill_null(False)).with_columns(
            (pl.col("round_code") == "F").fill_null(False).alias("is_clutch")
        ),
        # One game apart at the end of a best-of match: the last game decided it
        # (3-2, 4-3 or best-of-3 2-1).
        "deciders": valid.filter(decider_eligible).with_columns(
            ((most - least == 1) & (least > 0)).alias("is_clutch")
        ),
        "deuce": games.filter(
            pl.col("is_valid_game_score") & pl.col("winner_side").is_in([1, 2])
        )
        .select(
            "match_sk",
            "winner_side",
            (pl.min_horizontal("p1_points", "p2_points") >= DEUCE_POINTS).alias(
                "is_clutch"
            ),
        )
        .join(valid.select(who), on="match_sk", how="inner"),
    }


def clutch_records(matches: pl.DataFrame, games: pl.DataFrame) -> pl.DataFrame:
    """One row per player and kind, for each kind the player has played.

    ``played`` and ``won`` count matches for finals and deciders, and games for deuce.
    ``other_played`` and ``other_won`` are what to compare them with. Only rated
    matches that were played to the end and have a winner count.
    """
    rows = _clutch_rows(matches, games)
    clutch = pl.col("is_clutch")
    return (
        pl.concat(
            _sides(rows[kind]).with_columns(pl.lit(kind).alias("kind"))
            for kind in CLUTCH_KINDS
        )
        .group_by("gender_category", "player_sk", "kind")
        .agg(
            clutch.sum().cast(pl.Int64).alias("played"),
            (clutch & pl.col("won")).sum().cast(pl.Int64).alias("won"),
            (~clutch).sum().cast(pl.Int64).alias("other_played"),
            (~clutch & pl.col("won")).sum().cast(pl.Int64).alias("other_won"),
        )
        .filter(pl.col("played") > 0)
        .sort("gender_category", "kind", "player_sk")
    )


def clutch_matches(matches: pl.DataFrame, games: pl.DataFrame) -> pl.DataFrame:
    """The matches behind ``clutch_records``: one row per match, player and kind.

    ``played`` and ``won`` are the games at deuce in that match, or 1 and 0 or 1 for a
    final and a decider.
    """
    return pl.concat(
        _sides(rows)
        .filter("is_clutch")
        .group_by("match_sk", "player_sk")
        .agg(
            pl.len().cast(pl.Int64).alias("played"),
            pl.col("won").sum().cast(pl.Int64).alias("won"),
        )
        .with_columns(pl.lit(kind).alias("kind"))
        for kind, rows in _clutch_rows(matches, games).items()
    )


def clutch_expected(
    matches: pl.DataFrame, games: pl.DataFrame, ratings: pl.DataFrame
) -> pl.DataFrame:
    """``expected``: how many of ``played`` an average player would win.

    Other matches are no fair comparison. A last game or deuce mostly comes up when
    the two are level that day, so strong players win fewer of those and weak players
    more. This looks at the win chance the ratings gave before each match instead.

    For a final that chance is the expected result. For deciders and deuce it is the
    share won by everyone who had about the same chance: a 75% favourite wins only
    about 60% of the deciders.
    """
    chance = pl.col("chance")
    kinds = []
    for kind, rows in _clutch_rows(matches, games).items():
        clutch = rows.filter("is_clutch").join(
            ratings.select("match_sk", "p1_expected_win_prob"), on="match_sk"
        )
        p1_chance = pl.col("p1_expected_win_prob")
        sides = pl.concat(
            [
                clutch.select(
                    "gender_category",
                    pl.col(f"p{side}_player_sk").cast(pl.Int64).alias("player_sk"),
                    (p1_chance if side == 1 else 1 - p1_chance).alias("chance"),
                    (pl.col("winner_side") == side).alias("won"),
                )
                for side in (1, 2)
            ]
        )
        band = (chance * CHANCE_BANDS).floor().clip(0, CHANCE_BANDS - 1)
        usual = chance if kind == "finals" else pl.col("won").mean().over(band)
        kinds.append(
            sides.with_columns(usual.alias("expected"), pl.lit(kind).alias("kind"))
        )
    return (
        pl.concat(kinds)
        .group_by("gender_category", "player_sk", "kind")
        .agg(pl.col("expected").sum())
        .sort("gender_category", "kind", "player_sk")
    )
