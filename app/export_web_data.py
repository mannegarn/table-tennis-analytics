"""Write the JSON files the web demo (web/) reads.

The web demo is a static site, so it cannot read Parquet or run Polars.
This script reads the Parquet snapshots in app/data/ and writes to
web/public/data/:

- leaderboard.json: the men's and women's Glicko-2 leaderboards, built with
  ``build_glicko_leaderboard`` for all rated players (1+ matches) so the web
  page's Matches played slider can filter down to 1 (defaulting to 5 in UI).
  One list per field, not one object per player: nearly every page needs this file,
  and it is a quarter smaller to download this way.
  ``months`` lists the past months that have a file of their own.
- months/<YYYY-MM>.json: the same lists as they stood at the end of a past
  month, with only what changes: ratings and match counts, no names and no ages
  (app/lib/months.py). A page downloads a month only when you pick it.
- history/<player_sk>.json: one file per listed player with their rating
  after every match, built with ``build_player_rating_history``, and their record
  in finals, deciding games and games at deuce (app/lib/clutch.py). Each match
  has the points of its sets (app/lib/set_scores.py), and says which lists of
  best.json it counts for. Also their points on serve (app/lib/serve_points.py),
  every rating they have with its place on the list (app/lib/standings.py), all
  sets and points they won and lost (app/lib/unit_totals.py), and their match
  consistency (app/lib/consistency.py). A page downloads a file only when you
  open or pick that player.
- surprises.json: the pairs whose record is furthest from what Glicko-2
  expected, built with ``pair_surprises`` (app/lib/surprises.py).
- about.json: match counts per league, per event and per year for the About pages
  (app/lib/coverage.py), and how often the ratings were right.
- recent.json: the last 30 days: matches and rating changes of every player with
  enough matches, biggest upsets and singles titles (app/lib/recent.py).
- records.json: the records of the whole data set: number ones, unlikely titles,
  biggest upsets and longest streaks of wins and losses (app/lib/records.py).
- guess.json: the matches of the game "Guess the winner" (app/lib/guess.py). Not
  written now (WITH_GUESS_GAME).
- best.json: win rates against left-handers, choppers and Chinese
  players, and in finals, deciding sets and at deuce, of everyone with enough
  matches (app/lib/best_against.py), and the points won on serve and when receiving
  (app/lib/serve_points.py). Also who is strongest there, by rating
  (app/lib/strongest.py, app/lib/matchup_ratings.py and app/lib/serve_ratings.py).
- finals.json: every singles final (app/lib/finals.py).
- years.json: per year everyone with a singles title, and everyone with enough
  matches for the lists of most wins, best win rate and so on (app/lib/years.py).
- series/<name>.json: one file per tournament series, such as WTT Champions, with
  everyone who played there: titles, matches, wins and events (app/lib/series.py).
  about.json says which file belongs to which series. A page downloads a file only
  when you pick that series.
- leagues.json: how strong each competition was in the last 365 days
  (app/lib/strength.py).
- consistency.json: how steadily active players match their Glicko-2 win chances
  (app/lib/consistency.py).
- distributions.json: sorted active-player distributions and summary stats for
  all 12 rating and consistency metrics (app/lib/distributions.py).
- events/<event_sk>.json: one file per event in about.json with its players,
  singles winners and every rated match (app/lib/events.py). A page downloads a
  file only when you open that event.

Run it with ``make web-data``.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

import polars as pl
from lib.best_against import MINIMUMS, match_kinds, qualified_players
from lib.clutch import clutch_expected, clutch_records
from lib.consistency import (
    MIN_MATCHES as MIN_CONSISTENCY_MATCHES,
)
from lib.consistency import (
    PRIOR_VARIANCE,
    consistency_leaderboard,
    consistency_row,
    player_consistency,
    player_consistency_map,
)
from lib.coverage import yearly_coverage
from lib.distributions import build_rating_distributions
from lib.events import all_singles_titles, event_matches, sure_players
from lib.finals import singles_finals
from lib.glicko import build_glicko_leaderboard, build_player_rating_history
from lib.guess import guess_matches
from lib.match_odds import winner_odds
from lib.matchup_ratings import PERFORMANCE_KINDS, matchup_ratings
from lib.months import month_leaderboards, past_months
from lib.other_ranks import Unit
from lib.recent import (
    MAX_RD,
    MAX_UPSET_CHANCE,
    PERIOD_DAYS,
    match_counts,
    period,
    player_records,
    singles_titles,
    upsets,
)
from lib.recent import (
    MIN_MATCHES as MIN_RECENT_MATCHES,
)
from lib.records import (
    ACTIVE_DAYS,
    MIN_STREAK,
    NUMBER_ONE_SINCE,
    highest_ratings,
    longest_streaks,
    number_ones,
    unlikely_titles,
)
from lib.records import (
    MAX_UPSET_CHANCE as MAX_RECORD_UPSET_CHANCE,
)
from lib.records import (
    MIN_MATCHES as MIN_RANKED_MATCHES,
)
from lib.series import rate_minimum, series_records, series_slug
from lib.serve_points import (
    MIN_LIST_POINTS,
    MIN_PLAYER_POINTS,
    SERVE_KINDS,
    average_serve_rate,
    qualified_servers,
    serve_points,
)
from lib.serve_ratings import serve_ratings
from lib.set_scores import set_scores
from lib.standings import Standing, list_standings, rating_standings
from lib.strength import (
    MIN_STRENGTH_MATCHES,
    competition_strength,
    strength_period,
)
from lib.strongest import rated_categories, strongest_by_unit
from lib.surprises import MIN_MEETINGS, pair_surprises
from lib.unit_totals import unit_totals
from lib.years import (
    MIN_MATCHES as MIN_YEAR_MATCHES,
)
from lib.years import (
    in_year,
    most_titles,
    player_years,
    rated_years,
)

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
OUTPUT_DIR = APP_DIR.parent / "web" / "public" / "data"

# The game "Guess the winner" is off the site for now. web/README.md says how to bring
# it back.
WITH_GUESS_GAME = False

# Export every rated player (1+ matches) so the web page's Matches played
# slider can go all the way down to 1 (defaulting to 5 in the UI).
MIN_MATCHES = 1
TREND_DAYS = 90

Gender = Literal["men", "women"]
GENDERS: tuple[Gender, ...] = ("men", "women")

# Accuracy on the About page: favourites grouped by win chance, 50-60% and so on.
ACCURACY_BAND = 10


# Host country names in dim_events -> flagcdn codes, for the About page.
HOST_ISO2: dict[str, str] = {
    "Algeria": "dz",
    "Angola": "ao",
    "Argentina": "ar",
    "Australia": "au",
    "Austria": "at",
    "Barbados": "bb",
    "Botswana": "bw",
    "Brazil": "br",
    "Bulgaria": "bg",
    "Cameroon": "cm",
    "Chile": "cl",
    "China": "cn",
    "Colombia": "co",
    "Congo": "cg",
    "Costa Rica": "cr",
    "Croatia": "hr",
    "Cuba": "cu",
    "Czechia": "cz",
    "DR Congo": "cd",
    "Djibouti": "dj",
    "Dominican Republic": "do",
    "Ecuador": "ec",
    "El Salvador": "sv",
    "England": "gb-eng",
    "Ethiopia": "et",
    "Finland": "fi",
    "France": "fr",
    "Germany": "de",
    "Ghana": "gh",
    "Greece": "gr",
    "Guatemala": "gt",
    "Guinea": "gn",
    "Guyana": "gy",
    "Hong Kong, China": "hk",
    "Hungary": "hu",
    "India": "in",
    "Iraq": "iq",
    "Italy": "it",
    "Japan": "jp",
    "Jordan": "jo",
    "Kazakhstan": "kz",
    "Kenya": "ke",
    "Korea Republic": "kr",
    "Kosovo": "xk",
    "Laos": "la",
    "Lebanon": "lb",
    "Libya": "ly",
    "Macao, China": "mo",
    "Madagascar": "mg",
    "Mexico": "mx",
    "Mongolia": "mn",
    "Morocco": "ma",
    "Namibia": "na",
    "Nepal": "np",
    "New Caledonia": "nc",
    "New Zealand": "nz",
    "Nigeria": "ng",
    "North Macedonia": "mk",
    "Oman": "om",
    "Papua New Guinea": "pg",
    "Paraguay": "py",
    "Peru": "pe",
    "Philippines": "ph",
    "Poland": "pl",
    "Portugal": "pt",
    "Qatar": "qa",
    "Russia": "ru",
    "Rwanda": "rw",
    "Saudi Arabia": "sa",
    "Singapore": "sg",
    "Slovak Republic": "sk",
    "Slovenia": "si",
    "Solomon Islands": "sb",
    "South Africa": "za",
    "Spain": "es",
    "Sweden": "se",
    "Switzerland": "ch",
    "Thailand": "th",
    "Togo": "tg",
    "Tunisia": "tn",
    "Türkiye": "tr",
    "Uganda": "ug",
    "Ukraine": "ua",
    "United Kingdom": "gb",
    "USA": "us",
    "Uzbekistan": "uz",
    "Venezuela": "ve",
    "Zimbabwe": "zw",
}

# WTT event types that need a plainer name. The series keep their "WTT ": "Champions"
# alone sounds like the winners of an event.
WTT_COMPETITIONS: dict[str, str] = {
    "Continental": "Continental Championships",
    "ITTF International Open": "International Open",
    "Other Events and Multi Sport Games": "Other events",
    "Singles World Cup": "World Cup",
    "World Mixed Team Championships": "Mixed Team World Cup",
    "WTTC": "World Championships",
}

# League competitions that need a plainer name.
LEAGUE_COMPETITIONS: dict[str, str] = {
    "1. Bundesliga": "Bundesliga",
    "DTTB-Pokal": "German Cup",
}

_PRESENTED_BY = re.compile(r"\s+presented\s+by\s.*$", re.IGNORECASE)
_KEEP_CAPITALS = frozenset({"ITTF", "WTT", "CCB"})


def _event_label(name: str) -> str:
    """The name of an event without its sponsors, and not all in capitals.

    Short names such as "TTBL 2026-2027" are left as they are.
    """
    label = _PRESENTED_BY.sub("", name).strip()
    words = label.split()
    if not label.isupper() or len(words) <= 3:
        return label
    text = " ".join(w if w in _KEEP_CAPITALS else w.capitalize() for w in words)
    return text.replace(" And ", " and ")


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def _before(first: float, second: float) -> list[int]:
    """The ratings of two players before a match, as whole numbers.

    Rounded as the pages round a rating with one decimal, so a player's rating after one
    match and before the next is the same number.
    """
    return [math.floor(round(rating, 1) + 0.5) for rating in (first, second)]


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _month(value: date) -> str:
    """The month as in the file name and in the address of the page: "2024-05"."""
    return f"{value:%Y-%m}"


def player_lists(rows: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """One list per field of ``leaderboard_rows``, all in rating order.

    ``web/src/data/load.ts`` turns them back into one object per player.
    """
    return {name: [row[name] for row in rows] for name in rows[0]} if rows else {}


def leaderboard_rows(leaderboard: pl.DataFrame) -> list[dict[str, Any]]:
    """Turn a leaderboard frame into small JSON-ready rows.

    ``player_sk`` becomes a string: it can be larger than 2**53, which
    JavaScript numbers cannot hold exactly. Placeholder photos (data URIs)
    become ``None``, because the web page has its own placeholder files.
    """
    rows: list[dict[str, Any]] = []
    for row in leaderboard.iter_rows(named=True):
        photo = row["photo_url"]
        rows.append(
            {
                "rank": row["rank"],
                "player_sk": str(row["player_sk"]),
                "name": row["player_name"],
                "org": row["org"] or None,
                "country": row["country_name"],
                "continent": row["continent"],
                "flag_url": row["flag_url"],
                "photo_url": None if not photo or photo.startswith("data:") else photo,
                "rating": _round(row["rating"]),
                "rd": _round(row["rd"]),
                "trend": _round(row["trend_delta"]),
                "peak_rating": _round(row["peak_rating"]),
                "peak_date": _iso(row["peak_date"]),
                "matches": row["matches"],
                "wins": row["wins"],
                "losses": row["losses"],
                "win_pct": _round(row["win_pct"]),
                "style": row["style"],
                "grip": row["grip"],
                "hand": row["hand"],
                "age": row["age"],
                "last_match_date": _iso(row["last_match_date"]),
            }
        )
    return rows


def build_payload(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Build the full leaderboard.json payload for both genders."""
    payload: dict[str, Any] = {
        "snapshot": snapshot,
        "min_matches": MIN_MATCHES,
        "trend_days": TREND_DAYS,
        "months": [_month(end) for end in past_months(ratings)],
    }
    for gender in GENDERS:
        leaderboard = build_glicko_leaderboard(
            ratings,
            players,
            gender=gender,
            max_rd=None,
            min_matches=MIN_MATCHES,
            trend_days=TREND_DAYS,
        )
        latest = leaderboard["last_match_date"].drop_nulls().max()
        payload[gender] = {
            "latest_match_date": _iso(latest) if isinstance(latest, date) else None,
            "players": leaderboard_rows(leaderboard),
        }
    return payload


def month_lists(board: pl.DataFrame) -> dict[str, list[Any]]:
    """One list per field, all in rating order, from ``month_leaderboards``.

    The first item of every list is the first player, and so on. That makes a file
    less than half as big as one object per player. The rounding is the same as in
    ``leaderboard_rows``, so a number never differs between the two.
    """
    return {
        "player_sk": [str(sk) for sk in board["player_sk"].to_list()],
        **{
            name: [_round(value) for value in board[column].to_list()]
            for name, column in (
                ("rating", "rating"),
                ("rd", "rd"),
                ("trend", "trend_delta"),
                ("peak_rating", "peak_rating"),
                ("win_pct", "win_pct"),
            )
        },
        **{name: board[name].to_list() for name in ("matches", "wins", "losses")},
        **{
            name: [_iso(value) for value in board[name].to_list()]
            for name in ("peak_date", "last_match_date")
        },
    }


def write_months(
    ratings: pl.DataFrame, players: pl.DataFrame, *, output_dir: Path | None = None
) -> None:
    """Write one months/<YYYY-MM>.json per past month and prune stale files."""
    month_dir = (output_dir or OUTPUT_DIR) / "months"
    month_dir.mkdir(parents=True, exist_ok=True)
    ends = past_months(ratings)
    men, women = (
        month_leaderboards(
            ratings,
            players,
            ends,
            gender=gender,
            min_matches=MIN_MATCHES,
            trend_days=TREND_DAYS,
        )
        for gender in GENDERS
    )
    total_bytes = 0
    for (end, men_board), (_, women_board) in zip(men, women, strict=True):
        path = month_dir / f"{_month(end)}.json"
        payload = {
            "month": _month(end),
            "end": _iso(end),
            "men": month_lists(men_board),
            "women": month_lists(women_board),
        }
        path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        total_bytes += path.stat().st_size
    expected_names = {f"{_month(end)}.json" for end in ends}
    stale = [f for f in month_dir.glob("*.json") if f.name not in expected_names]
    for file in stale:
        file.unlink()
    logger.info(
        "Wrote %d month files to %s (%.1f MB in total, removed %d stale)",
        len(ends),
        month_dir,
        total_bytes / 1024 / 1024,
        len(stale),
    )


def build_histories(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    team_results: pl.DataFrame,
    kinds: pl.DataFrame,
    sets: pl.DataFrame,
    player_sks: list[int],
) -> dict[str, list[dict[str, Any]]]:
    """Return each player's match-by-match rating history, keyed by player_sk text.

    Points are in match order, as ``build_player_rating_history`` sorts them.
    ``league`` and ``team`` are for the win rates on the player details page.
    ``match_rd`` is the higher of the two players' RDs before the match. That page
    uses it to leave out surprises where a rating was still uncertain.

    Singles inside a team match also get ``team_match`` (the same number for every
    singles match of one team match, so the page can count it once) and
    ``team_result`` (did this player's team win it: W, L, D or null).

    ``kinds`` (``match_kinds``) says which lists of the page "Best against" a match
    counts for. ``deuce`` is the games at deuce: won, then played. ``sets``
    (``set_scores``) is the points of each set, and ``table`` the brand of the table,
    known for WTT events. All four are left out where there is nothing to say.
    """
    match_rds = ratings.select(
        "match_sk", pl.max_horizontal("p1_pre_rd", "p2_pre_rd").alias("match_rd")
    )
    team_sides = (
        matches.select("match_sk", "p1_player_sk")
        .join(team_results, on="match_sk", how="inner")
        .with_columns(
            pl.struct("event_sk", "parent_document_code")
            .rank("dense")
            .alias("team_match")
        )
        .select(
            "match_sk", "p1_player_sk", "team_match", "p1_team_result", "p2_team_result"
        )
    )
    history = (
        build_player_rating_history(ratings, players, events, matches, player_sks)
        .join(
            matches.select("match_sk", "source_system", "is_team_rubber"),
            on="match_sk",
            how="left",
            maintain_order="left",
        )
        .join(match_rds, on="match_sk", how="left", maintain_order="left")
        .join(team_sides, on="match_sk", how="left", maintain_order="left")
        .join(kinds, on=["match_sk", "player_sk"], how="left", maintain_order="left")
        .join(sets, on=["match_sk", "player_sk"], how="left", maintain_order="left")
        .join(
            events.select("event_sk", "table_sponsor", "event_type", "event_tier_name"),
            on="event_sk",
            how="left",
            maintain_order="left",
        )
    )
    histories: dict[str, list[dict[str, Any]]] = {}
    for row in history.iter_rows(named=True):
        point = {
            "date": _iso(row["rating_date"]),
            "rating": _round(row["post_rating"]),
            "rd": _round(row["post_rd"]),
            "delta": _round(row["rating_delta"]),
            "result": row["result"],
            "score": row["score"],
            "opponent": row["opponent_name"],
            "opponent_org": row["opponent_org"] or None,
            "opponent_sk": str(row["opponent_player_sk"]),
            "event": _event_label(row["event_name"]),
            "event_sk": str(row["event_sk"]),
            "league": row["source_system"],
            "competition": competition_name(
                row["source_system"], row["event_type"], row["event_tier_name"]
            ),
            "team": row["is_team_rubber"],
            "round": row["round_code"],
            "expected_win": _round(row["expected_win_prob"], 3),
            "match_rd": _round(row["match_rd"]),
            "before": _before(row["pre_rating"], row["opponent_pre_rating"]),
        }
        if row["team_match"] is not None:
            is_p1 = row["player_sk"] == row["p1_player_sk"]
            point["team_match"] = row["team_match"]
            point["team_result"] = row["p1_team_result" if is_p1 else "p2_team_result"]
        if row["kinds"]:
            point["kinds"] = row["kinds"]
        if row["deuce_played"]:
            point["deuce"] = [row["deuce_won"], row["deuce_played"]]
        if row["sets"]:
            point["sets"] = row["sets"]
        if row["table_sponsor"]:
            point["table"] = row["table_sponsor"]
        histories.setdefault(str(row["player_sk"]), []).append(point)
    return histories


def build_clutch(
    matches: pl.DataFrame, games: pl.DataFrame, ratings: pl.DataFrame
) -> dict[str, dict[str, dict[str, Any]]]:
    """Finals, deciding games and games at deuce, keyed by player_sk text and kind.

    Counts, so the page works out the percentages. A kind the player never played
    is left out.
    """
    records = clutch_records(matches, games).join(
        clutch_expected(matches, games, ratings),
        on=["gender_category", "player_sk", "kind"],
    )
    clutch: dict[str, dict[str, dict[str, Any]]] = {}
    for row in records.iter_rows(named=True):
        clutch.setdefault(str(row["player_sk"]), {})[row["kind"]] = {
            "played": row["played"],
            "won": row["won"],
            "expected": _round(row["expected"], 2),
            "other_played": row["other_played"],
            "other_won": row["other_won"],
        }
    return clutch


def build_serves(serves: pl.DataFrame) -> dict[str, dict[str, Any]]:
    """Points on serve and when receiving, keyed by player_sk text.

    Only of players with enough points of both. ``average`` is what the one who
    serves wins of all points of the men or women, to compare with.
    """
    average = {gender: average_serve_rate(serves, gender) for gender in GENDERS}
    enough = serves.filter(
        pl.min_horizontal(f"{kind}_played" for kind in SERVE_KINDS) >= MIN_PLAYER_POINTS
    )
    return {
        str(row["player_sk"]): {
            "matches": row["matches"],
            "serve": [row["serve_won"], row["serve_played"]],
            "receive": [row["receive_won"], row["receive_played"]],
            "average": average[row["gender_category"]],
        }
        for row in enough.iter_rows(named=True)
    }


def surprise_rows(
    surprises: pl.DataFrame, players: pl.DataFrame
) -> list[dict[str, Any]]:
    """Turn ``pair_surprises`` rows into JSON-ready rows, in the same order.

    Each row is turned so that player A is the one who did better than
    Glicko-2 expected, so the page can say "A beat B 5-0, expected 2.4".
    """
    names = dict(
        zip(
            players["player_sk"].cast(pl.Int64).to_list(),
            players["player_name"].to_list(),
            strict=True,
        )
    )
    rows: list[dict[str, Any]] = []
    for row in surprises.iter_rows(named=True):
        flip = row["wins_a"] < row["expected_a"]
        a, b = ("b", "a") if flip else ("a", "b")
        z = row["z"]
        rows.append(
            {
                "rank": row["surprise_rank"],
                "a_sk": str(row[f"player_{a}_sk"]),
                "a_name": names.get(row[f"player_{a}_sk"]) or "Unknown Player",
                "b_sk": str(row[f"player_{b}_sk"]),
                "b_name": names.get(row[f"player_{b}_sk"]) or "Unknown Player",
                "meetings": row["meetings"],
                "wins_a": row[f"wins_{a}"],
                "wins_b": row[f"wins_{b}"],
                "no_winner": row["no_winner"],
                # Shown with one decimal. With only two here, rounding twice gave
                # another number than the page works out from the histories.
                "expected_a": _round(row[f"expected_{a}"], 4),
                "expected_b": _round(row[f"expected_{b}"], 4),
                "chance": _round(row["chance"], 6),
                "z": None if z is None else _round(-z if flip else z, 2),
                "last_meeting": _iso(row["last_meeting_date"]),
            }
        )
    return rows


def build_surprises(ratings: pl.DataFrame, players: pl.DataFrame) -> dict[str, Any]:
    """Build the surprises.json payload: rarest records first, per gender."""
    surprises = pair_surprises(ratings, min_meetings=MIN_MEETINGS)
    payload: dict[str, Any] = {"min_meetings": MIN_MEETINGS}
    for gender in GENDERS:
        payload[gender] = surprise_rows(
            surprises.filter(pl.col("gender_category") == gender), players
        )
    return payload


# These count as one league: the same competition can come from two of them.
WTT_SOURCES = ("wtt", "results_ittf", "multisport")


def competition_name(source: str, event_type: str, tier: str | None) -> str:
    """Short name for the kind of event, e.g. "WTT Feeder" or "Champions League".

    The leagues list men and women as two competitions. They share one name
    here, because the page counts men and women side by side anyway.
    """
    if source in WTT_SOURCES:
        return WTT_COMPETITIONS.get(event_type, event_type)
    name = (tier or event_type).removeprefix("ETTU ")
    for gender in (
        " Women",
        " Men",
        " Damen",
        " Herren",
        " Kobiet",
        " Masculina",
        " Femenina",
    ):
        name = name.removesuffix(gender)
    return LEAGUE_COMPETITIONS.get(name, name)


def build_accuracy(ratings: pl.DataFrame) -> dict[str, Any]:
    """Compare the favourite's win chance before each match with what happened.

    The chance comes from ratings made of earlier matches only, so no match helps
    to predict itself. All matches count, also those where a rating was still
    uncertain. Left out are matches with no winner, and matches with no favourite
    because both players had the same chance (mostly two new players).
    """
    chance = pl.col("p1_expected_win_prob")
    scored = ratings.filter((pl.col("p1_actual_score") != 0.5) & (chance != 0.5))
    favourites = scored.select(
        pl.max_horizontal(chance, 1 - chance).alias("chance"),
        pl.when(chance > 0.5)
        .then(pl.col("p1_actual_score"))
        .otherwise(1 - pl.col("p1_actual_score"))
        .alias("won"),
    ).with_columns(
        ((pl.col("chance") * 100) // ACCURACY_BAND * ACCURACY_BAND)
        .clip(50, 100 - ACCURACY_BAND)
        .cast(pl.Int64)
        .alias("from")
    )
    sums = (
        pl.len().alias("matches"),
        (pl.col("chance").mean() * 100).round(1).alias("expected"),
        (pl.col("won").mean() * 100).round(1).alias("won"),
    )
    return {
        **favourites.select(*sums).row(0, named=True),
        "left_out": ratings.height - scored.height,
        "bands": [
            {"to": row["from"] + ACCURACY_BAND, **row}
            for row in favourites.group_by("from")
            .agg(*sums)
            .sort("from")
            .iter_rows(named=True)
        ],
    }


def _event_facts(row: dict[str, Any]) -> dict[str, Any]:
    """What about.json and the file of an event both say about it, from dim_events."""
    country = row["country"]
    iso = HOST_ISO2.get(country) if country else None
    if country and iso is None:
        logger.warning("No flag for host country %r: add it to HOST_ISO2", country)
    return {
        "event_sk": str(row["event_sk"]),
        "name": _event_label(row["event_name"]),
        "league": row["source_system"],
        "competition": competition_name(
            row["source_system"], row["event_type"], row["event_tier_name"]
        ),
        "start": _iso(row["start_date"]),
        "end": _iso(row["end_date"]),
        "city": row["city"],
        "country": country,
        "iso": iso,
    }


def build_about(
    matches: pl.DataFrame,
    events: pl.DataFrame,
    ratings: pl.DataFrame,
    games: pl.DataFrame,
    serves: pl.DataFrame,
) -> dict[str, Any]:
    """Build the about.json payload: one row per event, newest first, plus totals.

    Only events with senior singles matches are listed. The page adds up its
    own totals per league, so those can never disagree with the event list.
    Only rated matches count, as in ``build_accuracy``: no walkovers, for example.
    """
    counts = (
        matches.filter("is_rating_eligible")
        .group_by("event_sk")
        .agg(
            (pl.col("gender_category") == "men").sum().alias("men"),
            (pl.col("gender_category") == "women").sum().alias("women"),
        )
    )
    played = events.join(counts, on="event_sk", how="inner").sort(
        ["start_date", "event_name"], descending=[True, False]
    )
    rows = [
        {**_event_facts(row), "men": row["men"], "women": row["women"]}
        for row in played.iter_rows(named=True)
    ]
    rated = pl.concat(
        [
            ratings.select("gender_category", pl.col(f"{side}_player_sk").alias("sk"))
            for side in ("p1", "p2")
        ]
    ).unique()
    latest = ratings["rating_date"].max()
    years = yearly_coverage(ratings, games, serves)
    return {
        "latest_match_date": _iso(latest) if isinstance(latest, date) else None,
        "years": {
            gender: [
                {
                    "year": row["year"],
                    "first": _iso(row["first"]),
                    "last": _iso(row["last"]),
                    "matches": row["matches"],
                    "set_scores": row["set_scores"],
                    "every_point": row["every_point"],
                }
                for row in years.filter(pl.col("gender_category") == gender).iter_rows(
                    named=True
                )
            ]
            for gender in GENDERS
        },
        "rated_players": {
            gender: rated.filter(pl.col("gender_category") == gender).height
            for gender in GENDERS
        },
        "accuracy": build_accuracy(ratings),
        "series": {
            name: series_slug(name)
            for name in sorted({row["competition"] for row in rows})
        },
        "events": rows,
    }


def _competitions(events: pl.DataFrame) -> pl.DataFrame:
    """The league and the competition of each event."""
    return pl.DataFrame(
        [
            {
                "event_sk": row["event_sk"],
                "league": "wtt"
                if row["source_system"] in WTT_SOURCES
                else row["source_system"],
                "competition": competition_name(
                    row["source_system"], row["event_type"], row["event_tier_name"]
                ),
            }
            for row in events.iter_rows(named=True)
        ],
        schema={"event_sk": pl.Int64, "league": pl.String, "competition": pl.String},
    )


def build_leagues(ratings: pl.DataFrame, events: pl.DataFrame) -> dict[str, Any]:
    """Build leagues.json: the strength of each competition, strongest first."""
    competitions = _competitions(events)
    start, end = strength_period(ratings)
    strength = competition_strength(ratings, competitions)
    return {
        "from": _iso(start),
        "to": _iso(end),
        "max_rd": MAX_RD,
        "min_matches": MIN_STRENGTH_MATCHES,
        **{
            gender: [
                {
                    "league": row["league"],
                    "competition": row["competition"],
                    "matches": row["matches"],
                    "played": row["played"],
                    "players": row["players"],
                    "match_average": _round(row["match_average"]),
                    "average": _round(row["average"]),
                    "lowest": _round(row["lowest"]),
                    "highest": _round(row["highest"]),
                }
                for row in strength.filter(
                    pl.col("gender_category") == gender
                ).iter_rows(named=True)
            ]
            for gender in GENDERS
        },
    }


def _person_lookup(
    players: pl.DataFrame, listed: list[dict[str, Any]]
) -> Callable[[int], dict[str, Any]]:
    """A function that gives the name, flag and photo of a player.

    ``listed`` are the leaderboard rows. The rest comes from there, so a page does
    not have to download the whole leaderboard for it.
    """
    by_sk = {row["player_sk"]: row for row in listed}
    names = dict(
        zip(
            players["player_sk"].cast(pl.Int64).to_list(),
            players["player_name"].to_list(),
            strict=True,
        )
    )

    def person(player_sk: int) -> dict[str, Any]:
        row = by_sk.get(str(player_sk), {})
        return {
            "player_sk": str(player_sk),
            "name": row.get("name") or names.get(player_sk) or "Unknown Player",
            "flag_url": row.get("flag_url"),
            "photo_url": row.get("photo_url"),
        }

    return person


def _event_names(events: pl.DataFrame) -> dict[int, str]:
    """The name of each event, as the pages show it."""
    return {
        event_sk: _event_label(name)
        for event_sk, name in events.select("event_sk", "event_name").iter_rows()
    }


def _sets(row: dict[str, Any]) -> str | None:
    """The winner's sets first, e.g. "4-1"."""
    if row["sets_won"] is None or row["sets_lost"] is None:
        return None
    return f"{row['sets_won']}-{row['sets_lost']}"


def _upset_rows(
    upset_wins: pl.DataFrame,
    gender: Gender,
    person: Callable[[int], dict[str, Any]],
    event_names: dict[int, str],
) -> list[dict[str, Any]]:
    """Turn ``upsets`` rows of one gender into JSON-ready rows, in the same order."""
    return [
        {
            "winner": person(row["winner_sk"]),
            "loser": person(row["loser_sk"]),
            "chance": _round(row["chance"], 4),
            "score": _sets(row),
            "before": _before(row["winner_rating"], row["loser_rating"]),
            "date": _iso(row["rating_date"]),
            "event": event_names[row["event_sk"]],
        }
        for row in upset_wins.filter(pl.col("gender_category") == gender).iter_rows(
            named=True
        )
    ]


def _period_record(row: dict[str, Any]) -> dict[str, Any]:
    """The numbers of one row of ``player_records``, with the ratings if known."""
    entry = {key: row[key] for key in ("matches", "wins", "losses")}
    if row["rating_before"] is not None:
        entry["before"] = _round(row["rating_before"])
        entry["after"] = _round(row["rating_after"])
    return entry


def build_recent(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the recent.json payload. ``listed`` are the leaderboard rows."""
    start, end = period(ratings)
    person = _person_lookup(players, listed)
    event_names = _event_names(events)
    recent = ratings.filter(pl.col("rating_date") >= start)
    payload: dict[str, Any] = {
        "from": _iso(start),
        "to": _iso(end),
        "days": PERIOD_DAYS,
        "max_rd": MAX_RD,
        "min_matches": MIN_RECENT_MATCHES,
        "max_upset_chance": MAX_UPSET_CHANCE,
        "matches": recent.height,
        "players": pl.concat(
            [recent["p1_player_sk"], recent["p2_player_sk"]]
        ).n_unique(),
    }
    regulars = player_records(recent, start)
    surprises = upsets(ratings, matches, start)
    for gender in GENDERS:
        payload[gender] = {
            "players": [
                {"player": person(row["player_sk"]), **_period_record(row)}
                for row in regulars.filter(
                    pl.col("gender_category") == gender
                ).iter_rows(named=True)
            ],
            "upsets": _upset_rows(surprises, gender, person, event_names),
        }

    titles: dict[int, dict[str, Any]] = {}
    won = singles_titles(matches, events, start, end).join(
        winner_odds(ratings), on="match_sk", how="left", maintain_order="left"
    )
    for row in won.iter_rows(named=True):
        event = titles.setdefault(
            row["event_sk"],
            {
                "event": event_names[row["event_sk"]],
                "event_sk": str(row["event_sk"]),
                "start": _iso(row["start_date"]),
                "end": _iso(row["end_date"]),
                "city": row["city"],
                "iso": HOST_ISO2.get(row["country"] or ""),
                "men": None,
                "women": None,
            },
        )
        event[row["gender_category"]] = {
            "winner": person(row["winner_sk"]),
            "loser": person(row["loser_sk"]),
            "score": _sets(row),
            # A final that was not played to the end has no rating.
            **(
                {}
                if row["winner_rating"] is None
                else {
                    "chance": _round(row["winner_chance"], 4),
                    "before": _before(row["winner_rating"], row["loser_rating"]),
                }
            ),
        }
    payload["titles"] = list(titles.values())
    return payload


def build_records(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the records.json payload. ``listed`` are the leaderboard rows."""
    person = _person_lookup(players, listed)
    event_names = _event_names(events)
    first, last = ratings["rating_date"].min(), ratings["rating_date"].max()
    if not isinstance(first, date) or not isinstance(last, date):
        raise ValueError("ratings has no dated matches")

    highest = highest_ratings(ratings)
    spells = number_ones(ratings)
    title_wins = unlikely_titles(matches, ratings, players, events)
    upset_wins = upsets(ratings, matches, first, max_chance=MAX_RECORD_UPSET_CHANCE)
    streaks = {
        "streaks": longest_streaks(ratings, "win"),
        "losing_streaks": longest_streaks(ratings, "loss"),
    }

    payload: dict[str, Any] = {
        "from": _iso(first),
        "to": _iso(last),
        "number_one_since": _iso(NUMBER_ONE_SINCE),
        "max_rd": MAX_RD,
        "max_upset_chance": MAX_RECORD_UPSET_CHANCE,
        "min_streak": MIN_STREAK,
    }
    for gender in GENDERS:
        own = pl.col("gender_category") == gender
        titles: dict[int, dict[str, Any]] = {}
        for row in title_wins.filter(own).iter_rows(named=True):
            title = titles.setdefault(
                row["title_rank"],
                {
                    "player": person(row["winner_player_sk"]),
                    "event": event_names[row["event_sk"]],
                    "event_sk": str(row["event_sk"]),
                    "date": _iso(row["final_date"]),
                    "major": row["is_major"],
                    "wtt": row["is_wtt"],
                    "wins": [],
                },
            )
            title["wins"].append(
                {
                    "round": row["round_code"],
                    "loser": person(row["loser_player_sk"]),
                    "score": _sets(row),
                    "chance": _round(row["chance"], 4),
                    "before": _before(row["winner_rating"], row["loser_rating"]),
                }
            )
        for title in titles.values():
            # From the rounded chances, as the page of the event does it: one number.
            title["chance"] = _round(
                math.prod(win["chance"] for win in title["wins"]), 8
            )
        best = highest.filter(own).row(0, named=True)
        payload[gender] = {
            "highest": {
                "player": person(best["player_sk"]),
                "rating": _round(best["rating"]),
                "date": _iso(best["rating_date"]),
            },
            "number_ones": [
                {
                    "player": person(row["player_sk"]),
                    "from": _iso(row["first_month"]),
                    "to": _iso(row["last_month"]),
                    "months": row["months"],
                }
                for row in spells.filter(own).iter_rows(named=True)
            ],
            "titles": list(titles.values()),
            "upsets": _upset_rows(upset_wins, gender, person, event_names),
            **{
                name: [
                    {
                        "player": person(row["player_sk"]),
                        "length": row["length"],
                        "from": _iso(row["start"]),
                        "to": _iso(row["end"]),
                        "ended_by": None
                        if row["ended_by_sk"] is None
                        else {
                            key: person(row["ended_by_sk"])[key]
                            for key in ("player_sk", "name")
                        },
                    }
                    for row in found.filter(own).iter_rows(named=True)
                ]
                for name, found in streaks.items()
            },
        }
    return payload


def build_guess(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the guess.json payload. ``listed`` are the leaderboard rows.

    Most players are in many matches, so names and photos are in a list of their own.
    """
    person = _person_lookup(players, listed)
    event_names = _event_names(events)
    found = guess_matches(matches, ratings, events)
    player_sks = pl.concat([found["a_sk"], found["b_sk"]]).unique().sort()
    return {
        "players": {str(sk): person(sk) for sk in player_sks.to_list()},
        "matches": [
            {
                "id": str(row["match_sk"]),
                "gender": row["gender_category"],
                "event": event_names[row["event_sk"]],
                "round": row["round_code"],
                "date": _iso(row["rating_date"]),
                "a": str(row["a_sk"]),
                "b": str(row["b_sk"]),
                # As shown. With more decimals, 36% and 65% could stand side by side.
                "chance_a": _round(row["chance_a"], 2),
                "winner": row["winner"],
                "score": _sets(row),
            }
            for row in found.iter_rows(named=True)
        ],
    }


def build_best(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    matches: pl.DataFrame,
    games: pl.DataFrame,
    serves: pl.DataFrame,
    match_serves: pl.DataFrame,
    category_ratings: pl.DataFrame | None,
    unit_ratings: dict[Unit, pl.DataFrame],
    listed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the best.json payload. ``listed`` are the leaderboard rows.

    ``category_ratings`` is None as long as ``make app-refresh`` has not made that file.
    The page then has no tab "Strongest" for deciding sets and deuce.

    Many players are on more than one list, so names and photos are in a list of
    their own.
    """
    person = _person_lookup(players, listed)
    qualified = pl.concat(
        [
            qualified_players(matches, games, players, ratings),
            qualified_servers(serves, unit_ratings["points"]),
        ],
        how="vertical_relaxed",
    )
    strength: dict[tuple[str, str, int], dict[str, float]] = {}
    own_ratings = [matchup_ratings(qualified, matches, games, players, ratings)]
    if category_ratings is not None:
        # That file has finals too, by another method (ADR 0040).
        others = qualified.filter(~pl.col("kind").is_in(PERFORMANCE_KINDS))
        own_ratings.append(rated_categories(others, category_ratings, ratings))
    for row in pl.concat(own_ratings, how="vertical_relaxed").iter_rows(named=True):
        strength[row["gender_category"], row["kind"], row["player_sk"]] = {
            name: round(row[name]) for name in ("rating", "rd")
        }
    serving = serve_ratings(match_serves, players, unit_ratings["points"])
    for row in serving.iter_rows(named=True):
        strength[row["gender_category"], row["kind"], row["player_sk"]] = {
            name: row[name] for name in ("rating", "change", "change_rd")
        }
    minimums: dict[str, int] = {}
    minimums.update(MINIMUMS.items())
    minimums.update((kind, MIN_LIST_POINTS) for kind in SERVE_KINDS)
    shown: set[int] = set()

    def rows(found: pl.DataFrame) -> list[dict[str, Any]]:
        shown.update(found["player_sk"].to_list())
        return [
            {
                "player": str(row["player_sk"]),
                "played": row["vs_matches"],
                "won": row["vs_wins"],
                "rate": row["vs_win_pct"],
                "other_played": row["baseline_matches"],
                "other_rate": row["baseline_win_pct"],
                **({"own_group": True} if row["is_same_group"] else {}),
                **strength.get(
                    (row["gender_category"], row["kind"], row["player_sk"]), {}
                ),
            }
            for row in found.iter_rows(named=True)
        ]

    lists: dict[str, Any] = {}
    for kind, minimum in minimums.items():
        lists[kind] = {"minimum": minimum}
        for gender in GENDERS:
            lists[kind][gender] = rows(
                qualified.filter(
                    (pl.col("kind") == kind) & (pl.col("gender_category") == gender)
                )
            )
    units: dict[str, Any] = {}
    for unit, found in unit_ratings.items():
        units[unit] = {"minimum": MIN_RANKED_MATCHES}
        for gender in GENDERS:
            best = strongest_by_unit(found, players, unit=unit, gender=gender)
            shown.update(best["player_sk"].to_list())
            units[unit][gender] = [
                {
                    "player": str(row["player_sk"]),
                    "rating": round(row["rating"]),
                    "played": row["played"],
                    "won": row["won"],
                }
                for row in best.iter_rows(named=True)
            ]
    first = ratings["rating_date"].min()
    return {
        "from": _iso(first) if isinstance(first, date) else None,
        "active_days": ACTIVE_DAYS,
        "players": {str(sk): person(sk) for sk in sorted(shown)},
        "lists": lists,
        "units": units,
    }


def build_standings(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    unit_ratings: dict[Unit, pl.DataFrame],
    totals: dict[int, dict[Unit, dict[str, int]]],
    listed: list[dict[str, Any]],
    best: dict[str, Any],
) -> dict[int, dict[str, Standing]]:
    """Every rating of each player with its place, keyed by player_sk and kind.

    ``listed`` are the leaderboard rows and ``best`` is the best.json payload, so the
    places are those of the lists a visitor can open.
    """
    singles = {int(row["player_sk"]): (row["wins"], row["losses"]) for row in listed}
    kinds: dict[str, dict[int, Standing]] = {
        "match": rating_standings(ratings, players, singles)
    }
    for unit, rated in unit_ratings.items():
        records = {
            player: (total[unit]["won"], total[unit]["lost"])
            for player, total in totals.items()
            if unit in total
        }
        kinds[unit] = rating_standings(rated, players, records)
    for kind, lists in best["lists"].items():
        kinds[kind] = {}
        for gender in GENDERS:
            kinds[kind] |= list_standings(lists[gender])
    found: dict[int, dict[str, Standing]] = {}
    for kind, standings in kinds.items():
        for player, standing in standings.items():
            found.setdefault(player, {})[kind] = standing
    return found


def build_finals(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the finals.json payload. ``listed`` are the leaderboard rows.

    Many players are in more than one final, so names and photos are in a list of
    their own.
    """
    person = _person_lookup(players, listed)
    event_names = _event_names(events)
    found = singles_finals(matches, ratings)
    player_sks = pl.concat([found["winner_sk"], found["loser_sk"]]).unique().sort()
    first = ratings["rating_date"].min()
    return {
        "from": _iso(first) if isinstance(first, date) else None,
        "players": {str(sk): person(sk) for sk in player_sks.to_list()},
        "finals": [
            {
                "gender": row["gender_category"],
                "event": event_names[row["event_sk"]],
                "date": _iso(row["rating_date"]),
                "winner": str(row["winner_sk"]),
                "loser": str(row["loser_sk"]),
                "score": _sets(row),
                "chance": _round(row["chance"], 4),
                "before": _before(row["winner_rating"], row["loser_rating"]),
            }
            for row in found.iter_rows(named=True)
        ],
    }


def _title_rows(
    titles: pl.DataFrame, finals: pl.DataFrame, event_names: dict[int, str]
) -> list[dict[str, Any]]:
    """The winners of ``most_titles`` with each final they won in ``finals``."""
    won: dict[int, list[dict[str, Any]]] = {}
    for row in finals.iter_rows(named=True):
        won.setdefault(row["winner_sk"], []).append(
            {
                "event": event_names[row["event_sk"]],
                "event_sk": str(row["event_sk"]),
                "date": _iso(row["rating_date"]),
                "loser": str(row["loser_sk"]),
                "score": _sets(row),
                "chance": _round(row["chance"], 4),
                "before": _before(row["winner_rating"], row["loser_rating"]),
            }
        )
    return [
        {
            "player": str(row["player_sk"]),
            "finals": row["finals"],
            "won": won[row["player_sk"]],
        }
        for row in titles.iter_rows(named=True)
    ]


def _people_in(titles: list[dict[str, Any]], players: list[dict[str, Any]]) -> set[int]:
    """Everyone the page names: on the lists, or beaten in a final by one of them."""
    return {
        *(int(row["player"]) for row in [*titles, *players]),
        *(int(final["loser"]) for row in titles for final in row["won"]),
    }


def build_series(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Every tournament series with a rated match, keyed by the name of its file.

    ``listed`` are the leaderboard rows. A series can have more than one source: the
    Bundesliga of the men and of the women are two, for example.
    """
    person = _person_lookup(players, listed)
    event_names = _event_names(events)
    names = _competitions(events).select("event_sk", "competition")
    finals = singles_finals(matches, ratings).join(
        names, on="event_sk", maintain_order="left"
    )
    payload: dict[str, dict[str, Any]] = {}
    for (name,), played in ratings.join(names, on="event_sk").group_by("competition"):
        records = series_records(played)
        own_finals = finals.filter(pl.col("competition") == name)
        titles = most_titles(own_finals, records)
        people: set[int] = set()
        entry: dict[str, Any] = {
            "name": name,
            "min_matches": rate_minimum(records),
        }
        for gender in GENDERS:
            of_gender = pl.col("gender_category") == gender
            title_rows = _title_rows(titles.filter(of_gender), own_finals, event_names)
            rows = [
                {
                    "player": str(row["player_sk"]),
                    **{
                        key: row[key] for key in ("matches", "wins", "losses", "events")
                    },
                }
                for row in records.filter(of_gender).iter_rows(named=True)
            ]
            people |= _people_in(title_rows, rows)
            entry[gender] = {"titles": title_rows, "players": rows}
        entry["players"] = {str(sk): person(sk) for sk in sorted(people)}
        slug = series_slug(str(name))
        if slug in payload:
            raise ValueError(f"Two series would share the file {slug!r}")
        payload[slug] = entry
    return payload


def build_years(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the years.json payload. ``listed`` are the leaderboard rows.

    Many players are there in more than one year, so names and photos are in a list of
    their own.
    """
    person = _person_lookup(players, listed)
    event_names = _event_names(events)
    all_finals = singles_finals(matches, ratings)
    people: set[int] = set()

    years = []
    for year in rated_years(ratings):
        played = in_year(ratings, year)
        last_day = played["rating_date"].max()
        finals = in_year(all_finals, year)
        counts = match_counts(played)
        titles = most_titles(finals, counts)
        regulars = player_years(ratings, year)
        entry: dict[str, Any] = {
            "year": str(year),
            "to": _iso(last_day) if isinstance(last_day, date) else None,
            "matches": played.height,
            "players": counts["player_sk"].n_unique(),
            "finals": finals.height,
        }
        for gender in GENDERS:
            of_gender = pl.col("gender_category") == gender
            title_rows = _title_rows(titles.filter(of_gender), finals, event_names)
            rows = [
                {"player": str(row["player_sk"]), **_period_record(row)}
                for row in regulars.filter(of_gender).iter_rows(named=True)
            ]
            people |= _people_in(title_rows, rows)
            entry[gender] = {"titles": title_rows, "players": rows}
        years.append(entry)
    return {
        "min_matches": MIN_YEAR_MATCHES,
        "max_rd": MAX_RD,
        "players": {str(sk): person(sk) for sk in sorted(people)},
        "years": years,
    }


def build_events(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    sets: pl.DataFrame,
    listed: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Every event with a rated match, keyed by event_sk text.

    ``listed`` are the leaderboard rows. A league season has over 2,000 matches, so
    each match is a short list (the order is in web/src/data/schema.ts), and it
    names its two players by their place in the player list of the file.
    """
    person = _person_lookup(players, listed)
    sure = set(sure_players(ratings).iter_rows())
    payload: dict[int, dict[str, Any]] = {}
    places: dict[int, dict[int, int]] = {}

    def place(event_sk: int, player_sk: int) -> int:
        """The place of a player in the list of that event, added if new there."""
        found = places[event_sk]
        if player_sk not in found:
            found[player_sk] = len(found)
            payload[event_sk]["players"].append(
                {**person(player_sk), "sure": (event_sk, player_sk) in sure}
            )
        return found[player_sk]

    latest = ratings["rating_date"].max()
    rated = events.join(ratings.select("event_sk").unique(), on="event_sk", how="semi")
    for row in rated.iter_rows(named=True):
        places[row["event_sk"]] = {}
        payload[row["event_sk"]] = {
            **_event_facts(row),
            # As in the list of events: it ends after the newest match we have.
            "in_progress": row["end_date"] is not None and row["end_date"] > latest,
            "max_rd": MAX_RD,
            "players": [],
            "titles": dict.fromkeys(GENDERS),
            **{gender: [] for gender in GENDERS},
        }
    played = event_matches(matches, ratings).join(
        sets.rename({"player_sk": "first_sk"}),
        on=["match_sk", "first_sk"],
        how="left",
        maintain_order="left",
    )
    for row in played.iter_rows(named=True):
        event_sk = row["event_sk"]
        payload[event_sk][row["gender_category"]].append(
            [
                _iso(row["rating_date"]),
                row["round_code"],
                int(row["is_team_rubber"]),
                place(event_sk, row["first_sk"]),
                place(event_sk, row["second_sk"]),
                int(row["is_draw"]),
                _sets(row),
                _round(row["chance"], 4),
                _round(row["first_change"]),
                _round(row["second_change"]),
                int(row["is_sure"]),
                row["sets"],
                *_before(row["first_rating"], row["second_rating"]),
            ]
        )
    for row in all_singles_titles(matches, events).iter_rows(named=True):
        event_sk = row["event_sk"]
        if event_sk in payload:
            payload[event_sk]["titles"][row["gender_category"]] = {
                "winner": place(event_sk, row["winner_sk"]),
                "loser": place(event_sk, row["loser_sk"]),
                "score": _sets(row),
            }
    return {str(event_sk): event for event_sk, event in payload.items()}


def write_folder(
    name: str, files: dict[str, dict[str, Any]], *, output_dir: Path | None = None
) -> None:
    """Write one <name>/<key>.json file per entry and prune stale files."""
    folder = (output_dir or OUTPUT_DIR) / name
    folder.mkdir(parents=True, exist_ok=True)
    stale = [path for path in folder.glob("*.json") if path.stem not in files]
    for path in stale:
        path.unlink()
    sizes: list[int] = []
    for key, content in files.items():
        text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
        path = folder / f"{key}.json"
        path.write_text(text, encoding="utf-8")
        sizes.append(path.stat().st_size)
    logger.info(
        "Wrote %d files to %s (%.1f MB in total, largest %.0f KB, removed %d stale)",
        len(files),
        folder,
        sum(sizes) / 1024 / 1024,
        max(sizes, default=0) / 1024,
        len(stale),
    )


def build_consistency(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    listed: list[dict[str, Any]],
    consistency_stats: pl.DataFrame | None = None,
) -> dict[str, Any]:
    """Build the consistency.json payload. ``listed`` are the leaderboard rows.

    Only active players with enough sure matches appear, steadiest first.
    """
    stats = (
        player_consistency(ratings, players)
        if consistency_stats is None
        else consistency_stats
    )
    person = _person_lookup(players, listed)
    shown: set[int] = set()
    boards: dict[str, list[dict[str, Any]]] = {}
    for gender in GENDERS:
        board = consistency_leaderboard(stats, gender=gender)
        shown.update(int(sk) for sk in board["player_sk"].to_list())
        boards[gender] = [
            {"player": str(row["player_sk"]), **consistency_row(row)}
            for row in board.iter_rows(named=True)
        ]
    return {
        "active_days": ACTIVE_DAYS,
        "min_matches": MIN_CONSISTENCY_MATCHES,
        "max_rd": int(MAX_RD),
        "prior_variance": PRIOR_VARIANCE,
        "players": {str(sk): person(sk) for sk in sorted(shown)},
        **boards,
    }


def build_distributions(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    unit_ratings: dict[Unit, pl.DataFrame],
    best: dict[str, Any],
    consistency_stats: pl.DataFrame,
) -> dict[str, Any]:
    """Build the distributions.json payload for all 12 metrics per gender."""
    return build_rating_distributions(
        ratings, players, unit_ratings, best, consistency_stats
    )


def write_histories(
    histories: dict[str, list[dict[str, Any]]],
    clutch: dict[str, dict[str, dict[str, Any]]] | None = None,
    serves: dict[str, dict[str, Any]] | None = None,
    standings: dict[int, dict[str, Standing]] | None = None,
    totals: dict[int, dict[Unit, dict[str, int]]] | None = None,
    consistency: dict[int, dict[str, Any]] | None = None,
    *,
    output_dir: Path | None = None,
) -> None:
    """Write one history/<player_sk>.json file per player and prune stale files."""
    history_dir = (output_dir or OUTPUT_DIR) / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    expected_names = {f"{player_sk}.json" for player_sk in histories}
    removed = 0
    for stale in history_dir.glob("*.json"):
        if stale.name not in expected_names:
            stale.unlink()
            removed += 1
    total_bytes = 0
    for player_sk, points in histories.items():
        path = history_dir / f"{player_sk}.json"
        history: dict[str, Any] = {"player_sk": player_sk, "points": points}
        if clutch and player_sk in clutch:
            history["clutch"] = clutch[player_sk]
        if serves and player_sk in serves:
            history["serves"] = serves[player_sk]
        if standings and int(player_sk) in standings:
            history["standings"] = standings[int(player_sk)]
        if totals and int(player_sk) in totals:
            history["totals"] = totals[int(player_sk)]
        if consistency and int(player_sk) in consistency:
            history["consistency"] = consistency[int(player_sk)]
        path.write_text(
            json.dumps(
                history,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        total_bytes += path.stat().st_size
    logger.info(
        "Wrote %d player history files to %s (%.1f MB in total, removed %d stale)",
        len(histories),
        history_dir,
        total_bytes / 1024 / 1024,
        removed,
    )


def main() -> None:
    """Read app/data/ and write every file listed at the top of this module."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    ratings = pl.read_parquet(DATA_DIR / "fct_glicko_match_ratings.parquet")
    players = pl.read_parquet(DATA_DIR / "dim_players.parquet")
    events = pl.read_parquet(DATA_DIR / "dim_events.parquet")
    matches = pl.read_parquet(DATA_DIR / "fct_senior_singles_matches.parquet")
    games = pl.read_parquet(DATA_DIR / "fct_senior_singles_games.parquet")
    team_results = pl.read_parquet(DATA_DIR / "fct_team_rubber_results.parquet")
    serves = serve_points(
        pl.read_parquet(DATA_DIR / "player_serve_receive_stats.parquet")
    )
    match_serves = pl.read_parquet(DATA_DIR / "fct_match_serve_points.parquet")
    unit_ratings: dict[Unit, pl.DataFrame] = {
        "sets": pl.read_parquet(DATA_DIR / "fct_glicko_set_ratings.parquet"),
        "points": pl.read_parquet(DATA_DIR / "fct_glicko_point_ratings.parquet"),
    }
    category_path = DATA_DIR / "player_category_ratings.parquet"
    category_ratings = (
        pl.read_parquet(category_path) if category_path.exists() else None
    )
    sets = set_scores(matches, games)
    snapshot = json.loads(
        (DATA_DIR / "snapshot_metadata.json").read_text(encoding="utf-8")
    )

    payload = build_payload(ratings, players, snapshot)
    listed = [row for gender in GENDERS for row in payload[gender]["players"]]
    best = build_best(
        ratings,
        players,
        matches,
        games,
        serves,
        match_serves,
        category_ratings,
        unit_ratings,
        listed,
    )
    totals = unit_totals(unit_ratings)
    consistency_stats = player_consistency(ratings, players)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_histories(
        build_histories(
            ratings,
            players,
            events,
            matches,
            team_results,
            match_kinds(matches, games, players),
            sets,
            [int(row["player_sk"]) for row in listed],
        ),
        build_clutch(matches, games, ratings),
        build_serves(serves),
        build_standings(ratings, players, unit_ratings, totals, listed, best),
        totals,
        player_consistency_map(consistency_stats),
    )

    # Before leaderboard.json, which says which months there are.
    write_months(ratings, players)

    out_path = OUTPUT_DIR / "leaderboard.json"
    file = dict(payload)
    for gender in GENDERS:
        players_of = player_lists(payload[gender]["players"])
        file[gender] = {**payload[gender], "players": players_of}
    out_path.write_text(
        json.dumps(file, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d men, %d women, %.0f KB)",
        out_path.relative_to(APP_DIR.parent),
        len(payload["men"]["players"]),
        len(payload["women"]["players"]),
        out_path.stat().st_size / 1024,
    )

    surprises = build_surprises(ratings, players)
    surprises_path = OUTPUT_DIR / "surprises.json"
    surprises_path.write_text(
        json.dumps(surprises, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d men's pairs, %d women's pairs, %.0f KB)",
        surprises_path.relative_to(APP_DIR.parent),
        len(surprises["men"]),
        len(surprises["women"]),
        surprises_path.stat().st_size / 1024,
    )

    about = build_about(matches, events, ratings, games, match_serves)
    about_path = OUTPUT_DIR / "about.json"
    about_path.write_text(
        json.dumps(about, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d events, %.0f KB)",
        about_path.relative_to(APP_DIR.parent),
        len(about["events"]),
        about_path.stat().st_size / 1024,
    )

    leagues = build_leagues(ratings, events)
    leagues_path = OUTPUT_DIR / "leagues.json"
    leagues_path.write_text(
        json.dumps(leagues, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d men's and %d women's competitions, %.0f KB)",
        leagues_path.relative_to(APP_DIR.parent),
        len(leagues["men"]),
        len(leagues["women"]),
        leagues_path.stat().st_size / 1024,
    )

    recent = build_recent(ratings, players, events, matches, listed)
    recent_path = OUTPUT_DIR / "recent.json"
    recent_path.write_text(
        json.dumps(recent, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%s to %s, %d titles, %.0f KB)",
        recent_path.relative_to(APP_DIR.parent),
        recent["from"],
        recent["to"],
        len(recent["titles"]),
        recent_path.stat().st_size / 1024,
    )

    records = build_records(ratings, players, events, matches, listed)
    records_path = OUTPUT_DIR / "records.json"
    records_path.write_text(
        json.dumps(records, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%.0f KB)",
        records_path.relative_to(APP_DIR.parent),
        records_path.stat().st_size / 1024,
    )

    if WITH_GUESS_GAME:
        guess = build_guess(ratings, players, events, matches, listed)
        guess_path = OUTPUT_DIR / "guess.json"
        guess_path.write_text(
            json.dumps(guess, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        logger.info(
            "Wrote %s (%d matches, %.0f KB)",
            guess_path.relative_to(APP_DIR.parent),
            len(guess["matches"]),
            guess_path.stat().st_size / 1024,
        )

    best_path = OUTPUT_DIR / "best.json"
    best_path.write_text(
        json.dumps(best, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d players, %.0f KB)",
        best_path.relative_to(APP_DIR.parent),
        len(best["players"]),
        best_path.stat().st_size / 1024,
    )

    finals = build_finals(ratings, players, events, matches, listed)
    finals_path = OUTPUT_DIR / "finals.json"
    finals_path.write_text(
        json.dumps(finals, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d finals, %.0f KB)",
        finals_path.relative_to(APP_DIR.parent),
        len(finals["finals"]),
        finals_path.stat().st_size / 1024,
    )

    years = build_years(ratings, players, events, matches, listed)
    years_path = OUTPUT_DIR / "years.json"
    years_path.write_text(
        json.dumps(years, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d years, %d players, %.0f KB)",
        years_path.relative_to(APP_DIR.parent),
        len(years["years"]),
        len(years["players"]),
        years_path.stat().st_size / 1024,
    )

    consistency = build_consistency(ratings, players, listed, consistency_stats)
    consistency_path = OUTPUT_DIR / "consistency.json"
    consistency_path.write_text(
        json.dumps(consistency, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%d men, %d women, %.0f KB)",
        consistency_path.relative_to(APP_DIR.parent),
        len(consistency["men"]),
        len(consistency["women"]),
        consistency_path.stat().st_size / 1024,
    )

    distributions = build_distributions(
        ratings, players, unit_ratings, best, consistency_stats
    )
    distributions_path = OUTPUT_DIR / "distributions.json"
    distributions_path.write_text(
        json.dumps(distributions, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Wrote %s (%.0f KB)",
        distributions_path.relative_to(APP_DIR.parent),
        distributions_path.stat().st_size / 1024,
    )

    write_folder("series", build_series(ratings, players, events, matches, listed))
    write_folder(
        "events", build_events(ratings, players, events, matches, sets, listed)
    )


if __name__ == "__main__":
    main()
