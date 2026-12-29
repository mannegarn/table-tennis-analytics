"""A rating the site already has, plus a learned change for one kind of match or point.

A rating treats every match alike. To see who is better or worse against left-handers
or on their own serve, this starts from that rating and learns one number per player
and kind: the change. Doing better than expected moves it up, doing worse moves it
down, and with little to go on it stays close to zero.

Used for one kind of opponent (``matchup_ratings.py``, from the normal rating) and for
serving and receiving (``serve_ratings.py``, from the rating by points).

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import polars as pl

from .glicko import GLICKO2_SCALE
from .other_ranks import usual_board


@dataclass(frozen=True, slots=True)
class Change:
    """Rating points above or below the other rating, and how unsure that is."""

    points: float
    unsure: float


def _pull(*rds: float) -> float:
    """g() of Glicko-2, per rating point: unsure ratings say less about a result."""
    phi_squared = sum((rd / GLICKO2_SCALE) ** 2 for rd in rds)
    return 1.0 / math.sqrt(1.0 + 3.0 * phi_squared / math.pi**2) / GLICKO2_SCALE


def after_match(
    change: Change,
    *,
    rating: float,
    rd: float,
    opponent_rating: float,
    opponent_rd: float,
    score: float,
    weight: float = 1.0,
) -> Change:
    """The change after one more match. The ratings are those before that match.

    This is the update step of Glicko-2 for one match, but for the change only: both
    ratings are taken as they are. ``score`` is 1 for a win and 0 for a loss, or the
    share of points won. Then ``weight`` is the number of points.
    """
    pull = _pull(rd, opponent_rd)
    gap = rating + change.points - opponent_rating
    chance = 1.0 / (1.0 + math.exp(-pull * gap))
    variance = 1.0 / (
        1.0 / change.unsure**2 + weight * pull**2 * chance * (1.0 - chance)
    )
    return Change(
        points=change.points + variance * weight * pull * (score - chance),
        unsure=math.sqrt(variance),
    )


def adjusted_ratings[Kind: str](
    changes: Mapping[tuple[str, Kind, int], Change],
    ratings: pl.DataFrame,
    players: pl.DataFrame,
) -> pl.DataFrame:
    """One row per kind and player: today's rating plus the change.

    ``changes`` are by gender, kind and player. Only players on the usual list of
    ``ratings`` get a row. ``change`` is in whole points, so that it is exactly the gap
    between the two ratings the site shows. ``change_rd`` is how unsure the change is.
    """
    genders: tuple[Literal["men", "women"], ...] = ("men", "women")
    usual: dict[tuple[str, int], float] = {
        (gender, int(sk)): float(rating)
        for gender in genders
        for sk, rating in usual_board(ratings, players, gender=gender)
        .select("player_sk", "rating")
        .iter_rows()
    }
    found: list[tuple[str, str, int, int, int, int]] = []
    for (gender, kind, sk), change in changes.items():
        before = usual.get((gender, sk))
        if before is None:
            continue
        rating = round(before + change.points)
        found.append(
            (gender, kind, sk, rating, rating - round(before), round(change.unsure))
        )
    return pl.DataFrame(
        found,
        schema={
            "gender_category": pl.String,
            "kind": pl.String,
            "player_sk": pl.Int64,
            "rating": pl.Int64,
            "change": pl.Int64,
            "change_rd": pl.Int64,
        },
        orient="row",
    )
