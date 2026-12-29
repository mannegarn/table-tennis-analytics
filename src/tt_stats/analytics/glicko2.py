"""Glicko-2 rating engine for senior singles matches.

Rates matches, table types, sets, points, and the categories of ``category_matches.py``.

Reads rating-eligible matches from ``marts.fct_senior_singles_matches`` in
chronological order, computes pre- and post-match Glicko-2 ratings (rating, RD,
volatility, and pre-match expected win probability), and atomically populates
all five ``analytics.fct_*glicko*_ratings`` tables plus
``analytics.glicko_run_metadata``.

Run via:
    make glicko-run
or:
    uv run tt-glicko-build
"""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from typing import TYPE_CHECKING, Any, Literal, LiteralString, Protocol, cast

from psycopg.sql import SQL

from tt_stats.analytics.category_matches import (
    CategoryMatchInput,
    RatingCategory,
    fetch_category_matches,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger

if TYPE_CHECKING:
    from psycopg import Connection, Cursor

logger = get_logger(__name__)

GLICKO2_SCALE = 173.7178
CONVERGENCE_TOL = 1e-6
MAX_ILLINOIS_ITERS = 100
COMPARED_TABLE_GROUPS: tuple[str, ...] = ("Asian", "European")

UpdateMode = Literal["match", "event", "week"]

FETCH_MATCHES_SQL = """
WITH base AS (
    SELECT
        m.match_sk,
        m.event_sk,
        m.gender_category,
        m.is_team_rubber,
        m.round_stage,
        m.round_order,
        m.parent_document_code,
        m.rubber_number,
        COALESCE(
            (m.start_date_utc AT TIME ZONE 'UTC')::date,
            m.start_date_local::date,
            e.start_date
        ) AS rating_date,
        COALESCE(
            m.start_date_utc,
            m.start_date_local AT TIME ZONE 'UTC',
            e.start_date::timestamp AT TIME ZONE 'UTC'
        ) AS sort_ts,
        m.p1_player_sk,
        m.p2_player_sk,
        m.winner_side
    FROM marts.fct_senior_singles_matches AS m
    LEFT JOIN marts.dim_events AS e
        ON m.event_sk = e.event_sk
    WHERE
        m.is_rating_eligible
        AND m.has_result
        AND m.p1_player_sk IS NOT NULL
        AND m.p2_player_sk IS NOT NULL
),
with_bracket AS (
    SELECT
        b.*,
        MIN(b.sort_ts) OVER (
            PARTITION BY
                b.event_sk,
                b.rating_date,
                b.gender_category,
                b.is_team_rubber,
                b.round_stage
        ) AS bracket_start_ts
    FROM base AS b
)
SELECT
    match_sk,
    event_sk,
    gender_category,
    rating_date,
    p1_player_sk,
    p2_player_sk,
    winner_side
FROM with_bracket
ORDER BY
    rating_date ASC NULLS LAST,
    event_sk ASC,
    bracket_start_ts ASC NULLS LAST,
    is_team_rubber ASC,
    round_stage ASC NULLS LAST,
    round_order ASC NULLS LAST,
    sort_ts ASC NULLS LAST,
    parent_document_code ASC NULLS LAST,
    COALESCE(rubber_number, 0) ASC,
    match_sk ASC
"""

FETCH_TABLE_TYPE_MATCHES_SQL = """
WITH base AS (
    SELECT
        m.match_sk,
        m.event_sk,
        m.gender_category,
        m.is_team_rubber,
        m.round_stage,
        m.round_order,
        m.parent_document_code,
        m.rubber_number,
        tb.table_group,
        COALESCE(
            (m.start_date_utc AT TIME ZONE 'UTC')::date,
            m.start_date_local::date,
            e.start_date
        ) AS rating_date,
        COALESCE(
            m.start_date_utc,
            m.start_date_local AT TIME ZONE 'UTC',
            e.start_date::timestamp AT TIME ZONE 'UTC'
        ) AS sort_ts,
        m.p1_player_sk,
        m.p2_player_sk,
        m.winner_side
    FROM marts.fct_senior_singles_matches AS m
    INNER JOIN marts.dim_events AS e
        ON m.event_sk = e.event_sk
    INNER JOIN analytics.dim_table_brands AS tb
        ON e.table_sponsor = tb.table_sponsor
    WHERE
        m.is_rating_eligible
        AND m.has_result
        AND m.p1_player_sk IS NOT NULL
        AND m.p2_player_sk IS NOT NULL
        AND tb.table_group IN ('Asian', 'European')
),
with_bracket AS (
    SELECT
        b.*,
        MIN(b.sort_ts) OVER (
            PARTITION BY
                b.event_sk,
                b.rating_date,
                b.gender_category,
                b.is_team_rubber,
                b.round_stage
        ) AS bracket_start_ts
    FROM base AS b
)
SELECT
    match_sk,
    event_sk,
    gender_category,
    table_group,
    rating_date,
    p1_player_sk,
    p2_player_sk,
    winner_side
FROM with_bracket
ORDER BY
    rating_date ASC NULLS LAST,
    event_sk ASC,
    bracket_start_ts ASC NULLS LAST,
    is_team_rubber ASC,
    round_stage ASC NULLS LAST,
    round_order ASC NULLS LAST,
    sort_ts ASC NULLS LAST,
    parent_document_code ASC NULLS LAST,
    COALESCE(rubber_number, 0) ASC,
    match_sk ASC
"""

FETCH_SET_MATCHES_SQL = """
WITH base AS (
    SELECT
        m.match_sk,
        m.event_sk,
        m.gender_category,
        m.is_team_rubber,
        m.round_stage,
        m.round_order,
        m.parent_document_code,
        m.rubber_number,
        COALESCE(
            (m.start_date_utc AT TIME ZONE 'UTC')::date,
            m.start_date_local::date,
            e.start_date
        ) AS rating_date,
        COALESCE(
            m.start_date_utc,
            m.start_date_local AT TIME ZONE 'UTC',
            e.start_date::timestamp AT TIME ZONE 'UTC'
        ) AS sort_ts,
        m.p1_player_sk,
        m.p2_player_sk,
        m.games_won_p1,
        m.games_won_p2
    FROM marts.fct_senior_singles_matches AS m
    LEFT JOIN marts.dim_events AS e
        ON m.event_sk = e.event_sk
    WHERE
        m.is_rating_eligible
        AND m.has_result
        AND m.p1_player_sk IS NOT NULL
        AND m.p2_player_sk IS NOT NULL
        AND m.games_won_p1 IS NOT NULL
        AND m.games_won_p2 IS NOT NULL
        AND (m.games_won_p1 + m.games_won_p2) > 0
),
with_bracket AS (
    SELECT
        b.*,
        MIN(b.sort_ts) OVER (
            PARTITION BY
                b.event_sk,
                b.rating_date,
                b.gender_category,
                b.is_team_rubber,
                b.round_stage
        ) AS bracket_start_ts
    FROM base AS b
)
SELECT
    match_sk,
    event_sk,
    gender_category,
    rating_date,
    p1_player_sk,
    p2_player_sk,
    games_won_p1,
    games_won_p2
FROM with_bracket
ORDER BY
    rating_date ASC NULLS LAST,
    event_sk ASC,
    bracket_start_ts ASC NULLS LAST,
    is_team_rubber ASC,
    round_stage ASC NULLS LAST,
    round_order ASC NULLS LAST,
    sort_ts ASC NULLS LAST,
    parent_document_code ASC NULLS LAST,
    COALESCE(rubber_number, 0) ASC,
    match_sk ASC
"""

FETCH_POINT_MATCHES_SQL = """
WITH base AS (
    SELECT
        m.match_sk,
        m.event_sk,
        m.gender_category,
        m.is_team_rubber,
        m.round_stage,
        m.round_order,
        m.parent_document_code,
        m.rubber_number,
        COALESCE(
            (m.start_date_utc AT TIME ZONE 'UTC')::date,
            m.start_date_local::date,
            e.start_date
        ) AS rating_date,
        COALESCE(
            m.start_date_utc,
            m.start_date_local AT TIME ZONE 'UTC',
            e.start_date::timestamp AT TIME ZONE 'UTC'
        ) AS sort_ts,
        m.p1_player_sk,
        m.p2_player_sk,
        m.points_won_p1,
        m.points_won_p2
    FROM marts.fct_senior_singles_matches AS m
    LEFT JOIN marts.dim_events AS e
        ON m.event_sk = e.event_sk
    WHERE
        m.is_rating_eligible
        AND m.has_result
        AND m.p1_player_sk IS NOT NULL
        AND m.p2_player_sk IS NOT NULL
        AND m.points_won_p1 IS NOT NULL
        AND m.points_won_p2 IS NOT NULL
        AND (m.points_won_p1 + m.points_won_p2) > 0
),
with_bracket AS (
    SELECT
        b.*,
        MIN(b.sort_ts) OVER (
            PARTITION BY
                b.event_sk,
                b.rating_date,
                b.gender_category,
                b.is_team_rubber,
                b.round_stage
        ) AS bracket_start_ts
    FROM base AS b
)
SELECT
    match_sk,
    event_sk,
    gender_category,
    rating_date,
    p1_player_sk,
    p2_player_sk,
    points_won_p1,
    points_won_p2
FROM with_bracket
ORDER BY
    rating_date ASC NULLS LAST,
    event_sk ASC,
    bracket_start_ts ASC NULLS LAST,
    is_team_rubber ASC,
    round_stage ASC NULLS LAST,
    round_order ASC NULLS LAST,
    sort_ts ASC NULLS LAST,
    parent_document_code ASC NULLS LAST,
    COALESCE(rubber_number, 0) ASC,
    match_sk ASC
"""

_RATING_VALUE_COLUMNS = (
    "p1_pre_rating, p1_pre_rd, p1_pre_vol, "
    "p1_post_rating, p1_post_rd, p1_post_vol, "
    "p2_pre_rating, p2_pre_rd, p2_pre_vol, "
    "p2_post_rating, p2_post_rd, p2_post_vol, "
    "p1_expected_win_prob, p1_actual_score"
)

COPY_MATCH_RATINGS_SQL = (
    "COPY analytics.fct_glicko_match_ratings ("
    "match_sk, event_sk, gender_category, rating_date, rating_seq, "
    f"p1_player_sk, p2_player_sk, {_RATING_VALUE_COLUMNS}) FROM STDIN"
)

COPY_TABLE_TYPE_MATCH_RATINGS_SQL = (
    "COPY analytics.fct_table_type_glicko_match_ratings ("
    "match_sk, event_sk, gender_category, table_group, rating_date, rating_seq, "
    f"p1_player_sk, p2_player_sk, {_RATING_VALUE_COLUMNS}) FROM STDIN"
)

COPY_SET_RATINGS_SQL = (
    "COPY analytics.fct_glicko_set_ratings ("
    "match_sk, event_sk, gender_category, rating_date, rating_seq, "
    "p1_player_sk, p2_player_sk, "
    f"games_won_p1, games_won_p2, {_RATING_VALUE_COLUMNS}) FROM STDIN"
)

COPY_POINT_RATINGS_SQL = (
    "COPY analytics.fct_glicko_point_ratings ("
    "match_sk, event_sk, gender_category, rating_date, rating_seq, "
    "p1_player_sk, p2_player_sk, "
    f"points_won_p1, points_won_p2, {_RATING_VALUE_COLUMNS}) FROM STDIN"
)

COPY_CATEGORY_RATINGS_SQL = (
    "COPY analytics.fct_category_glicko_ratings ("
    "category, match_sk, event_sk, gender_category, rating_date, rating_seq, "
    "p1_player_sk, p2_player_sk, "
    f"won_p1, won_p2, {_RATING_VALUE_COLUMNS}) FROM STDIN"
)

INSERT_METADATA_SQL = """
INSERT INTO analytics.glicko_run_metadata (
    matches_rated,
    players_rated,
    config
)
VALUES (%s, %s, %s::jsonb)
"""


@dataclass(frozen=True, slots=True)
class Glicko2Config:
    """Configurable parameters for the Glicko-2 rating engine.

    ``rd_decay_days`` defaults to ``None`` on direct dataclass construction;
    ``from_settings()`` defaults it to ``30.0`` via ``GLICKO_RD_DECAY_DAYS``.
    """

    initial_rating: float = 1500.0
    initial_rd: float = 350.0
    initial_vol: float = 0.06
    tau: float = 0.5
    rd_decay_days: float | None = None
    update_mode: UpdateMode = "match"
    separate_gender_pools: bool = True

    def __post_init__(self) -> None:
        if self.initial_rd <= 0:
            raise ValueError("initial_rd must be positive")
        if self.initial_vol <= 0:
            raise ValueError("initial_vol must be positive")
        if self.tau <= 0:
            raise ValueError("tau must be positive")
        if self.rd_decay_days is not None and self.rd_decay_days <= 0:
            raise ValueError("rd_decay_days must be positive or None")

    @classmethod
    def from_settings(cls, settings: Settings) -> Glicko2Config:
        """Build a Glicko2Config from application Settings."""
        return cls(
            initial_rating=settings.glicko_initial_rating,
            initial_rd=settings.glicko_initial_rd,
            initial_vol=settings.glicko_initial_vol,
            tau=settings.glicko_tau,
            rd_decay_days=settings.glicko_rd_decay_days,
            update_mode=settings.glicko_update_mode,
            separate_gender_pools=settings.glicko_separate_gender_pools,
        )


@dataclass(frozen=True, slots=True)
class PlayerState:
    """Current Glicko-2 state for one player in rating-scale units."""

    rating: float
    rd: float
    vol: float
    last_date: date | None = None


class _CopyableRow(Protocol):
    def as_tuple(self) -> tuple[object, ...]: ...


class _RatingValuesRow(Protocol):
    @property
    def p1_pre_rating(self) -> float: ...
    @property
    def p1_pre_rd(self) -> float: ...
    @property
    def p1_pre_vol(self) -> float: ...
    @property
    def p1_post_rating(self) -> float: ...
    @property
    def p1_post_rd(self) -> float: ...
    @property
    def p1_post_vol(self) -> float: ...
    @property
    def p2_pre_rating(self) -> float: ...
    @property
    def p2_pre_rd(self) -> float: ...
    @property
    def p2_pre_vol(self) -> float: ...
    @property
    def p2_post_rating(self) -> float: ...
    @property
    def p2_post_rd(self) -> float: ...
    @property
    def p2_post_vol(self) -> float: ...
    @property
    def p1_expected_win_prob(self) -> float: ...
    @property
    def p1_actual_score(self) -> float: ...


def _rating_tail_tuple(row: _RatingValuesRow) -> tuple[float, ...]:
    return (
        row.p1_pre_rating,
        row.p1_pre_rd,
        row.p1_pre_vol,
        row.p1_post_rating,
        row.p1_post_rd,
        row.p1_post_vol,
        row.p2_pre_rating,
        row.p2_pre_rd,
        row.p2_pre_vol,
        row.p2_post_rating,
        row.p2_post_rd,
        row.p2_post_vol,
        row.p1_expected_win_prob,
        row.p1_actual_score,
    )


def _rating_kwargs(
    p1_pre: PlayerState,
    p1_post: PlayerState,
    p2_pre: PlayerState,
    p2_post: PlayerState,
    win_prob: float,
    p1_score: float,
) -> dict[str, float]:
    return {
        "p1_pre_rating": p1_pre.rating,
        "p1_pre_rd": p1_pre.rd,
        "p1_pre_vol": p1_pre.vol,
        "p1_post_rating": p1_post.rating,
        "p1_post_rd": p1_post.rd,
        "p1_post_vol": p1_post.vol,
        "p2_pre_rating": p2_pre.rating,
        "p2_pre_rd": p2_pre.rd,
        "p2_pre_vol": p2_pre.vol,
        "p2_post_rating": p2_post.rating,
        "p2_post_rd": p2_post.rd,
        "p2_post_vol": p2_post.vol,
        "p1_expected_win_prob": win_prob,
        "p1_actual_score": p1_score,
    }


@dataclass(frozen=True, slots=True)
class MatchInput:
    """Minimal match record needed to replay Glicko-2 ratings."""

    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    p1_player_sk: int
    p2_player_sk: int
    winner_side: int | None


@dataclass(frozen=True, slots=True)
class MatchRatingRow:
    """Computed pre- and post-match Glicko-2 ratings for one match."""

    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    rating_seq: int
    p1_player_sk: int
    p2_player_sk: int
    p1_pre_rating: float
    p1_pre_rd: float
    p1_pre_vol: float
    p1_post_rating: float
    p1_post_rd: float
    p1_post_vol: float
    p2_pre_rating: float
    p2_pre_rd: float
    p2_pre_vol: float
    p2_post_rating: float
    p2_post_rd: float
    p2_post_vol: float
    p1_expected_win_prob: float
    p1_actual_score: float

    def as_tuple(self) -> tuple[object, ...]:
        """Return fields in COPY column order."""
        return (
            self.match_sk,
            self.event_sk,
            self.gender_category,
            self.rating_date,
            self.rating_seq,
            self.p1_player_sk,
            self.p2_player_sk,
            *_rating_tail_tuple(self),
        )


@dataclass(frozen=True, slots=True)
class TableTypeMatchInput:
    """Minimal match record with table-type group needed for pool ratings."""

    match_sk: int
    event_sk: int
    gender_category: str
    table_group: str
    rating_date: date | None
    p1_player_sk: int
    p2_player_sk: int
    winner_side: int | None


@dataclass(frozen=True, slots=True)
class TableTypeMatchRatingRow:
    """Computed pre- and post-match Glicko-2 ratings for one table-type pool."""

    match_sk: int
    event_sk: int
    gender_category: str
    table_group: str
    rating_date: date | None
    rating_seq: int
    p1_player_sk: int
    p2_player_sk: int
    p1_pre_rating: float
    p1_pre_rd: float
    p1_pre_vol: float
    p1_post_rating: float
    p1_post_rd: float
    p1_post_vol: float
    p2_pre_rating: float
    p2_pre_rd: float
    p2_pre_vol: float
    p2_post_rating: float
    p2_post_rd: float
    p2_post_vol: float
    p1_expected_win_prob: float
    p1_actual_score: float

    def as_tuple(self) -> tuple[object, ...]:
        """Return fields in COPY column order."""
        return (
            self.match_sk,
            self.event_sk,
            self.gender_category,
            self.table_group,
            self.rating_date,
            self.rating_seq,
            self.p1_player_sk,
            self.p2_player_sk,
            *_rating_tail_tuple(self),
        )


@dataclass(frozen=True, slots=True)
class SetMatchInput:
    """Minimal match record with set counts needed to replay fractional set ratings."""

    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    p1_player_sk: int
    p2_player_sk: int
    games_won_p1: int
    games_won_p2: int


@dataclass(frozen=True, slots=True)
class SetMatchRatingRow:
    """Computed pre- and post-match fractional set-share Glicko-2 ratings."""

    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    rating_seq: int
    p1_player_sk: int
    p2_player_sk: int
    games_won_p1: int
    games_won_p2: int
    p1_pre_rating: float
    p1_pre_rd: float
    p1_pre_vol: float
    p1_post_rating: float
    p1_post_rd: float
    p1_post_vol: float
    p2_pre_rating: float
    p2_pre_rd: float
    p2_pre_vol: float
    p2_post_rating: float
    p2_post_rd: float
    p2_post_vol: float
    p1_expected_win_prob: float
    p1_actual_score: float

    def as_tuple(self) -> tuple[object, ...]:
        """Return fields in COPY column order."""
        return (
            self.match_sk,
            self.event_sk,
            self.gender_category,
            self.rating_date,
            self.rating_seq,
            self.p1_player_sk,
            self.p2_player_sk,
            self.games_won_p1,
            self.games_won_p2,
            *_rating_tail_tuple(self),
        )


@dataclass(frozen=True, slots=True)
class PointMatchInput:
    """Minimal match record with point counts for fractional point ratings."""

    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    p1_player_sk: int
    p2_player_sk: int
    points_won_p1: int
    points_won_p2: int


@dataclass(frozen=True, slots=True)
class PointMatchRatingRow:
    """Computed pre- and post-match fractional point-share Glicko-2 ratings."""

    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    rating_seq: int
    p1_player_sk: int
    p2_player_sk: int
    points_won_p1: int
    points_won_p2: int
    p1_pre_rating: float
    p1_pre_rd: float
    p1_pre_vol: float
    p1_post_rating: float
    p1_post_rd: float
    p1_post_vol: float
    p2_pre_rating: float
    p2_pre_rd: float
    p2_pre_vol: float
    p2_post_rating: float
    p2_post_rd: float
    p2_post_vol: float
    p1_expected_win_prob: float
    p1_actual_score: float

    def as_tuple(self) -> tuple[object, ...]:
        """Return fields in COPY column order."""
        return (
            self.match_sk,
            self.event_sk,
            self.gender_category,
            self.rating_date,
            self.rating_seq,
            self.p1_player_sk,
            self.p2_player_sk,
            self.points_won_p1,
            self.points_won_p2,
            *_rating_tail_tuple(self),
        )


@dataclass(frozen=True, slots=True)
class CategoryRatingRow:
    """Ratings before and after one match, in one category."""

    category: RatingCategory
    match_sk: int
    event_sk: int
    gender_category: str
    rating_date: date | None
    rating_seq: int
    p1_player_sk: int
    p2_player_sk: int
    won_p1: int
    won_p2: int
    p1_pre_rating: float
    p1_pre_rd: float
    p1_pre_vol: float
    p1_post_rating: float
    p1_post_rd: float
    p1_post_vol: float
    p2_pre_rating: float
    p2_pre_rd: float
    p2_pre_vol: float
    p2_post_rating: float
    p2_post_rd: float
    p2_post_vol: float
    p1_expected_win_prob: float
    p1_actual_score: float

    def as_tuple(self) -> tuple[object, ...]:
        """Return fields in COPY column order."""
        return (
            self.category,
            self.match_sk,
            self.event_sk,
            self.gender_category,
            self.rating_date,
            self.rating_seq,
            self.p1_player_sk,
            self.p2_player_sk,
            self.won_p1,
            self.won_p2,
            *_rating_tail_tuple(self),
        )


def _g(phi: float) -> float:
    return 1.0 / math.sqrt(1.0 + 3.0 * phi * phi / (math.pi * math.pi))


def _expected_score(mu: float, opp_mu: float, opp_phi: float) -> float:
    exponent = -_g(opp_phi) * (mu - opp_mu)
    if exponent > 700.0:
        return 0.0
    if exponent < -700.0:
        return 1.0
    return 1.0 / (1.0 + math.exp(exponent))


def expected_win_probability(
    p1: PlayerState,
    p2: PlayerState,
    *,
    base_rating: float = 1500.0,
) -> float:
    """Return pre-match win probability for ``p1`` accounting for both players' RD."""
    mu1 = (p1.rating - base_rating) / GLICKO2_SCALE
    mu2 = (p2.rating - base_rating) / GLICKO2_SCALE
    phi_combined = math.hypot(p1.rd / GLICKO2_SCALE, p2.rd / GLICKO2_SCALE)
    return _expected_score(mu1, mu2, phi_combined)


def apply_inactivity_decay(
    state: PlayerState,
    current_date: date | None,
    config: Glicko2Config,
) -> PlayerState:
    """Return ``state`` with RD decayed for inactivity, or unchanged if decay is off."""
    if (
        config.rd_decay_days is None
        or current_date is None
        or state.last_date is None
        or current_date <= state.last_date
    ):
        return state

    periods = (current_date - state.last_date).days / config.rd_decay_days
    phi = state.rd / GLICKO2_SCALE
    max_phi = config.initial_rd / GLICKO2_SCALE
    new_phi = min(math.hypot(phi, math.sqrt(periods) * state.vol), max_phi)
    return PlayerState(
        rating=state.rating,
        rd=new_phi * GLICKO2_SCALE,
        vol=state.vol,
        last_date=state.last_date,
    )


def update_player_state(
    player: PlayerState,
    results: Sequence[tuple[PlayerState, float]],
    config: Glicko2Config,
    *,
    new_date: date | None = None,
) -> PlayerState:
    """Compute one Glicko-2 rating-period update for a single player."""
    if not results:
        return player

    base = config.initial_rating
    mu = (player.rating - base) / GLICKO2_SCALE
    phi = player.rd / GLICKO2_SCALE
    sigma = player.vol
    tau = config.tau

    v_inv = 0.0
    delta_sum = 0.0
    for opp, score in results:
        opp_mu = (opp.rating - base) / GLICKO2_SCALE
        opp_phi = opp.rd / GLICKO2_SCALE
        g_j = _g(opp_phi)
        e_j = _expected_score(mu, opp_mu, opp_phi)
        v_inv += g_j * g_j * e_j * (1.0 - e_j)
        delta_sum += g_j * (score - e_j)

    if v_inv <= 0.0:
        return PlayerState(
            rating=player.rating,
            rd=player.rd,
            vol=player.vol,
            last_date=new_date or player.last_date,
        )

    v = 1.0 / v_inv
    delta = v * delta_sum
    phi_sq = phi * phi
    delta_sq = delta * delta
    tau_sq = tau * tau
    a = math.log(sigma * sigma)

    def _f(x: float) -> float:
        ex = math.exp(x)
        denom = phi_sq + v + ex
        return (ex * (delta_sq - phi_sq - v - ex)) / (2.0 * denom * denom) - (
            (x - a) / tau_sq
        )

    low = a
    if delta_sq > phi_sq + v:
        high = math.log(delta_sq - phi_sq - v)
    else:
        k = 1
        while _f(a - k * tau) < 0.0:
            k += 1
        high = a - k * tau

    f_low = _f(low)
    f_high = _f(high)

    for _ in range(MAX_ILLINOIS_ITERS):
        if abs(high - low) <= CONVERGENCE_TOL:
            break
        mid = low + (low - high) * f_low / (f_high - f_low)
        f_mid = _f(mid)
        if f_mid * f_high <= 0.0:
            low = high
            f_low = f_high
        else:
            f_low /= 2.0
        high = mid
        f_high = f_mid

    new_sigma = math.exp(low / 2.0)
    phi_star = math.hypot(phi, new_sigma)
    new_phi = 1.0 / math.sqrt((1.0 / (phi_star * phi_star)) + (1.0 / v))
    new_mu = mu + (new_phi * new_phi) * delta_sum

    return PlayerState(
        rating=base + GLICKO2_SCALE * new_mu,
        rd=GLICKO2_SCALE * new_phi,
        vol=new_sigma,
        last_date=new_date or player.last_date,
    )


def _match_score_for_p1(winner_side: int | None) -> float:
    if winner_side == 1:
        return 1.0
    if winner_side == 2:
        return 0.0
    return 0.5


def _fractional_share_score_for_p1(won_p1: int, won_p2: int) -> float:
    """Return Player 1's fractional share ``won_p1 / (won_p1 + won_p2)``."""
    if won_p1 < 0 or won_p2 < 0:
        raise ValueError("counts must be non-negative")
    total = won_p1 + won_p2
    if total <= 0:
        raise ValueError("total played must be positive")
    return won_p1 / total


def _set_share_score_for_p1(games_won_p1: int, games_won_p2: int) -> float:
    """Return Player 1's fractional set share ``games_won_p1 / total_sets``."""
    return _fractional_share_score_for_p1(games_won_p1, games_won_p2)


def _point_share_score_for_p1(points_won_p1: int, points_won_p2: int) -> float:
    """Return Player 1's fractional point share ``points_won_p1 / total_points``."""
    return _fractional_share_score_for_p1(points_won_p1, points_won_p2)


class _ReplayableMatch(Protocol):
    @property
    def match_sk(self) -> int: ...
    @property
    def event_sk(self) -> int: ...
    @property
    def gender_category(self) -> str: ...
    @property
    def rating_date(self) -> date | None: ...
    @property
    def p1_player_sk(self) -> int: ...
    @property
    def p2_player_sk(self) -> int: ...


def _period_key(match: _ReplayableMatch, mode: UpdateMode) -> tuple[object, ...]:
    if mode == "match":
        return ("match", match.match_sk)
    if mode == "event":
        return ("event", match.event_sk)
    if match.rating_date is not None:
        iso_year, iso_week, _ = match.rating_date.isocalendar()
        return ("week", iso_year, iso_week)
    return ("week_event_fallback", match.event_sk)


def _replay_glicko2_ratings[M: _ReplayableMatch, R](
    matches: Sequence[M],
    config: Glicko2Config,
    *,
    score_fn: Callable[[M], float],
    row_builder: Callable[
        [M, int, PlayerState, PlayerState, PlayerState, PlayerState, float, float], R
    ],
) -> tuple[list[R], int]:
    """Replay chronological matches through Glicko-2 using ``score_fn``."""
    if not matches:
        return [], 0

    default_state = PlayerState(
        rating=config.initial_rating,
        rd=config.initial_rd,
        vol=config.initial_vol,
        last_date=None,
    )

    states: dict[tuple[str, int], PlayerState] = {}
    rated_players: set[int] = set()
    output: list[R] = []

    def _pool_for(match: _ReplayableMatch) -> str:
        return match.gender_category if config.separate_gender_pools else "all"

    if config.update_mode == "match":
        batches: list[tuple[str, list[M]]] = [(_pool_for(m), [m]) for m in matches]
    elif config.update_mode == "event":
        # Cap each event batch to a 21-day window from its first match so short
        # tournaments (WTT / Olympics) stay one batch while 9-month domestic
        # league seasons (single event_sk) never leak future months backward.
        event_batches: list[tuple[str, list[M]]] = []
        active_event: dict[tuple[str, tuple[object, ...]], tuple[int, date | None]] = {}
        for m in matches:
            pool = _pool_for(m)
            key = (pool, _period_key(m, config.update_mode))
            existing = active_event.get(key)
            if existing is not None:
                batch_idx, start_d = existing
                if (
                    start_d is None
                    or m.rating_date is None
                    or (m.rating_date - start_d).days <= 21
                ):
                    event_batches[batch_idx][1].append(m)
                    continue
            batch_idx = len(event_batches)
            event_batches.append((pool, [m]))
            active_event[key] = (batch_idx, m.rating_date)
        batches = event_batches
    else:
        grouped: dict[tuple[str, tuple[object, ...]], list[M]] = {}
        for m in matches:
            key = (_pool_for(m), _period_key(m, config.update_mode))
            grouped.setdefault(key, []).append(m)
        batches = [(pool, group) for (pool, _), group in grouped.items()]

    seq = 0
    for pool, batch in batches:
        pre_states: dict[int, PlayerState] = {}
        period_results: dict[int, list[tuple[PlayerState, float]]] = defaultdict(list)
        latest_date_in_batch: dict[int, date | None] = {}

        for m in batch:
            for pid in (m.p1_player_sk, m.p2_player_sk):
                if pid not in pre_states:
                    raw = states.get((pool, pid), default_state)
                    pre_states[pid] = apply_inactivity_decay(raw, m.rating_date, config)
                if m.rating_date is not None:
                    prev_d = latest_date_in_batch.get(pid)
                    if prev_d is None or m.rating_date > prev_d:
                        latest_date_in_batch[pid] = m.rating_date

        for m in batch:
            p1_score = score_fn(m)
            p2_score = 1.0 - p1_score
            p1_pre = pre_states[m.p1_player_sk]
            p2_pre = pre_states[m.p2_player_sk]
            period_results[m.p1_player_sk].append((p2_pre, p1_score))
            period_results[m.p2_player_sk].append((p1_pre, p2_score))

        post_states: dict[int, PlayerState] = {}
        for pid, opp_results in period_results.items():
            post_state = update_player_state(
                pre_states[pid],
                opp_results,
                config,
                new_date=latest_date_in_batch.get(pid),
            )
            post_states[pid] = post_state
            states[(pool, pid)] = post_state
            rated_players.add(pid)

        for m in batch:
            seq += 1
            p1_pre = pre_states[m.p1_player_sk]
            p2_pre = pre_states[m.p2_player_sk]
            p1_post = post_states[m.p1_player_sk]
            p2_post = post_states[m.p2_player_sk]
            p1_score = score_fn(m)
            win_prob = expected_win_probability(
                p1_pre,
                p2_pre,
                base_rating=config.initial_rating,
            )
            output.append(
                row_builder(
                    m,
                    seq,
                    p1_pre,
                    p1_post,
                    p2_pre,
                    p2_post,
                    win_prob,
                    p1_score,
                )
            )

    return output, len(rated_players)


def _build_match_rating_row(
    m: MatchInput,
    rating_seq: int,
    p1_pre: PlayerState,
    p1_post: PlayerState,
    p2_pre: PlayerState,
    p2_post: PlayerState,
    win_prob: float,
    p1_score: float,
) -> MatchRatingRow:
    return MatchRatingRow(
        match_sk=m.match_sk,
        event_sk=m.event_sk,
        gender_category=m.gender_category,
        rating_date=m.rating_date,
        rating_seq=rating_seq,
        p1_player_sk=m.p1_player_sk,
        p2_player_sk=m.p2_player_sk,
        **_rating_kwargs(p1_pre, p1_post, p2_pre, p2_post, win_prob, p1_score),
    )


def _build_set_rating_row(
    m: SetMatchInput,
    rating_seq: int,
    p1_pre: PlayerState,
    p1_post: PlayerState,
    p2_pre: PlayerState,
    p2_post: PlayerState,
    win_prob: float,
    p1_score: float,
) -> SetMatchRatingRow:
    return SetMatchRatingRow(
        match_sk=m.match_sk,
        event_sk=m.event_sk,
        gender_category=m.gender_category,
        rating_date=m.rating_date,
        rating_seq=rating_seq,
        p1_player_sk=m.p1_player_sk,
        p2_player_sk=m.p2_player_sk,
        games_won_p1=m.games_won_p1,
        games_won_p2=m.games_won_p2,
        **_rating_kwargs(p1_pre, p1_post, p2_pre, p2_post, win_prob, p1_score),
    )


def _build_point_rating_row(
    m: PointMatchInput,
    rating_seq: int,
    p1_pre: PlayerState,
    p1_post: PlayerState,
    p2_pre: PlayerState,
    p2_post: PlayerState,
    win_prob: float,
    p1_score: float,
) -> PointMatchRatingRow:
    return PointMatchRatingRow(
        match_sk=m.match_sk,
        event_sk=m.event_sk,
        gender_category=m.gender_category,
        rating_date=m.rating_date,
        rating_seq=rating_seq,
        p1_player_sk=m.p1_player_sk,
        p2_player_sk=m.p2_player_sk,
        points_won_p1=m.points_won_p1,
        points_won_p2=m.points_won_p2,
        **_rating_kwargs(p1_pre, p1_post, p2_pre, p2_post, win_prob, p1_score),
    )


def compute_glicko2_ratings(
    matches: Sequence[MatchInput],
    config: Glicko2Config,
) -> tuple[list[MatchRatingRow], int]:
    """Replay matches chronologically and return per-match rating rows."""
    return _replay_glicko2_ratings(
        matches,
        config,
        score_fn=lambda m: _match_score_for_p1(m.winner_side),
        row_builder=_build_match_rating_row,
    )


def compute_set_glicko2_ratings(
    matches: Sequence[SetMatchInput],
    config: Glicko2Config,
) -> tuple[list[SetMatchRatingRow], int]:
    """Replay matches chronologically using fractional set-share scores."""
    return _replay_glicko2_ratings(
        matches,
        config,
        score_fn=lambda m: _set_share_score_for_p1(m.games_won_p1, m.games_won_p2),
        row_builder=_build_set_rating_row,
    )


def compute_point_glicko2_ratings(
    matches: Sequence[PointMatchInput],
    config: Glicko2Config,
) -> tuple[list[PointMatchRatingRow], int]:
    """Replay matches chronologically using fractional point-share scores."""
    return _replay_glicko2_ratings(
        matches,
        config,
        score_fn=lambda m: _point_share_score_for_p1(m.points_won_p1, m.points_won_p2),
        row_builder=_build_point_rating_row,
    )


def _build_category_rating_row(
    m: CategoryMatchInput,
    rating_seq: int,
    p1_pre: PlayerState,
    p1_post: PlayerState,
    p2_pre: PlayerState,
    p2_post: PlayerState,
    win_prob: float,
    p1_score: float,
) -> CategoryRatingRow:
    return CategoryRatingRow(
        category=m.category,
        match_sk=m.match_sk,
        event_sk=m.event_sk,
        gender_category=m.gender_category,
        rating_date=m.rating_date,
        rating_seq=rating_seq,
        p1_player_sk=m.p1_player_sk,
        p2_player_sk=m.p2_player_sk,
        won_p1=m.won_p1,
        won_p2=m.won_p2,
        **_rating_kwargs(p1_pre, p1_post, p2_pre, p2_post, win_prob, p1_score),
    )


def compute_category_glicko2_ratings(
    matches: Sequence[CategoryMatchInput],
    config: Glicko2Config,
) -> tuple[list[CategoryRatingRow], int]:
    """Replay the matches of one category, scored by the share p1 won.

    Everyone has two ratings in serve_receive: the engine sees the server and the
    receiver as two players (an even and an odd number), and the rows get the real
    player back.
    """
    if len({m.category for m in matches}) > 1:
        raise ValueError("rate one category at a time")
    if not matches or matches[0].category != "serve_receive":
        return _replay_glicko2_ratings(
            matches,
            config,
            score_fn=lambda m: _fractional_share_score_for_p1(m.won_p1, m.won_p2),
            row_builder=_build_category_rating_row,
        )
    rows, _ = _replay_glicko2_ratings(
        [
            replace(
                m,
                p1_player_sk=2 * m.p1_player_sk,
                p2_player_sk=2 * m.p2_player_sk + 1,
            )
            for m in matches
        ],
        config,
        score_fn=lambda m: _fractional_share_score_for_p1(m.won_p1, m.won_p2),
        row_builder=_build_category_rating_row,
    )
    rows = [
        replace(
            row,
            p1_player_sk=row.p1_player_sk // 2,
            p2_player_sk=row.p2_player_sk // 2,
        )
        for row in rows
    ]
    return rows, len(
        {pid for row in rows for pid in (row.p1_player_sk, row.p2_player_sk)}
    )


def compute_table_type_glicko2_ratings(
    matches: Sequence[TableTypeMatchInput],
    config: Glicko2Config,
) -> tuple[list[TableTypeMatchRatingRow], int]:
    """Replay matches per isolated table-type pool (Asian vs European)."""
    eligible = [m for m in matches if m.table_group in COMPARED_TABLE_GROUPS]
    if not eligible:
        return [], 0

    all_rows: list[TableTypeMatchRatingRow] = []
    distinct_rated_players: set[int] = set()
    for group in COMPARED_TABLE_GROUPS:
        group_inputs = [
            MatchInput(
                match_sk=m.match_sk,
                event_sk=m.event_sk,
                gender_category=m.gender_category,
                rating_date=m.rating_date,
                p1_player_sk=m.p1_player_sk,
                p2_player_sk=m.p2_player_sk,
                winner_side=m.winner_side,
            )
            for m in eligible
            if m.table_group == group
        ]
        if not group_inputs:
            continue
        group_rows, _ = compute_glicko2_ratings(group_inputs, config)
        for row in group_rows:
            distinct_rated_players.add(row.p1_player_sk)
            distinct_rated_players.add(row.p2_player_sk)
            all_rows.append(
                TableTypeMatchRatingRow(
                    match_sk=row.match_sk,
                    event_sk=row.event_sk,
                    gender_category=row.gender_category,
                    table_group=group,
                    rating_date=row.rating_date,
                    rating_seq=row.rating_seq,
                    p1_player_sk=row.p1_player_sk,
                    p2_player_sk=row.p2_player_sk,
                    p1_pre_rating=row.p1_pre_rating,
                    p1_pre_rd=row.p1_pre_rd,
                    p1_pre_vol=row.p1_pre_vol,
                    p1_post_rating=row.p1_post_rating,
                    p1_post_rd=row.p1_post_rd,
                    p1_post_vol=row.p1_post_vol,
                    p2_pre_rating=row.p2_pre_rating,
                    p2_pre_rd=row.p2_pre_rd,
                    p2_pre_vol=row.p2_pre_vol,
                    p2_post_rating=row.p2_post_rating,
                    p2_post_rd=row.p2_post_rd,
                    p2_post_vol=row.p2_post_vol,
                    p1_expected_win_prob=row.p1_expected_win_prob,
                    p1_actual_score=row.p1_actual_score,
                )
            )

    return all_rows, len(distinct_rated_players)


def _base_match_fields(row: dict[str, Any]) -> dict[str, Any]:
    rating_date_raw = row["rating_date"]
    return {
        "match_sk": int(cast(int, row["match_sk"])),
        "event_sk": int(cast(int, row["event_sk"])),
        "gender_category": str(row["gender_category"]),
        "rating_date": rating_date_raw if isinstance(rating_date_raw, date) else None,
        "p1_player_sk": int(cast(int, row["p1_player_sk"])),
        "p2_player_sk": int(cast(int, row["p2_player_sk"])),
    }


def fetch_rating_eligible_matches(conn: Connection[Any]) -> list[MatchInput]:
    """Load rating-eligible senior singles matches in chronological order."""
    rows = conn.execute(FETCH_MATCHES_SQL).fetchall()
    return [
        MatchInput(
            **_base_match_fields(row),
            winner_side=(
                int(row["winner_side"]) if isinstance(row["winner_side"], int) else None
            ),
        )
        for row in rows
    ]


def fetch_table_type_matches(conn: Connection[Any]) -> list[TableTypeMatchInput]:
    """Load rating-eligible senior singles matches for compared table groups."""
    rows = conn.execute(FETCH_TABLE_TYPE_MATCHES_SQL).fetchall()
    return [
        TableTypeMatchInput(
            **_base_match_fields(row),
            table_group=str(row["table_group"]),
            winner_side=(
                int(row["winner_side"]) if isinstance(row["winner_side"], int) else None
            ),
        )
        for row in rows
    ]


def fetch_set_rating_eligible_matches(conn: Connection[Any]) -> list[SetMatchInput]:
    """Load rating-eligible senior singles matches with valid set counts."""
    rows = conn.execute(FETCH_SET_MATCHES_SQL).fetchall()
    return [
        SetMatchInput(
            **_base_match_fields(row),
            games_won_p1=int(cast(int, row["games_won_p1"])),
            games_won_p2=int(cast(int, row["games_won_p2"])),
        )
        for row in rows
    ]


def fetch_point_rating_eligible_matches(conn: Connection[Any]) -> list[PointMatchInput]:
    """Load rating-eligible senior singles matches with valid point counts."""
    rows = conn.execute(FETCH_POINT_MATCHES_SQL).fetchall()
    return [
        PointMatchInput(
            **_base_match_fields(row),
            points_won_p1=int(cast(int, row["points_won_p1"])),
            points_won_p2=int(cast(int, row["points_won_p2"])),
        )
        for row in rows
    ]


def _truncate_and_copy(
    cur: Cursor[Any],
    *,
    truncate_sql: LiteralString,
    copy_sql: LiteralString,
    rows: Sequence[_CopyableRow],
) -> None:
    cur.execute(SQL(truncate_sql))
    with cur.copy(SQL(copy_sql)) as copy:
        for item in rows:
            copy.write_row(item.as_tuple())


def write_glicko2_ratings(
    conn: Connection[Any],
    rows: Sequence[MatchRatingRow],
    players_rated: int,
    config: Glicko2Config,
) -> None:
    """Replace ``analytics.fct_glicko_match_ratings`` atomically and log metadata."""
    with conn.transaction(), conn.cursor() as cur:
        _truncate_and_copy(
            cur,
            truncate_sql="TRUNCATE TABLE analytics.fct_glicko_match_ratings;",
            copy_sql=COPY_MATCH_RATINGS_SQL,
            rows=rows,
        )
        cur.execute(
            INSERT_METADATA_SQL,
            (len(rows), players_rated, json.dumps(asdict(config))),
        )


def write_table_type_glicko2_ratings(
    conn: Connection[Any],
    rows: Sequence[TableTypeMatchRatingRow],
) -> None:
    """Replace ``analytics.fct_table_type_glicko_match_ratings`` atomically."""
    with conn.transaction(), conn.cursor() as cur:
        _truncate_and_copy(
            cur,
            truncate_sql=(
                "TRUNCATE TABLE analytics.fct_table_type_glicko_match_ratings;"
            ),
            copy_sql=COPY_TABLE_TYPE_MATCH_RATINGS_SQL,
            rows=rows,
        )


def write_set_glicko2_ratings(
    conn: Connection[Any],
    rows: Sequence[SetMatchRatingRow],
) -> None:
    """Replace ``analytics.fct_glicko_set_ratings`` atomically."""
    with conn.transaction(), conn.cursor() as cur:
        _truncate_and_copy(
            cur,
            truncate_sql="TRUNCATE TABLE analytics.fct_glicko_set_ratings;",
            copy_sql=COPY_SET_RATINGS_SQL,
            rows=rows,
        )


def write_point_glicko2_ratings(
    conn: Connection[Any],
    rows: Sequence[PointMatchRatingRow],
) -> None:
    """Replace ``analytics.fct_glicko_point_ratings`` atomically."""
    with conn.transaction(), conn.cursor() as cur:
        _truncate_and_copy(
            cur,
            truncate_sql="TRUNCATE TABLE analytics.fct_glicko_point_ratings;",
            copy_sql=COPY_POINT_RATINGS_SQL,
            rows=rows,
        )


def build_and_store_ratings(
    settings: Settings,
    config: Glicko2Config | None = None,
    *,
    dry_run: bool = False,
) -> tuple[int, int, float]:
    """Fetch matches, compute Glicko-2 ratings, and persist atomically to Postgres.

    Returns ``(matches_rated, players_rated, elapsed_seconds)``.
    """
    active_config = config or Glicko2Config.from_settings(settings)
    started = time.perf_counter()

    with get_connection(settings=settings) as conn:
        matches = fetch_rating_eligible_matches(conn)
        if not matches:
            raise RuntimeError(
                "No rating-eligible matches found in marts.fct_senior_singles_matches"
            )
        rated_rows, players_rated = compute_glicko2_ratings(matches, active_config)

        table_type_matches = fetch_table_type_matches(conn)
        if not table_type_matches:
            raise RuntimeError(
                "No rating-eligible table-type matches found in "
                "marts.fct_senior_singles_matches"
            )
        table_type_rows, table_type_players_rated = compute_table_type_glicko2_ratings(
            table_type_matches, active_config
        )

        set_matches = fetch_set_rating_eligible_matches(conn)
        if not set_matches:
            raise RuntimeError(
                "No rating-eligible set matches found in "
                "marts.fct_senior_singles_matches"
            )
        set_rows, set_players_rated = compute_set_glicko2_ratings(
            set_matches, active_config
        )

        point_matches = fetch_point_rating_eligible_matches(conn)
        if not point_matches:
            raise RuntimeError(
                "No rating-eligible point matches found in "
                "marts.fct_senior_singles_matches"
            )
        point_rows, point_players_rated = compute_point_glicko2_ratings(
            point_matches, active_config
        )

        category_rows: list[CategoryRatingRow] = []
        category_counts: dict[str, dict[str, int]] = {}
        for category, category_matches in fetch_category_matches(conn, matches).items():
            if not category_matches:
                raise RuntimeError(f"No rating-eligible matches found for {category}")
            rows, players = compute_category_glicko2_ratings(
                category_matches, active_config
            )
            category_rows.extend(rows)
            category_counts[category] = {"rows": len(rows), "players": players}

        if not dry_run:
            # Persist all five rating tables + metadata in one atomic transaction.
            metadata_payload = {
                **asdict(active_config),
                "table_type_matches_rated": len(table_type_rows),
                "set_matches_rated": len(set_rows),
                "point_matches_rated": len(point_rows),
                "categories": category_counts,
            }
            with conn.transaction(), conn.cursor() as cur:
                _truncate_and_copy(
                    cur,
                    truncate_sql="TRUNCATE TABLE analytics.fct_glicko_match_ratings;",
                    copy_sql=COPY_MATCH_RATINGS_SQL,
                    rows=rated_rows,
                )
                _truncate_and_copy(
                    cur,
                    truncate_sql=(
                        "TRUNCATE TABLE analytics.fct_table_type_glicko_match_ratings;"
                    ),
                    copy_sql=COPY_TABLE_TYPE_MATCH_RATINGS_SQL,
                    rows=table_type_rows,
                )
                _truncate_and_copy(
                    cur,
                    truncate_sql="TRUNCATE TABLE analytics.fct_glicko_set_ratings;",
                    copy_sql=COPY_SET_RATINGS_SQL,
                    rows=set_rows,
                )
                _truncate_and_copy(
                    cur,
                    truncate_sql="TRUNCATE TABLE analytics.fct_glicko_point_ratings;",
                    copy_sql=COPY_POINT_RATINGS_SQL,
                    rows=point_rows,
                )
                _truncate_and_copy(
                    cur,
                    truncate_sql=(
                        "TRUNCATE TABLE analytics.fct_category_glicko_ratings;"
                    ),
                    copy_sql=COPY_CATEGORY_RATINGS_SQL,
                    rows=category_rows,
                )
                cur.execute(
                    INSERT_METADATA_SQL,
                    (len(rated_rows), players_rated, json.dumps(metadata_payload)),
                )

    elapsed = time.perf_counter() - started
    logger.info(
        "glicko2_build_complete",
        extra={
            "matches_rated": len(rated_rows),
            "players_rated": players_rated,
            "table_type_matches_rated": len(table_type_rows),
            "table_type_players_rated": table_type_players_rated,
            "set_matches_rated": len(set_rows),
            "set_players_rated": set_players_rated,
            "point_matches_rated": len(point_rows),
            "point_players_rated": point_players_rated,
            "categories": category_counts,
            "elapsed_seconds": round(elapsed, 3),
            "dry_run": dry_run,
            "config": asdict(active_config),
        },
    )
    return len(rated_rows), players_rated, elapsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tt-glicko-build",
        description="Recompute Glicko-2 match ratings and load into Postgres.",
    )
    parser.add_argument("--initial-rating", type=float, default=None)
    parser.add_argument("--initial-rd", type=float, default=None)
    parser.add_argument("--initial-vol", type=float, default=None)
    parser.add_argument("--tau", type=float, default=None)
    parser.add_argument(
        "--rd-decay-days",
        type=float,
        default=None,
        help=(
            "Days per inactivity decay period "
            "(defaults to GLICKO_RD_DECAY_DAYS=30.0; <=0 disables decay)."
        ),
    )
    parser.add_argument(
        "--update-mode",
        choices=("match", "event", "week"),
        default=None,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute ratings without writing to Postgres.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-glicko-build``."""
    configure_logging()
    args = _build_parser().parse_args(argv)
    settings = get_settings()
    base_cfg = Glicko2Config.from_settings(settings)

    rd_decay_days = base_cfg.rd_decay_days
    if args.rd_decay_days is not None:
        rd_decay_days = args.rd_decay_days if args.rd_decay_days > 0 else None

    config = Glicko2Config(
        initial_rating=(
            args.initial_rating
            if args.initial_rating is not None
            else base_cfg.initial_rating
        ),
        initial_rd=(
            args.initial_rd if args.initial_rd is not None else base_cfg.initial_rd
        ),
        initial_vol=(
            args.initial_vol if args.initial_vol is not None else base_cfg.initial_vol
        ),
        tau=args.tau if args.tau is not None else base_cfg.tau,
        rd_decay_days=rd_decay_days,
        update_mode=(
            args.update_mode if args.update_mode is not None else base_cfg.update_mode
        ),
        separate_gender_pools=base_cfg.separate_gender_pools,
    )

    matches_rated, players_rated, elapsed = build_and_store_ratings(
        settings,
        config,
        dry_run=args.dry_run,
    )
    mode_label = "dry-run" if args.dry_run else "saved"
    decay_label = (
        f"{config.rd_decay_days:g}d" if config.rd_decay_days is not None else "off"
    )
    print(  # noqa: T201
        f"Glicko-2 ({mode_label}, mode={config.update_mode}, decay={decay_label}): "
        f"{matches_rated:,} matches, {players_rated:,} players in {elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
