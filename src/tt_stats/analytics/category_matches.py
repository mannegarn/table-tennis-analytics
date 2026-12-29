"""Which matches count for each category of ``analytics.fct_category_glicko_ratings``.

This module says what is counted, and ``glicko2.py`` turns it into ratings. Finals,
deciding games and deuce follow the rules of ``app/lib/clutch.py``, and serve and
receive those of the serve and receive export, so a rating and the win rate beside it
are about the same matches. ``test_category_matches_follow_the_site`` compares them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal, Protocol, get_args

if TYPE_CHECKING:
    from psycopg import Connection

RatingCategory = Literal["serve_receive", "finals", "deciders", "deuce"]
RATING_CATEGORIES: tuple[RatingCategory, ...] = get_args(RatingCategory)

# One row per match and category. serve_receive has one for each player's serve, with
# the server as p1. Order and dates come from the main rating (``category_inputs``).
FETCH_CATEGORY_RESULTS_SQL = """
WITH counted AS (
    SELECT
        match_sk,
        is_team_rubber,
        round_code,
        match_format,
        p1_player_sk,
        p2_player_sk,
        games_won_p1,
        games_won_p2,
        (winner_side = 1)::integer AS won_p1,
        (winner_side = 2)::integer AS won_p2
    FROM marts.fct_senior_singles_matches
    WHERE
        is_rating_eligible
        AND has_result
        AND NOT is_default_result
        AND result_type = 'played'
        AND winner_side IN (1, 2)
        AND p1_player_sk IS NOT NULL
        AND p2_player_sk IS NOT NULL
)
SELECT
    'finals' AS category,
    match_sk,
    p1_player_sk,
    p2_player_sk,
    won_p1,
    won_p2
FROM counted
WHERE round_code = 'F' AND NOT COALESCE(is_team_rubber, FALSE)
UNION ALL
-- One game apart in a best-of match. Fixed formats play every game, also after 2-0.
SELECT
    'deciders' AS category,
    match_sk,
    p1_player_sk,
    p2_player_sk,
    won_p1,
    won_p2
FROM counted
WHERE
    ABS(games_won_p1 - games_won_p2) = 1
    AND LEAST(games_won_p1, games_won_p2) > 0
    AND COALESCE(match_format, '') NOT LIKE 'fixed_%'
UNION ALL
SELECT
    'deuce' AS category,
    c.match_sk,
    c.p1_player_sk,
    c.p2_player_sk,
    COUNT(*) FILTER (WHERE g.winner_side = 1)::integer AS won_p1,
    COUNT(*) FILTER (WHERE g.winner_side = 2)::integer AS won_p2
FROM counted AS c
INNER JOIN marts.fct_senior_singles_games AS g
    ON c.match_sk = g.match_sk
WHERE
    g.is_valid_game_score
    AND g.winner_side IN (1, 2)
    AND LEAST(g.p1_points, g.p2_points) >= 10
GROUP BY
    c.match_sk,
    c.p1_player_sk,
    c.p2_player_sk
UNION ALL
SELECT
    'serve_receive' AS category,
    match_sk,
    player_sk AS p1_player_sk,
    opponent_player_sk AS p2_player_sk,
    serve_won AS won_p1,
    serve_lost AS won_p2
FROM marts.fct_player_match_point_stats
WHERE is_rating_eligible AND serve_won + serve_lost > 0
"""


@dataclass(frozen=True, slots=True)
class CategoryMatchInput:
    """What both players won in one match, for one category."""

    category: RatingCategory
    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    p1_player_sk: int
    p2_player_sk: int
    won_p1: int
    won_p2: int


class _OrderedMatch(Protocol):
    @property
    def match_sk(self) -> int: ...
    @property
    def event_sk(self) -> int: ...
    @property
    def gender_category(self) -> str: ...
    @property
    def rating_date(self) -> date | None: ...


def category_inputs(
    results: Iterable[Mapping[str, Any]], matches: Iterable[_OrderedMatch]
) -> dict[RatingCategory, list[CategoryMatchInput]]:
    """Put the results of each category in the order of the main rating.

    ``matches`` are the rated matches in that order. A result without one is left out.
    """
    order = {match.match_sk: (place, match) for place, match in enumerate(matches)}
    found: dict[RatingCategory, list[tuple[int, CategoryMatchInput]]] = {
        category: [] for category in RATING_CATEGORIES
    }
    for row in results:
        rated = order.get(int(row["match_sk"]))
        if rated is None:
            continue
        place, match = rated
        category: RatingCategory = row["category"]
        found[category].append(
            (
                place,
                CategoryMatchInput(
                    category=category,
                    match_sk=match.match_sk,
                    event_sk=match.event_sk,
                    gender_category=match.gender_category,
                    rating_date=match.rating_date,
                    p1_player_sk=int(row["p1_player_sk"]),
                    p2_player_sk=int(row["p2_player_sk"]),
                    won_p1=int(row["won_p1"]),
                    won_p2=int(row["won_p2"]),
                ),
            )
        )
    return {
        # The player as second key, so two rows of one match always come in one order.
        category: [
            item
            for _, item in sorted(rows, key=lambda row: (row[0], row[1].p1_player_sk))
        ]
        for category, rows in found.items()
    }


def fetch_category_matches(
    conn: Connection[Any], matches: Iterable[_OrderedMatch]
) -> dict[RatingCategory, list[CategoryMatchInput]]:
    """Load the results of every category, in the order of the main rating."""
    return category_inputs(conn.execute(FETCH_CATEGORY_RESULTS_SQL).fetchall(), matches)
