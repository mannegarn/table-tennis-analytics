"""Write the JSON files the web demo (web/) reads.

The web demo is a static site, so it cannot read Parquet or run Polars.
This script reads the Parquet snapshots in app/data/ and writes to
web/public/data/:

- leaderboard.json: the men's and women's Glicko-2 leaderboards, built with
  ``build_glicko_leaderboard`` for all rated players (1+ matches) so the web
  page's Matches played slider can filter down to 1 (defaulting to 5 in UI).
- history/<player_sk>.json: one file per listed player with their rating
  after every match, built with ``build_player_rating_history``. The head
  to head page downloads a file only when you pick that player.
- surprises.json: the pairs whose record is furthest from what Glicko-2
  expected, built with ``pair_surprises`` (app/lib/surprises.py).

Run it with ``make web-data``.
"""

from __future__ import annotations

import json
import logging
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Literal

import polars as pl
from lib.glicko import build_glicko_leaderboard, build_player_rating_history
from lib.surprises import MIN_MEETINGS, pair_surprises

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
PLACEHOLDERS_DIR = APP_DIR / "assets" / "placeholders"
OUTPUT_DIR = APP_DIR.parent / "web" / "public" / "data"

# Export every rated player (1+ matches) so the web page's Matches played
# slider can go all the way down to 1 (defaulting to 5 in the UI).
MIN_MATCHES = 1
TREND_DAYS = 90

Gender = Literal["men", "women"]
GENDERS: tuple[Gender, ...] = ("men", "women")


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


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


def build_histories(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    matches: pl.DataFrame,
    player_sks: list[int],
) -> dict[str, list[dict[str, Any]]]:
    """Return each player's match-by-match rating history, keyed by player_sk text.

    Points are in match order, as ``build_player_rating_history`` sorts them.
    """
    history = build_player_rating_history(ratings, players, events, matches, player_sks)
    histories: dict[str, list[dict[str, Any]]] = {}
    for row in history.iter_rows(named=True):
        histories.setdefault(str(row["player_sk"]), []).append(
            {
                "date": _iso(row["rating_date"]),
                "rating": _round(row["post_rating"]),
                "rd": _round(row["post_rd"]),
                "delta": _round(row["rating_delta"]),
                "result": row["result"],
                "score": row["score"],
                "opponent": row["opponent_name"],
                "opponent_org": row["opponent_org"] or None,
                "opponent_sk": str(row["opponent_player_sk"]),
                "event": row["event_name"],
                "round": row["round_code"],
                "expected_win": _round(row["expected_win_prob"], 3),
            }
        )
    return histories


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
                "expected_a": _round(row[f"expected_{a}"], 2),
                "expected_b": _round(row[f"expected_{b}"], 2),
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


def write_histories(
    histories: dict[str, list[dict[str, Any]]],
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
        path.write_text(
            json.dumps(
                {"player_sk": player_sk, "points": points},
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
    snapshot = json.loads(
        (DATA_DIR / "snapshot_metadata.json").read_text(encoding="utf-8")
    )

    payload = build_payload(ratings, players, snapshot)
    listed_sks = [
        int(row["player_sk"])
        for gender in GENDERS
        for row in payload[gender]["players"]
    ]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_histories(build_histories(ratings, players, events, matches, listed_sks))

    out_path = OUTPUT_DIR / "leaderboard.json"
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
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

    placeholder_dir = OUTPUT_DIR / "placeholders"
    placeholder_dir.mkdir(exist_ok=True)
    for image in PLACEHOLDERS_DIR.glob("*.png"):
        shutil.copy2(image, placeholder_dir / image.name)
    logger.info(
        "Copied placeholder photos to %s", placeholder_dir.relative_to(APP_DIR.parent)
    )


if __name__ == "__main__":
    main()
