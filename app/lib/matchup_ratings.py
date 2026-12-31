"""How well a player has done in one kind of match: against left-handers, defenders or
Chinese players, or in finals. For the tab "Strongest" of the web page "Best against".

A win rate does not know how strong the opponents were. This does: it is the rating at
which the player's win chances in exactly these matches add up to the matches they won.
Chess calls it a performance rating.

It looks back. All matches count the same, old or new, so it does not say who would win
today. For that there is the match-rating. ADR 0040 has the reasons.

Not for deciding sets and deuce: a match only gets that far when it is close, so the
strongest players win fewer of those than their win chances say, and would look weak.
Their ratings are in ``strongest.py``.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import polars as pl

from .best_against import LISTED_GROUPS, BestKind, match_kinds
from .clutch import counted_matches
from .glicko import GLICKO2_SCALE

# The lists with this rating.
PERFORMANCE_KINDS: tuple[BestKind, ...] = (*LISTED_GROUPS, "finals")

# Far outside every rating of the site, so the answer is always between them.
LOWEST, HIGHEST = 0.0, 4000.0
# Halving that range this often leaves less than a thousandth of a point.
STEPS = 24


@dataclass(frozen=True, slots=True)
class Opponent:
    """The rating of an opponent before the match, and how uncertain it was."""

    rating: float
    rd: float


def _pull(rd: float) -> float:
    """g() of Glicko-2, per rating point: an uncertain opponent says less."""
    phi = rd / GLICKO2_SCALE
    return 1.0 / math.sqrt(1.0 + 3.0 * phi**2 / math.pi**2) / GLICKO2_SCALE


def performance(opponents: Sequence[Opponent], won: int) -> tuple[float, float]:
    """The rating that fits ``won`` wins against these opponents, and its ±.

    One win and one loss against their average are added. Without them a player who won
    every match would have no highest rating that fits.
    """
    average = sum(opponent.rating for opponent in opponents) / len(opponents)
    extra = Opponent(average, 0.0)
    faced = [(each.rating, _pull(each.rd)) for each in (*opponents, extra, extra)]

    def chances(rating: float) -> Iterable[tuple[float, float]]:
        for other, pull in faced:
            yield pull, 1.0 / (1.0 + math.exp(-pull * (rating - other)))

    def surplus(rating: float) -> float:
        """Expected wins minus wins. Below zero, the rating is too low."""
        return sum(chance for _, chance in chances(rating)) - (won + 1)

    low, high = LOWEST, HIGHEST
    for _ in range(STEPS):
        middle = (low + high) / 2
        if surplus(middle) < 0:
            low = middle
        else:
            high = middle
    rating = (low + high) / 2
    known = sum(pull**2 * chance * (1.0 - chance) for pull, chance in chances(rating))
    return rating, 1.0 / math.sqrt(known)


def matchup_ratings(
    qualified: pl.DataFrame,
    matches: pl.DataFrame,
    games: pl.DataFrame,
    players: pl.DataFrame,
    ratings: pl.DataFrame,
) -> pl.DataFrame:
    """One row per player on each list of ``PERFORMANCE_KINDS``.

    ``qualified`` are the rows of the lists of win rates. The rating counts the same
    matches as the win rate beside it.
    """
    rated = ratings.join(
        counted_matches(matches).select("match_sk", "winner_side"), on="match_sk"
    )
    sides = pl.concat(
        rated.select(
            "match_sk",
            "gender_category",
            pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("player_sk"),
            pl.col(f"p{other}_pre_rating").alias("opponent_rating"),
            pl.col(f"p{other}_pre_rd").alias("opponent_rd"),
            (pl.col("winner_side") == own).alias("won"),
        )
        for own, other in ((1, 2), (2, 1))
    )
    keys = ["gender_category", "kind", "player_sk"]
    faced = (
        sides.join(
            match_kinds(matches, games, players)
            .select("match_sk", "player_sk", pl.col("kinds").alias("kind"))
            .explode("kind")
            .filter(pl.col("kind").is_in(PERFORMANCE_KINDS)),
            on=["match_sk", "player_sk"],
        )
        .join(qualified.select(keys), on=keys, how="semi")
        .group_by(keys, maintain_order=True)
        .agg("opponent_rating", "opponent_rd", pl.col("won").sum())
    )
    found: list[tuple[str, str, int, float, float]] = []
    for row in faced.iter_rows(named=True):
        opponents = [
            Opponent(rating, rd)
            for rating, rd in zip(
                row["opponent_rating"], row["opponent_rd"], strict=True
            )
        ]
        found.append(
            (
                row["gender_category"],
                row["kind"],
                row["player_sk"],
                *performance(opponents, row["won"]),
            )
        )
    return pl.DataFrame(
        found,
        schema={
            "gender_category": pl.String,
            "kind": pl.String,
            "player_sk": pl.Int64,
            "rating": pl.Float64,
            "rd": pl.Float64,
        },
        orient="row",
    )
