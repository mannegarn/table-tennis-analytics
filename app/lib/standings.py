"""Every rating and win rate of a player, and the place on the list of each.

For the panel "Ratings and ranks" on the player page of the web demo. The places are
the ones a visitor sees on the lists: the Ratings page for the match-rating, and the
page "Best against" for all others. So they are counted over the same players.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

import polars as pl

from .glicko import build_glicko_leaderboard
from .other_ranks import usual_board

GENDERS: tuple[Literal["men", "women"], ...] = ("men", "women")

# That list starts without the players of the group itself, so its places do too.
# The same choice as usualOwn() in web/src/pages/best/lists.ts.
HIDES_OWN_GROUP = frozenset({"chinese"})

Standing = dict[str, Any]


def _places(rows: Iterable[tuple[int, float, int]]) -> dict[int, int]:
    """``(player, value, played)`` to a place per player, the highest value first.

    With the same value, more played is higher. After that the order stays as it is.
    """
    ordered = sorted(rows, key=lambda row: (-row[1], -row[2]))
    return {player: place for place, (player, _, _) in enumerate(ordered, start=1)}


def rating_standings(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    records: Mapping[int, tuple[int, int]],
) -> dict[int, Standing]:
    """For a rating over all matches: the match-rating, set-rating or points-rating.

    ``records`` is ``{player_sk: (won, lost)}``, in matches, sets or points. Everyone
    has a rating and a win rate. Only players on the usual list (enough matches, and
    one in the last year) have a place.
    """
    found: dict[int, Standing] = {}
    for gender in GENDERS:
        everyone = build_glicko_leaderboard(
            ratings, players, gender=gender, min_matches=1
        )
        for row in everyone.iter_rows(named=True):
            player = int(row["player_sk"])
            won, lost = records.get(player, (0, 0))
            found[player] = {
                "rating": round(row["rating"]),
                "rd": round(row["rd"]),
                **({"rate": round(100 * won / (won + lost), 1)} if won + lost else {}),
            }
        board = [
            int(sk) for sk in usual_board(ratings, players, gender=gender)["player_sk"]
        ]
        rates = _places(
            (player, found[player]["rate"], sum(records[player]))
            for player in board
            if "rate" in found[player]
        )
        for place, player in enumerate(board, start=1):
            found[player] |= {"place": place, "of": len(board)}
            if player in rates:
                found[player]["rate_place"] = rates[player]
    return found


def list_standings(kind: str, rows: list[dict[str, Any]]) -> dict[int, Standing]:
    """For one list of the page "Best against", from its rows in best.json."""
    ranked = [
        row
        for row in rows
        if not (kind in HIDES_OWN_GROUP and row.get("own_group", False))
    ]
    strength = _places(
        (int(row["player"]), row["rating"], row["played"])
        for row in ranked
        if "rating" in row
    )
    rates = {int(row["player"]): place for place, row in enumerate(ranked, start=1)}
    found: dict[int, Standing] = {}
    for row in rows:
        player = int(row["player"])
        standing: Standing = {
            key: row[key] for key in ("rating", "rd", "change") if key in row
        }
        standing["rate"] = row["rate"]
        if player in rates:
            standing |= {"rate_place": rates[player], "of": len(ranked)}
        if player in strength:
            standing["place"] = strength[player]
        found[player] = standing
    return found
