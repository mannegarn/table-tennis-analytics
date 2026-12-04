"""Unit tests for the web demo JSON export (app/export_web_data.py)."""

from __future__ import annotations

import importlib
import json
import sys
from datetime import date
from types import ModuleType

import polars as pl
from app.lib.glicko import build_glicko_leaderboard

from tt_stats.core.config import project_root

BIG_SK = 2**60 + 1  # Larger than 2**53, so a JS number would round it.


def _export_module() -> ModuleType:
    # The script imports ``lib.glicko`` like the Streamlit pages do.
    app_dir = project_root() / "app"
    if str(app_dir) not in sys.path:
        sys.path.insert(0, str(app_dir))
    return importlib.import_module("export_web_data")


def _players() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "player_sk": [BIG_SK, 2],
            "player_name": ["Alice CHEN", "Cara SATO"],
            "organization_code": ["CHN", "JPN"],
            "country_code": ["CHN", "JPN"],
            "organization_name": ["China", "Japan"],
            "country_name": ["China", "Japan"],
            "style": ["Attacker", None],
            "grip": ["Shakehand", None],
            "hand": ["Left", None],
            "age": [24, 22],
            "head_shot": ["https://example.com/photos/1_Alice CHEN.png", None],
            "gender": ["F", "F"],
        }
    )


def _ratings() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_sk": [101],
            "event_sk": [10],
            "gender_category": ["women"],
            "rating_date": [date(2025, 1, 10)],
            "rating_seq": [1],
            "p1_player_sk": [BIG_SK],
            "p2_player_sk": [2],
            "p1_pre_rating": [1500.0],
            "p1_pre_rd": [350.0],
            "p1_pre_vol": [0.06],
            "p1_post_rating": [1662.31],
            "p1_post_rd": [290.32],
            "p1_post_vol": [0.06],
            "p2_pre_rating": [1500.0],
            "p2_pre_rd": [350.0],
            "p2_pre_vol": [0.06],
            "p2_post_rating": [1337.69],
            "p2_post_rd": [290.32],
            "p2_post_vol": [0.06],
            "p1_expected_win_prob": [0.5],
            "p1_actual_score": [1.0],
        }
    )


def test_leaderboard_rows_are_json_safe() -> None:
    export = _export_module()
    leaderboard = build_glicko_leaderboard(
        _ratings(), _players(), gender="women", min_matches=1
    )

    rows = export.leaderboard_rows(leaderboard)

    assert [r["name"] for r in rows] == ["Alice CHEN", "Cara SATO"]
    top, second = rows
    assert top["player_sk"] == str(BIG_SK)
    assert top["photo_url"] == "https://example.com/photos/1_Alice%20CHEN.png"
    assert top["rating"] == 1662.3
    assert top["last_match_date"] == "2025-01-10"
    assert top["flag_url"] == "https://flagcdn.com/w40/cn.png"
    assert top["continent"] == "Asia"
    # Missing photo: the leaderboard gives a data URI, the export gives None.
    assert second["photo_url"] is None
    json.dumps(rows)


def test_build_histories_gives_each_player_their_matches() -> None:
    export = _export_module()
    events = pl.DataFrame({"event_sk": [10], "event_name": ["WTT Star Contender"]})
    matches = pl.DataFrame(
        {
            "match_sk": [101],
            "round_code": ["R32"],
            "games_won_p1": [3],
            "games_won_p2": [1],
        }
    )

    histories = export.build_histories(
        _ratings(), _players(), events, matches, [BIG_SK, 2]
    )

    assert set(histories) == {str(BIG_SK), "2"}
    (winner_point,) = histories[str(BIG_SK)]
    assert winner_point["date"] == "2025-01-10"
    assert winner_point["rating"] == 1662.3
    assert winner_point["rd"] == 290.3
    assert winner_point["result"] == "W"
    assert winner_point["opponent"] == "Cara SATO"
    assert winner_point["opponent_sk"] == "2"
    assert winner_point["event"] == "WTT Star Contender"
    (loser_point,) = histories["2"]
    assert loser_point["result"] == "L"
    assert loser_point["delta"] == -162.3
    json.dumps(histories)


def test_build_payload_uses_min_matches() -> None:
    export = _export_module()

    payload = export.build_payload(_ratings(), _players(), {"exported_at_utc": "x"})

    # One match each is below the 5-match minimum, so nobody is listed.
    assert payload["women"]["players"] == []
    assert payload["men"]["players"] == []
    assert payload["min_matches"] == export.MIN_MATCHES
    assert payload["snapshot"] == {"exported_at_utc": "x"}
