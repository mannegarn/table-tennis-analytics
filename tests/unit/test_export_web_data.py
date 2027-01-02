"""Unit tests for the web demo JSON export (app/export_web_data.py)."""

from __future__ import annotations

import importlib
import json
import sys
from datetime import date
from pathlib import Path
from types import ModuleType

import polars as pl
import pytest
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


def test_player_lists_keep_the_order_of_the_rows() -> None:
    export = _export_module()
    rows = [{"name": "Alice", "age": 26}, {"name": "Cara", "age": None}]
    assert export.player_lists(rows) == {"name": ["Alice", "Cara"], "age": [26, None]}
    assert export.player_lists([]) == {}


def test_build_histories_gives_each_player_their_matches() -> None:
    export = _export_module()
    events = pl.DataFrame(
        {
            "event_sk": [10],
            "event_name": ["WTT Star Contender presented by X"],
            "table_sponsor": ["DHS"],
            "event_type": ["WTT Star Contender"],
            "event_tier_name": [None],
        }
    )
    matches = pl.DataFrame(
        {
            "match_sk": [101],
            "p1_player_sk": [BIG_SK],
            "round_code": ["R32"],
            "games_won_p1": [3],
            "games_won_p2": [1],
            "source_system": ["wtt"],
            "is_team_rubber": [False],
        }
    )
    team_results = pl.DataFrame(
        {
            "match_sk": [101],
            "event_sk": [10],
            "parent_document_code": ["TEAM-1"],
            "p1_team_result": ["L"],
            "p2_team_result": ["W"],
        }
    )

    ratings = _ratings().with_columns(
        p1_pre_rating=pl.lit(1499.5),
        p2_pre_rd=pl.lit(120.44),
        p2_pre_rating=pl.lit(1480.04),
    )
    kinds = pl.DataFrame(
        {
            "match_sk": matches["match_sk"],
            "player_sk": [BIG_SK],
            "kinds": [["chinese"]],
            "deuce_played": [3],
            "deuce_won": [2],
        }
    )
    sets = pl.DataFrame(
        {"match_sk": [101], "player_sk": [BIG_SK], "sets": ["11-8 9-11 11-5 11-7"]}
    )
    histories = export.build_histories(
        ratings,
        _players(),
        events,
        matches,
        team_results.clear(),
        kinds,
        sets,
        [BIG_SK, 2],
    )
    in_team = export.build_histories(
        ratings,
        _players(),
        events,
        matches.with_columns(is_team_rubber=pl.lit(True)),
        team_results,
        kinds,
        sets,
        [BIG_SK, 2],
    )
    # Alice won her match, but her team lost. Each player gets their own side.
    assert [in_team[sk][0]["result"] for sk in (str(BIG_SK), "2")] == ["W", "L"]
    assert [in_team[sk][0]["team_result"] for sk in (str(BIG_SK), "2")] == ["L", "W"]
    assert in_team["2"][0]["team_match"] == in_team[str(BIG_SK)][0]["team_match"]
    assert "team_match" not in histories["2"][0]
    first = in_team[str(BIG_SK)][0]
    assert (first["kinds"], first["deuce"]) == (["chinese"], [2, 3])
    assert (first["sets"], first["table"]) == ("11-8 9-11 11-5 11-7", "DHS")
    assert first["competition"] == "WTT Star Contender"
    assert not {"kinds", "deuce", "sets"} & set(in_team["2"][0])

    assert set(histories) == {str(BIG_SK), "2"}
    (winner_point,) = histories[str(BIG_SK)]
    assert winner_point["date"] == "2025-01-10"
    assert winner_point["rating"] == 1662.3
    assert winner_point["rd"] == 290.3
    assert winner_point["result"] == "W"
    assert winner_point["opponent"] == "Cara SATO"
    assert winner_point["opponent_sk"] == "2"
    assert winner_point["event"] == "WTT Star Contender"
    assert winner_point["event_sk"] == "10"
    assert (winner_point["league"], winner_point["team"]) == ("wtt", False)
    (loser_point,) = histories["2"]
    assert loser_point["result"] == "L"
    assert loser_point["delta"] == -142.3
    # The own rating first, on both sides.
    assert (winner_point["before"], loser_point["before"]) == (
        [1500, 1480],
        [1480, 1500],
    )
    # The higher RD before the match, whichever player had it.
    assert (winner_point["match_rd"], loser_point["match_rd"]) == (350.0, 350.0)
    json.dumps(histories)


def _series(
    gender: str, p1: int, p2: int, p1_chance: float, p1_score: float
) -> pl.DataFrame:
    """Five matches between p1 and p2 with the same chance and result."""
    return pl.DataFrame(
        {
            "gender_category": [gender] * 5,
            "rating_date": [date(2025, 1, day) for day in range(1, 6)],
            "p1_player_sk": [p1] * 5,
            "p2_player_sk": [p2] * 5,
            "p1_expected_win_prob": [p1_chance] * 5,
            "p1_actual_score": [p1_score] * 5,
        }
    )


def test_build_surprises_puts_the_overachiever_first() -> None:
    export = _export_module()
    players = pl.DataFrame(
        {
            "player_sk": [BIG_SK, 2, 3, 4],
            "player_name": ["Alice CHEN", "Cara SATO", "Dan LI", "Eli KO"],
        }
    )
    ratings = pl.concat(
        [
            # Alice had a 30% chance each time and won all 5. Her ID is the
            # larger one, so the row has to be turned to put her first.
            _series("women", 2, BIG_SK, 0.7, 0.0),
            # Dan won all 5 at 50%; his ID is already the smaller one.
            _series("men", 3, 4, 0.5, 1.0),
        ]
    )

    payload = export.build_surprises(ratings, players)

    assert payload["min_meetings"] == 5
    (women,) = payload["women"]
    assert women["rank"] == 1
    assert women["a_sk"] == str(BIG_SK)
    assert women["a_name"] == "Alice CHEN"
    assert women["b_name"] == "Cara SATO"
    assert (women["wins_a"], women["wins_b"]) == (5, 0)
    assert (women["expected_a"], women["expected_b"]) == (1.5, 3.5)
    assert women["chance"] == round(0.3**5, 6)
    assert women["z"] > 0
    assert women["last_meeting"] == "2025-01-05"
    (men,) = payload["men"]
    assert (men["a_name"], men["wins_a"], men["chance"]) == ("Dan LI", 5, 0.03125)
    json.dumps(payload)


def test_build_payload_uses_min_matches() -> None:
    export = _export_module()

    payload = export.build_payload(_ratings(), _players(), {"exported_at_utc": "x"})

    # All rated players (1+ matches) are exported; the web UI defaults to 5+.
    assert [r["name"] for r in payload["women"]["players"]] == [
        "Alice CHEN",
        "Cara SATO",
    ]
    assert payload["men"]["players"] == []
    assert payload["min_matches"] == export.MIN_MATCHES
    assert payload["snapshot"] == {"exported_at_utc": "x"}
    # The only match is on 10 January 2025, so that month is not over.
    assert (payload["months"][0], payload["months"][-1]) == ("2022-03", "2024-12")


def test_write_months_gives_every_past_month_a_file(tmp_path: Path) -> None:
    export = _export_module()
    stale = tmp_path / "months" / "2019-01.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")
    later = _ratings().with_columns(
        rating_date=pl.lit(date(2025, 3, 1)), rating_seq=pl.lit(2)
    )
    ratings = pl.concat([_ratings(), later], how="vertical_relaxed")

    export.write_months(ratings, _players(), output_dir=tmp_path)

    payload = export.build_payload(ratings, _players(), {})
    files = sorted(path.stem for path in stale.parent.glob("*.json"))
    assert files == payload["months"]
    assert not stale.exists()
    text = (stale.parent / "2025-01.json").read_text(encoding="utf-8")
    january = json.loads(text)
    assert (january["month"], january["end"]) == ("2025-01", "2025-01-31")
    assert january["women"] == {
        "player_sk": [str(BIG_SK), "2"],
        "rating": [1662.3, 1337.7],
        # 290.32 after the match, and 290.45 after three weeks without one.
        "rd": [290.5, 290.5],
        "trend": [162.3, -162.3],
        "peak_rating": [1662.3, 1337.7],
        "win_pct": [100.0, 0.0],
        "matches": [1, 1],
        "wins": [1, 0],
        "losses": [0, 1],
        "peak_date": ["2025-01-10", "2025-01-10"],
        "last_match_date": ["2025-01-10", "2025-01-10"],
    }
    assert january["men"]["player_sk"] == []


def test_write_histories_prunes_stale_files(tmp_path: Path) -> None:
    export = _export_module()
    history_dir = tmp_path / "history"
    history_dir.mkdir(parents=True)
    stale = history_dir / "999999.json"
    stale.write_text('{"player_sk":"999999","points":[]}', encoding="utf-8")

    record = {"deuce": {"played": 2, "won": 1}}
    export.write_histories(
        {str(BIG_SK): [], "2": []}, {str(BIG_SK): record}, output_dir=tmp_path
    )

    assert not stale.exists()
    written = {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in history_dir.glob("*.json")
    }
    assert written[str(BIG_SK)]["clutch"] == record
    # Nothing in the file for a player without finals, deciders or deuce.
    assert written["2"] == {"player_sk": "2", "points": []}


def test_build_clutch_has_counts_per_kind() -> None:
    export = _export_module()
    matches = pl.DataFrame(
        {
            "match_sk": [101],
            "gender_category": ["women"],
            "p1_player_sk": [BIG_SK],
            "p2_player_sk": [2],
            "winner_side": [1],
            "games_won_p1": [3],
            "games_won_p2": [1],
            "round_code": ["F"],
            "is_team_rubber": [False],
            "is_rating_eligible": [True],
            "has_result": [True],
            "is_default_result": [False],
            "result_type": ["played"],
        }
    )
    games = pl.DataFrame(
        {
            "match_sk": [101],
            "p1_points": [11],
            "p2_points": [4],
            "winner_side": [1],
            "is_valid_game_score": [True],
        }
    )

    clutch = export.build_clutch(matches, games, _ratings())

    final = {"played": 1, "expected": 0.5, "other_played": 0, "other_won": 0}
    # No deciding game and no deuce, so no zeros for them either.
    assert clutch == {
        str(BIG_SK): {"finals": {**final, "won": 1}},
        "2": {"finals": {**final, "won": 0}},
    }
    json.dumps(clutch)


def _about_events() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "event_sk": [10, 11, 12],
            "source_system": ["wtt", "ettu", "wtt"],
            "event_name": [
                "WTT Feeder Otocec 2025 presented by\xa0I Feel Slovenia",
                "2025/26 ETTU Champions League Women",
                "WTT Contender Nowhere 2025",
            ],
            "event_type": ["WTT Feeder", "European Club Competition", "WTT Contender"],
            "event_tier_name": [
                "WTT Feeder Series",
                "ETTU Champions League Women",
                "WTT Series",
            ],
            "start_date": [date(2025, 1, 8), date(2025, 8, 29), date(2025, 2, 1)],
            "end_date": [date(2025, 1, 12), date(2026, 6, 30), date(2025, 2, 5)],
            "country": ["Slovenia", None, "China"],
            "city": ["Otocec", None, "Nowhere"],
        }
    )


def test_build_about_counts_men_and_women_per_event() -> None:
    module = _export_module()
    matches = pl.DataFrame(
        {
            "event_sk": [10, 10, 10, 11, 11],
            "gender_category": ["men", "women", "men", "women", "women"],
            # The last one is a walkover.
            "is_rating_eligible": [True, True, True, True, False],
        }
    )

    games = pl.DataFrame({"match_sk": [101], "is_rating_eligible": [True]})
    serves = pl.DataFrame({"match_sk": [101, 101]})
    about = module.build_about(matches, _about_events(), _ratings(), games, serves)

    json.dumps(about)  # JSON-safe: no date objects left.
    assert about["latest_match_date"] == "2025-01-10"
    assert about["rated_players"] == {"men": 0, "women": 2}
    assert about["years"]["men"] == []
    assert about["years"]["women"] == [
        {
            "year": 2025,
            "first": "2025-01-10",
            "last": "2025-01-10",
            "matches": 1,
            "set_scores": 1,
            "every_point": 1,
        }
    ]
    # Newest first, and the event with no matches is left out.
    club, feeder = about["events"]
    assert club["competition"] == "Champions League"
    assert feeder["competition"] == "WTT Feeder"
    # Text, because the real IDs are too long for a number in the browser.
    assert (club["event_sk"], feeder["event_sk"]) == ("11", "10")
    assert (club["men"], club["women"], club["iso"]) == (0, 1, None)
    assert (feeder["men"], feeder["women"], feeder["iso"]) == (2, 1, "si")
    assert feeder["name"] == "WTT Feeder Otocec 2025"
    assert (feeder["start"], feeder["end"]) == ("2025-01-08", "2025-01-12")


def _event_matches(round_code: str = "F") -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_sk": [101],
            "event_sk": [10],
            "gender_category": ["women"],
            "round_code": [round_code],
            "is_team_rubber": [False],
            "is_rating_eligible": [True],
            "match_date": [date(2025, 1, 10)],
            "p1_player_sk": [BIG_SK],
            "p2_player_sk": [2],
            "winner_player_sk": [BIG_SK],
            "winner_side": [1],
            "games_won_p1": [4],
            "games_won_p2": [2],
        }
    )


def _event_sets() -> pl.DataFrame:
    return pl.DataFrame({"match_sk": [101], "player_sk": [BIG_SK], "sets": ["11-8"]})


def test_build_events_has_a_file_for_each_event_with_a_rated_match() -> None:
    module = _export_module()

    events = module.build_events(
        _ratings(), _players(), _about_events(), _event_matches(), _event_sets(), []
    )

    json.dumps(events)
    assert list(events) == ["10"]
    event = events["10"]
    assert (event["name"], event["iso"]) == ("WTT Feeder Otocec 2025", "si")
    # It ends on 12 January, and the newest match is of the 10th.
    assert event["in_progress"] is True
    assert event["men"] == []
    (match,) = event["women"]
    # The order is the one of eventMatchSchema in web/src/data/schema.ts.
    assert match == [
        "2025-01-10",
        "F",
        0,
        0,
        1,
        0,
        "4-2",
        0.5,
        162.3,
        -162.3,
        0,
        "11-8",
        1500,
        1500,
    ]
    assert [p["player_sk"] for p in event["players"]] == [str(BIG_SK), "2"]
    # Both were new, so their gain here says nothing yet.
    assert [p["sure"] for p in event["players"]] == [False, False]
    assert event["titles"] == {
        "men": None,
        "women": {"winner": 0, "loser": 1, "score": "4-2"},
    }


def test_event_files_have_no_age_or_birth_date() -> None:
    module = _export_module()
    events = module.build_events(
        _ratings(), _players(), _about_events(), _event_matches(), _event_sets(), []
    )
    fields = {"player_sk", "name", "flag_url", "photo_url", "sure"}
    assert all(set(p) == fields for p in events["10"]["players"])


def test_build_events_has_no_winner_without_a_final() -> None:
    module = _export_module()
    events = module.build_events(
        _ratings(), _players(), _about_events(), _event_matches("SF"), _event_sets(), []
    )
    assert events["10"]["titles"] == {"men": None, "women": None}


def test_write_folder_prunes_stale_files(tmp_path: Path) -> None:
    module = _export_module()
    stale = tmp_path / "events" / "999.json"
    stale.parent.mkdir()
    stale.write_text("{}", encoding="utf-8")

    module.write_folder("events", {"10": {"name": "Düsseldorf"}}, output_dir=tmp_path)

    (written,) = (tmp_path / "events").glob("*.json")
    assert written.name == "10.json"
    assert json.loads(written.read_text(encoding="utf-8")) == {"name": "Düsseldorf"}


def test_build_accuracy_follows_the_favourite() -> None:
    ratings = pl.DataFrame(
        {
            # Player 2 is the favourite in the second and third match.
            "p1_expected_win_prob": [0.75, 0.25, 0.28, 0.999, 0.5, 0.6],
            "p1_actual_score": [1.0, 0.0, 1.0, 1.0, 1.0, 0.5],
        }
    )

    accuracy = _export_module().build_accuracy(ratings)

    json.dumps(accuracy)
    # Left out: the match with no favourite and the match with no winner.
    assert (accuracy["matches"], accuracy["left_out"]) == (4, 2)
    assert accuracy["won"] == 75.0
    assert accuracy["bands"] == [
        {"from": 70, "to": 80, "matches": 3, "expected": 74.0, "won": 66.7},
        {"from": 90, "to": 100, "matches": 1, "expected": 99.9, "won": 100.0},
    ]


def test_accuracy_bands_add_up_in_the_snapshot() -> None:
    module = _export_module()
    ratings = pl.read_parquet(module.DATA_DIR / "fct_glicko_match_ratings.parquet")
    accuracy = module.build_accuracy(ratings)
    assert [band["from"] for band in accuracy["bands"]] == [50, 60, 70, 80, 90]
    assert sum(b["matches"] for b in accuracy["bands"]) == accuracy["matches"]
    assert accuracy["matches"] + accuracy["left_out"] == ratings.height


def test_about_counts_every_rated_match_in_the_snapshot() -> None:
    module = _export_module()
    ratings = pl.read_parquet(module.DATA_DIR / "fct_glicko_match_ratings.parquet")
    matches = pl.read_parquet(module.DATA_DIR / "fct_senior_singles_matches.parquet")
    events = pl.read_parquet(module.DATA_DIR / "dim_events.parquet")
    games = pl.read_parquet(module.DATA_DIR / "fct_senior_singles_games.parquet")
    serves = pl.read_parquet(module.DATA_DIR / "fct_match_serve_points.parquet")
    about = module.build_about(matches, events, ratings, games, serves)
    listed = sum(e["men"] + e["women"] for e in about["events"])
    accuracy = about["accuracy"]
    # The About pages show all these numbers, so they must add up.
    assert listed == accuracy["matches"] + accuracy["left_out"] == ratings.height
    years = [year for gender in ("men", "women") for year in about["years"][gender]]
    assert sum(year["matches"] for year in years) == ratings.height
    assert sum(year["every_point"] for year in years) == serves["match_sk"].n_unique()


def test_competition_name_uses_plain_names() -> None:
    name = _export_module().competition_name
    assert name("wtt", "WTT Grand Smash", "WTT Series") == "WTT Grand Smash"
    assert name("wtt", "WTTC", None) == "World Championships"
    assert name("ettu", "x", "ETTU Europe Cup Men") == "Europe Cup"
    assert name("ttbl", "National League", "1. Bundesliga") == "Bundesliga"
    assert name("ttbl_damen", "x", "1. Bundesliga Damen") == "Bundesliga"
    assert name("ttbl", "x", "DTTB-Pokal Herren") == "German Cup"
    assert name("tleague", "x", "T.League") == "T.League"
    assert name("pl_superliga", "x", "LOTTO Superliga") == "LOTTO Superliga"
    assert name("pl_superliga", "x", "Ekstraklasa Kobiet") == "Ekstraklasa"
    assert name("mltt", "National League", "MLTT") == "MLTT"
    assert name("utt", "National League", "UTT") == "UTT"
    assert name("ukraine", "National League", "Ukrainian Super League") == (
        "Ukrainian Super League"
    )
    assert name("ukraine", "National Championships", "Ukrainian Championships") == (
        "Ukrainian Championships"
    )
    assert name("russia", "National League", "PLNT Premier League") == (
        "PLNT Premier League"
    )
    assert name("russia", "National League", "PLNT Super League") == (
        "PLNT Super League"
    )
    assert name("russia", "National Championships", "Russian Championships") == (
        "Russian Championships"
    )
    assert _export_module().HOST_ISO2["Russia"] == "ru"
    assert name("korea", "National Championships", "Korean National Championships") == (
        "Korean National Championships"
    )
    assert name("korea", "Pro League", "KTTP Pro Table Tennis League") == (
        "KTTP Pro Table Tennis League"
    )
    assert _export_module().HOST_ISO2["Korea Republic"] == "kr"
    assert name("spain", "National League", "Superdivisión Masculina") == (
        "Superdivisión"
    )
    assert name("spain", "National League", "Superdivisión Femenina") == (
        "Superdivisión"
    )
    assert _export_module().HOST_ISO2["Spain"] == "es"
    assert name("multisport", "Multi-Sport Games", None) == "Multi-Sport Games"
    assert (
        name("multisport", "Continental Championships", None)
        == "Continental Championships"
    )
    assert name("multisport", "Continental Cups", None) == "Continental Cups"
    assert name("multisport", "Multi-Sport Games", None) == name(
        "results_ittf", "Multi-Sport Games", None
    )
    assert name("multisport", "Continental Championships", None) == name(
        "results_ittf", "Continental Championships", None
    )
    assert name("multisport", "Continental Cups", None) == name(
        "results_ittf", "Continental Cups", None
    )
    assert _export_module().HOST_ISO2["Greece"] == "gr"


def test_every_host_country_in_the_snapshot_has_a_flag() -> None:
    module = _export_module()
    events = pl.read_parquet(module.DATA_DIR / "dim_events.parquet")
    matches = pl.read_parquet(
        module.DATA_DIR / "fct_senior_singles_matches.parquet", columns=["event_sk"]
    )
    hosts = events.join(matches.unique(), on="event_sk")["country"].drop_nulls()
    assert set(hosts) - set(module.HOST_ISO2) == set()


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("WTT Finals Hong Kong 2026 presented by Sponsor", "WTT Finals Hong Kong 2026"),
        (
            "ITTF MEN'S AND WOMEN'S WORLD CUP MACAO 2024",
            "ITTF Men's and Women's World Cup Macao 2024",
        ),
        ("2025 CCB EUROPE TOP 16", "2025 CCB Europe Top 16"),
        ("TTBL 2026-2027", "TTBL 2026-2027"),
    ],
)
def test_event_label_has_no_sponsor_and_no_shouting(name: str, label: str) -> None:
    assert _export_module()._event_label(name) == label


def test_build_series_has_the_winner_and_everyone_who_played() -> None:
    module = _export_module()
    matches = _event_matches().with_columns(
        has_result=True, is_default_result=False, result_type=pl.lit("played")
    )
    series = module.build_series(_ratings(), _players(), _about_events(), matches, [])
    json.dumps(series)
    # Only a series with a rated match has a file.
    assert list(series) == ["wtt-feeder"]
    women = series["wtt-feeder"]["women"]
    ((winner, finals, won),) = [
        (row["player"], row["finals"], row["won"]) for row in women["titles"]
    ]
    assert (winner, finals) == (str(BIG_SK), 1)
    assert [(final["loser"], final["event_sk"]) for final in won] == [("2", "10")]
    assert women["players"] == [
        {"player": str(BIG_SK), "matches": 1, "wins": 1, "losses": 0, "events": 1},
        {"player": "2", "matches": 1, "wins": 0, "losses": 1, "events": 1},
    ]
    assert series["wtt-feeder"]["men"] == {"titles": [], "players": []}
    assert set(series["wtt-feeder"]["players"]) == {str(BIG_SK), "2"}


def test_build_consistency_exports_leaderboard_and_players() -> None:
    module = _export_module()
    base = _ratings().with_columns(
        p1_pre_rd=pl.lit(60.0),
        p2_pre_rd=pl.lit(60.0),
        p1_expected_win_prob=pl.lit(0.75),
        p1_actual_score=pl.lit(1.0),
    )
    ratings = pl.concat(
        [
            base.with_columns(match_sk=pl.lit(i), rating_seq=pl.lit(i))
            for i in range(1, 31)
        ]
    )
    listed = module.leaderboard_rows(
        build_glicko_leaderboard(ratings, _players(), gender="women", min_matches=1)
    )

    payload = module.build_consistency(ratings, _players(), listed)

    json.dumps(payload)
    assert payload["active_days"] == 365
    assert payload["min_matches"] == 30
    assert payload["max_rd"] == 100
    assert isinstance(payload["max_rd"], int)
    assert payload["prior_variance"] == 10.0
    assert payload["men"] == []
    assert len(payload["women"]) == 2
    assert set(payload["players"]) == {str(BIG_SK), "2"}
    assert payload["players"][str(BIG_SK)]["name"] == "Alice CHEN"
    assert [row["ratio"] for row in payload["women"]] == sorted(
        row["ratio"] for row in payload["women"]
    )
    first = payload["women"][0]
    assert set(first) == {
        "player",
        "ratio",
        "raw_ratio",
        "rmse",
        "expected_rmse",
        "matches",
        "fav_won",
        "fav_played",
        "fav_expected",
        "dog_won",
        "dog_played",
        "dog_expected",
    }


def test_write_histories_includes_consistency_when_present(tmp_path: Path) -> None:
    module = _export_module()
    entry = {
        "ratio": 0.85,
        "raw_ratio": 0.8,
        "rmse": 0.25,
        "expected_rmse": 0.312,
        "matches": 30,
        "fav_won": 20,
        "fav_played": 20,
        "fav_expected": 16.0,
        "dog_won": 0,
        "dog_played": 10,
        "dog_expected": 2.5,
        "place": 1,
        "of": 2,
    }
    module.write_histories(
        {str(BIG_SK): [], "2": []},
        consistency={BIG_SK: entry},
        output_dir=tmp_path,
    )
    alice = json.loads((tmp_path / "history" / f"{BIG_SK}.json").read_text("utf-8"))
    cara = json.loads((tmp_path / "history" / "2.json").read_text("utf-8"))
    assert alice["consistency"] == entry
    assert "consistency" not in cara


def test_build_distributions_exports_all_twelve_kinds() -> None:
    module = _export_module()
    from app.lib.consistency import player_consistency
    from app.lib.distributions import DISTRIBUTION_KINDS

    base = _ratings().with_columns(
        p1_pre_rd=pl.lit(60.0),
        p2_pre_rd=pl.lit(60.0),
        p1_expected_win_prob=pl.lit(0.75),
        p1_actual_score=pl.lit(1.0),
    )
    ratings = pl.concat(
        [
            base.with_columns(match_sk=pl.lit(i), rating_seq=pl.lit(i))
            for i in range(1, 31)
        ]
    )
    stats = player_consistency(ratings, _players())
    best = {"lists": {"serve": {"men": [], "women": [{"player": "2", "rating": 1400}]}}}
    payload = module.build_distributions(
        ratings,
        _players(),
        {"sets": ratings, "points": ratings},
        best,
        stats,
    )

    json.dumps(payload)
    assert payload["active_days"] == 365
    for gender in ("men", "women"):
        assert tuple(payload[gender]) == DISTRIBUTION_KINDS
    assert payload["women"]["match"]["n"] == 2
    assert payload["women"]["serve"]["values"] == [1400.0]
    assert payload["women"]["consistency"]["n"] == 2


def test_consistency_matches_history_map_in_the_snapshot() -> None:
    module = _export_module()
    from app.lib.consistency import player_consistency, player_consistency_map

    ratings = pl.read_parquet(module.DATA_DIR / "fct_glicko_match_ratings.parquet")
    players = pl.read_parquet(module.DATA_DIR / "dim_players.parquet")
    stats = player_consistency(ratings, players)
    pmap = player_consistency_map(stats)
    board = module.build_consistency(ratings, players, [], stats)

    for gender in ("men", "women"):
        rows = board[gender]
        assert len(rows) > 0
        for place, row in enumerate(rows, start=1):
            expected = {k: v for k, v in row.items() if k != "player"}
            assert pmap[int(row["player"])] == {
                **expected,
                "place": place,
                "of": len(rows),
            }
