"""Win rates against specific opponent profiles compared to overall win rate.

This module is pure Python + Polars with no Streamlit UI calls so all
aggregations, filters, and summary metrics can be unit-tested directly.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl

from .glicko import flag_url_for_code

OpponentGroup = Literal["left_handers", "penholders", "choppers", "chinese"]
MatchFormatFilter = Literal["All", "Best of 5", "Best of 7"]


@dataclass(frozen=True)
class OpponentGroupSpec:
    """Metadata and opponent filter definition for one matchup table."""

    key: OpponentGroup
    label: str
    short_label: str
    prose_label: str
    prose_short_label: str
    exclude_toggle_label: str
    description: str
    attr_col: Literal["hand", "grip", "style", "org"]
    attr_value: str


@dataclass(frozen=True)
class MatchupSummaryKPIs:
    """Headline metrics displayed above the active Win Rates Against table."""

    players_shown: int
    top_win_player: str | None
    top_win_pct: float | None
    top_win_record: str | None
    top_diff_player: str | None
    top_diff_pp: float | None
    top_diff_detail: str | None


OPPONENT_GROUP_SPECS: tuple[OpponentGroupSpec, ...] = (
    OpponentGroupSpec(
        key="left_handers",
        label="Left-Handers",
        short_label="Left-Handers",
        prose_label="left-handers",
        prose_short_label="left-handers",
        exclude_toggle_label="Hide left-handers",
        description="Matches against opponents whose playing hand is listed as Left.",
        attr_col="hand",
        attr_value="Left",
    ),
    OpponentGroupSpec(
        key="penholders",
        label="Penholders",
        short_label="Penholders",
        prose_label="penholders",
        prose_short_label="penholders",
        exclude_toggle_label="Hide penholders",
        description="Matches against opponents using a Penhold grip.",
        attr_col="grip",
        attr_value="Penhold",
    ),
    OpponentGroupSpec(
        key="choppers",
        label="Choppers",
        short_label="Choppers",
        prose_label="choppers",
        prose_short_label="choppers",
        exclude_toggle_label="Hide choppers",
        description="Matches against opponents whose playing style is Defender.",
        attr_col="style",
        attr_value="Defender",
    ),
    OpponentGroupSpec(
        key="chinese",
        label="Chinese Players",
        short_label="Chinese",
        prose_label="Chinese players",
        prose_short_label="Chinese",
        exclude_toggle_label="Hide Chinese players",
        description="Matches against opponents representing China (CHN).",
        attr_col="org",
        attr_value="CHN",
    ),
)

OPPONENT_SPECS_BY_KEY: dict[OpponentGroup, OpponentGroupSpec] = {
    spec.key: spec for spec in OPPONENT_GROUP_SPECS
}

OPPONENT_LABEL_TO_KEY: dict[str, OpponentGroup] = {
    spec.label: spec.key for spec in OPPONENT_GROUP_SPECS
}

MATCH_FORMAT_OPTIONS: tuple[MatchFormatFilter, ...] = (
    "All",
    "Best of 5",
    "Best of 7",
)

MATCH_FORMAT_TO_BEST_OF: dict[MatchFormatFilter, int | None] = {
    "All": None,
    "Best of 5": 5,
    "Best of 7": 7,
}


def _empty_matchup_table() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "rank": pl.Int64,
            "player_sk": pl.Int64,
            "flag_url": pl.String,
            "player_name": pl.String,
            "org": pl.String,
            "style": pl.String,
            "grip": pl.String,
            "hand": pl.String,
            "is_same_group": pl.Boolean,
            "vs_matches": pl.Int64,
            "vs_wins": pl.Int64,
            "vs_losses": pl.Int64,
            "vs_win_pct": pl.Float64,
            "overall_matches": pl.Int64,
            "overall_wins": pl.Int64,
            "overall_losses": pl.Int64,
            "overall_win_pct": pl.Float64,
            "diff_pp": pl.Float64,
        }
    )


def _clean_text_attr(col_name: str, alias: str) -> pl.Expr:
    cleaned = pl.col(col_name).cast(pl.String).str.strip_chars()
    return (
        pl.when(cleaned.is_null() | (cleaned == ""))
        .then(pl.lit("Unknown"))
        .otherwise(cleaned)
        .alias(alias)
    )


def _normalize_players(players: pl.DataFrame) -> pl.DataFrame:
    """Normalize player attributes and represented association code."""
    org_sources: list[pl.Expr] = []
    if "organization_code" in players.columns:
        org_clean = pl.col("organization_code").cast(pl.String).str.strip_chars()
        org_sources.append(
            pl.when(org_clean.is_not_null() & (org_clean != "")).then(org_clean)
        )
    if "country_code" in players.columns:
        country_clean = pl.col("country_code").cast(pl.String).str.strip_chars()
        org_sources.append(
            pl.when(country_clean.is_not_null() & (country_clean != "")).then(
                country_clean
            )
        )

    org_expr = (
        pl.coalesce(org_sources).fill_null("").str.to_uppercase()
        if org_sources
        else pl.lit("")
    )

    return players.select(
        pl.col("player_sk").cast(pl.Int64),
        pl.col("player_name")
        .cast(pl.String)
        .fill_null("Unknown Player")
        .alias("player_name"),
        org_expr.alias("org"),
        _clean_text_attr("style", "style"),
        _clean_text_attr("grip", "grip"),
        _clean_text_attr("hand", "hand"),
    )


def _filter_played_matches(
    matches: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    best_of: int | None = None,
) -> pl.DataFrame:
    """Keep rating-eligible played senior singles matches with a decided winner."""
    if matches.is_empty():
        return matches

    mask = (
        pl.col("is_rating_eligible").fill_null(False)
        & pl.col("has_result").fill_null(False)
        & (~pl.col("is_default_result").fill_null(True))
        & (pl.col("result_type") == "played")
        & pl.col("winner_side").is_in([1, 2])
        & pl.col("p1_player_sk").is_not_null()
        & pl.col("p2_player_sk").is_not_null()
        & (pl.col("gender_category") == gender)
    )
    if best_of is not None:
        mask = mask & (pl.col("best_of") == best_of)
    return matches.filter(mask)


def available_profile_options(
    players: pl.DataFrame,
) -> tuple[list[str], list[str], list[str]]:
    """Return sorted distinct Style, Grip, and Hand filter options."""
    if players.is_empty():
        return [], [], []
    norm = _normalize_players(players)
    return (
        sorted(norm["style"].unique().to_list()),
        sorted(norm["grip"].unique().to_list()),
        sorted(norm["hand"].unique().to_list()),
    )


def _sort_and_rank(df: pl.DataFrame) -> pl.DataFrame:
    """Sort by exact win rate, sample size, exact diff, and player_sk, then rank."""
    exact_vs = pl.col("vs_wins").cast(pl.Float64) / pl.col("vs_matches").cast(
        pl.Float64
    )
    exact_overall = pl.col("overall_wins").cast(pl.Float64) / pl.col(
        "overall_matches"
    ).cast(pl.Float64)
    return df.sort(
        [exact_vs, pl.col("vs_matches"), exact_vs - exact_overall, pl.col("player_sk")],
        descending=[True, True, True, False],
    ).with_columns(pl.int_range(1, pl.len() + 1, dtype=pl.Int64).alias("rank"))


def build_win_rates_against_table(
    matches: pl.DataFrame,
    players: pl.DataFrame,
    *,
    gender: Literal["men", "women"],
    opponent_group: OpponentGroup,
    best_of: int | None = None,
) -> pl.DataFrame:
    """Build per-player win rates against one opponent group vs overall win rate.

    Both the opponent-group win rate and the player's overall win rate use the
    same ``gender`` and ``best_of`` scope so ``diff_pp`` is an apples-to-apples
    comparison.
    """
    spec = OPPONENT_SPECS_BY_KEY[opponent_group]
    played = _filter_played_matches(matches, gender=gender, best_of=best_of)
    if played.is_empty() or players.is_empty():
        return _empty_matchup_table()

    norm_players = _normalize_players(players)
    opp_players = norm_players.select(
        pl.col("player_sk").alias("opponent_sk"),
        pl.col(spec.attr_col).alias("_opp_attr"),
    )

    appearances = pl.concat(
        [
            played.select(
                pl.col("p1_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("p2_player_sk").cast(pl.Int64).alias("opponent_sk"),
                (pl.col("winner_side") == 1).cast(pl.Int64).alias("won"),
            ),
            played.select(
                pl.col("p2_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("p1_player_sk").cast(pl.Int64).alias("opponent_sk"),
                (pl.col("winner_side") == 2).cast(pl.Int64).alias("won"),
            ),
        ]
    )

    overall = (
        appearances.group_by("player_sk")
        .agg(
            pl.len().cast(pl.Int64).alias("overall_matches"),
            pl.col("won").sum().cast(pl.Int64).alias("overall_wins"),
        )
        .with_columns(
            (pl.col("overall_matches") - pl.col("overall_wins")).alias(
                "overall_losses"
            ),
            (100.0 * pl.col("overall_wins") / pl.col("overall_matches"))
            .round(1)
            .alias("overall_win_pct"),
        )
    )

    vs_group = (
        appearances.join(opp_players, on="opponent_sk", how="inner")
        .filter(pl.col("_opp_attr") == spec.attr_value)
        .group_by("player_sk")
        .agg(
            pl.len().cast(pl.Int64).alias("vs_matches"),
            pl.col("won").sum().cast(pl.Int64).alias("vs_wins"),
        )
        .with_columns(
            (pl.col("vs_matches") - pl.col("vs_wins")).alias("vs_losses"),
            (100.0 * pl.col("vs_wins") / pl.col("vs_matches"))
            .round(1)
            .alias("vs_win_pct"),
        )
    )

    if vs_group.is_empty():
        return _empty_matchup_table()

    joined = (
        vs_group.join(overall, on="player_sk", how="inner")
        .join(norm_players, on="player_sk", how="left")
        .with_columns(
            pl.col("player_name").fill_null("Unknown Player"),
            pl.col("org").fill_null(""),
            pl.col("style").fill_null("Unknown"),
            pl.col("grip").fill_null("Unknown"),
            pl.col("hand").fill_null("Unknown"),
        )
        .with_columns(
            (pl.col("vs_win_pct") - pl.col("overall_win_pct"))
            .round(1)
            .alias("diff_pp"),
            (pl.col(spec.attr_col) == spec.attr_value).alias("is_same_group"),
        )
    )
    joined = _sort_and_rank(joined)

    flag_urls = [flag_url_for_code(code) for code in joined["org"].to_list()]
    return joined.with_columns(
        pl.Series("flag_url", flag_urls, dtype=pl.String)
    ).select(
        "rank",
        "player_sk",
        "flag_url",
        "player_name",
        "org",
        "style",
        "grip",
        "hand",
        "is_same_group",
        "vs_matches",
        "vs_wins",
        "vs_losses",
        "vs_win_pct",
        "overall_matches",
        "overall_wins",
        "overall_losses",
        "overall_win_pct",
        "diff_pp",
    )


def filter_win_rates_against_rows(
    df: pl.DataFrame,
    *,
    min_matches: int = 5,
    search_query: str = "",
    styles: Sequence[str] | None = None,
    grips: Sequence[str] | None = None,
    hands: Sequence[str] | None = None,
    exclude_same_group: bool = False,
) -> pl.DataFrame:
    """Filter matchup rows and recompute 1-based display rank."""
    if df.is_empty():
        return df

    filtered = df.filter(pl.col("vs_matches") >= min_matches)
    if exclude_same_group:
        filtered = filtered.filter(~pl.col("is_same_group"))
    if search_query.strip():
        needle = search_query.strip().lower()
        filtered = filtered.filter(
            pl.col("player_name").str.to_lowercase().str.contains(needle, literal=True)
        )
    if styles:
        filtered = filtered.filter(pl.col("style").is_in(list(styles)))
    if grips:
        filtered = filtered.filter(pl.col("grip").is_in(list(grips)))
    if hands:
        filtered = filtered.filter(pl.col("hand").is_in(list(hands)))

    return _sort_and_rank(filtered)


def compute_matchup_kpis(filtered: pl.DataFrame) -> MatchupSummaryKPIs:
    """Summarize top win rate and best diff vs overall win rate."""
    if filtered.is_empty():
        return MatchupSummaryKPIs(
            players_shown=0,
            top_win_player=None,
            top_win_pct=None,
            top_win_record=None,
            top_diff_player=None,
            top_diff_pp=None,
            top_diff_detail=None,
        )

    exact_vs = pl.col("vs_wins").cast(pl.Float64) / pl.col("vs_matches").cast(
        pl.Float64
    )
    exact_overall = pl.col("overall_wins").cast(pl.Float64) / pl.col(
        "overall_matches"
    ).cast(pl.Float64)
    top_win = _sort_and_rank(filtered).row(0, named=True)
    top_diff = filtered.sort(
        [
            pl.col("diff_pp"),
            exact_vs - exact_overall,
            pl.col("vs_matches"),
            exact_vs,
            pl.col("player_sk"),
        ],
        descending=[True, True, True, True, False],
    ).row(0, named=True)

    return MatchupSummaryKPIs(
        players_shown=filtered.height,
        top_win_player=str(top_win["player_name"]),
        top_win_pct=float(top_win["vs_win_pct"]),
        top_win_record=f"{int(top_win['vs_wins'])}-{int(top_win['vs_losses'])}",
        top_diff_player=str(top_diff["player_name"]),
        top_diff_pp=float(top_diff["diff_pp"]),
        top_diff_detail=(
            f"{float(top_diff['vs_win_pct']):.1f}% vs "
            f"{float(top_diff['overall_win_pct']):.1f}% overall"
        ),
    )
