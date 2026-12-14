"""Unit tests for Win Rates Against calculations, filtering, and Streamlit UI."""

from __future__ import annotations

import polars as pl
import pytest
from app.lib.win_rates_against import (
    OPPONENT_GROUP_SPECS,
    available_profile_options,
    build_win_rates_against_table,
    compute_matchup_kpis,
    filter_win_rates_against_rows,
)
from streamlit.testing.v1 import AppTest

from tt_stats.core.config import project_root


def _sample_players() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "player_sk": [1, 2, 3, 4, 5, 6, 7, 8],
            "player_name": [
                "Alex RIGHT",
                "Liam LEFT",
                "Paul PENHOLD",
                "Chris CHOP",
                "Chen CHINA",
                "Sam USA_EX_CHN",
                "Wanda WOMEN",
                "Yuki WOMEN_LEFT",
            ],
            "organization_code": [
                "GER",
                "FRA",
                "KOR",
                "JPN",
                "CHN",
                "USA",
                "SWE",
                "JPN",
            ],
            "country_code": ["GER", "FRA", "KOR", "JPN", "CHN", "CHN", "SWE", "JPN"],
            "gender": ["M", "M", "M", "M", "M", "M", "F", "F"],
            "hand": [
                "Right",
                "Left",
                "Right",
                "Right",
                "Left",
                "Right",
                "Right",
                "Left",
            ],
            "grip": [
                "Shakehand",
                "Shakehand",
                "Penhold",
                "Shakehand",
                "Shakehand",
                "Shakehand",
                "Shakehand",
                "Shakehand",
            ],
            "style": [
                "Attacker",
                "Attacker",
                "Attacker",
                "Defender",
                "Attacker",
                None,
                "Defender",
                "Attacker",
            ],
        }
    )


def _sample_matches() -> pl.DataFrame:
    # Men's rating-eligible played matches involving player 1 (Alex RIGHT):
    # m1: 1 beats 2 (Left, Bo5)
    # m2: 2 beats 1 (Left, Bo7)
    # m3: 1 beats 3 (Penhold, Bo5)
    # m4: 1 beats 4 (Defender/Chopper, Bo5)
    # m5: 5 beats 1 (Left + CHN, Bo5)
    # m6: 1 beats 6 (country_code=CHN but org=USA -> NOT Chinese opp, Bo5)
    # Invalid / excluded matches:
    # m7: walkover (1 beats 2) -> excluded
    # m8: draw (1 vs 2, winner_side=None) -> excluded
    # m9: non-rating-eligible played (1 beats 5) -> excluded
    # m10: women's match (7 beats 8, Left, Bo5) -> excluded from men, included in women
    return pl.DataFrame(
        {
            "match_sk": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            "p1_player_sk": [1, 2, 1, 1, 5, 1, 1, 1, 1, 7],
            "p2_player_sk": [2, 1, 3, 4, 1, 6, 2, 2, 5, 8],
            "winner_side": [1, 1, 1, 1, 1, 1, 1, None, 1, 1],
            "gender_category": [
                "men",
                "men",
                "men",
                "men",
                "men",
                "men",
                "men",
                "men",
                "men",
                "women",
            ],
            "best_of": [5, 7, 5, 5, 5, 5, 5, None, 5, 5],
            "result_type": [
                "played",
                "played",
                "played",
                "played",
                "played",
                "played",
                "walkover",
                "draw",
                "played",
                "played",
            ],
            "is_default_result": [
                False,
                False,
                False,
                False,
                False,
                False,
                True,
                False,
                False,
                False,
            ],
            "is_rating_eligible": [
                True,
                True,
                True,
                True,
                True,
                True,
                False,
                True,
                False,
                True,
            ],
            "has_result": [True] * 10,
        }
    )


def test_build_win_rates_against_all_four_groups() -> None:
    players = _sample_players()
    matches = _sample_matches()

    # Player 1 played 6 valid men's matches: won 4 (m1, m3, m4, m6), lost 2 (m2, m5)
    # -> overall: 4/6 = 66.7%

    # 1. Left-handers (players 2 and 5): m1 (W), m2 (L), m5 (L) -> 1/3 = 33.3%
    vs_left = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="left_handers"
    )
    p1_left = vs_left.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1_left["vs_matches"] == 3
    assert p1_left["vs_wins"] == 1
    assert p1_left["vs_losses"] == 2
    assert p1_left["vs_win_pct"] == pytest.approx(33.3)
    assert p1_left["overall_matches"] == 6
    assert p1_left["overall_win_pct"] == pytest.approx(66.7)
    assert p1_left["diff_pp"] == pytest.approx(-33.4)
    assert p1_left["is_same_group"] is False
    assert p1_left["flag_url"] == "https://flagcdn.com/w40/de.png"

    # 2. Penholders (player 3): m3 (W) -> 1/1 = 100.0%
    vs_pen = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="penholders"
    )
    p1_pen = vs_pen.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1_pen["vs_matches"] == 1
    assert p1_pen["vs_wins"] == 1
    assert p1_pen["vs_win_pct"] == pytest.approx(100.0)
    assert p1_pen["diff_pp"] == pytest.approx(33.3)

    # 3. Choppers (player 4): m4 (W) -> 1/1 = 100.0%
    vs_chop = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="choppers"
    )
    p1_chop = vs_chop.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1_chop["vs_matches"] == 1
    assert p1_chop["vs_wins"] == 1
    assert p1_chop["vs_win_pct"] == pytest.approx(100.0)

    # 4. Chinese players (org == CHN -> player 5 ONLY, NOT player 6 who reps USA)
    vs_chn = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="chinese"
    )
    p1_chn = vs_chn.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1_chn["vs_matches"] == 1
    assert p1_chn["vs_wins"] == 0
    assert p1_chn["vs_losses"] == 1
    assert p1_chn["vs_win_pct"] == pytest.approx(0.0)
    assert p1_chn["diff_pp"] == pytest.approx(-66.7)


def test_org_falls_back_to_country_code_when_org_missing() -> None:
    players = pl.DataFrame(
        {
            "player_sk": [10, 11],
            "player_name": ["Guest", "Fallback CHN"],
            "organization_code": ["JPN", None],
            "country_code": ["JPN", "CHN"],
            "gender": ["M", "M"],
            "hand": ["Right", "Right"],
            "grip": ["Shakehand", "Shakehand"],
            "style": ["Attacker", "Attacker"],
        }
    )
    matches = pl.DataFrame(
        {
            "match_sk": [1],
            "p1_player_sk": [10],
            "p2_player_sk": [11],
            "winner_side": [1],
            "gender_category": ["men"],
            "best_of": [5],
            "result_type": ["played"],
            "is_default_result": [False],
            "is_rating_eligible": [True],
            "has_result": [True],
        }
    )
    vs_chn = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="chinese"
    )
    assert vs_chn.height == 1
    row = vs_chn.row(0, named=True)
    assert row["player_sk"] == 10
    assert row["vs_matches"] == 1
    assert row["vs_win_pct"] == pytest.approx(100.0)


def test_format_filter_scopes_both_vs_and_overall() -> None:
    players = _sample_players()
    matches = _sample_matches()

    # In Bo5 only, player 1 played 5 matches (m1 W, m3 W, m4 W, m5 L, m6 W -> 4/5 = 80%)
    # Against left-handers in Bo5: m1 (W) and m5 (L) -> 1/2 = 50.0%, diff = -30.0 pp
    vs_left_bo5 = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="left_handers", best_of=5
    )
    p1 = vs_left_bo5.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1["vs_matches"] == 2
    assert p1["vs_win_pct"] == pytest.approx(50.0)
    assert p1["overall_matches"] == 5
    assert p1["overall_win_pct"] == pytest.approx(80.0)
    assert p1["diff_pp"] == pytest.approx(-30.0)

    # In Bo7 only, player 1 played 1 match (m2 L vs player 2 Left -> 0%, overall 0%)
    vs_left_bo7 = build_win_rates_against_table(
        matches, players, gender="men", opponent_group="left_handers", best_of=7
    )
    p1_bo7 = vs_left_bo7.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1_bo7["vs_matches"] == 1
    assert p1_bo7["overall_matches"] == 1
    assert p1_bo7["diff_pp"] == pytest.approx(0.0)


def test_filters_same_group_exclusion_and_kpis() -> None:
    players = _sample_players()
    matches = _sample_matches()

    # Add a CHN-vs-CHN match (player 5 vs player 9 CHN) so is_same_group is tested
    extra_player = pl.DataFrame(
        {
            "player_sk": [9],
            "player_name": ["Lin CHINA2"],
            "organization_code": ["CHN"],
            "country_code": ["CHN"],
            "gender": ["M"],
            "hand": ["Right"],
            "grip": ["Penhold"],
            "style": ["Attacker"],
        }
    )
    all_players = pl.concat([players, extra_player])
    extra_match = pl.DataFrame(
        {
            "match_sk": [99],
            "p1_player_sk": [5],
            "p2_player_sk": [9],
            "winner_side": [1],
            "gender_category": ["men"],
            "best_of": [5],
            "result_type": ["played"],
            "is_default_result": [False],
            "is_rating_eligible": [True],
            "has_result": [True],
        }
    )
    all_matches = pl.concat([matches, extra_match])

    base = build_win_rates_against_table(
        all_matches, all_players, gender="men", opponent_group="chinese"
    )
    assert set(base["player_sk"].to_list()) == {1, 5, 9}

    non_chn = filter_win_rates_against_rows(
        base, min_matches=1, exclude_same_group=True
    )
    assert non_chn["player_sk"].to_list() == [1]
    assert non_chn["rank"].to_list() == [1]

    by_search = filter_win_rates_against_rows(
        base, min_matches=1, search_query="china2"
    )
    assert by_search["player_name"].to_list() == ["Lin CHINA2"]

    by_grip = filter_win_rates_against_rows(base, min_matches=1, grips=["Penhold"])
    assert by_grip["player_sk"].to_list() == [9]

    by_hand = filter_win_rates_against_rows(base, min_matches=1, hands=["Left"])
    assert by_hand["player_sk"].to_list() == [5]

    by_style = filter_win_rates_against_rows(base, min_matches=1, styles=["Defender"])
    assert by_style.is_empty()

    # Women's pool picks up m10 (player 7 beat left-hander player 8)
    women_left = build_win_rates_against_table(
        matches, players, gender="women", opponent_group="left_handers"
    )
    assert women_left["player_sk"].to_list() == [7]
    assert women_left["vs_win_pct"].to_list() == [100.0]

    # Missing player profile row in dim_players falls back cleanly
    missing_player_match = pl.DataFrame(
        {
            "match_sk": [101],
            "p1_player_sk": [999],
            "p2_player_sk": [5],
            "winner_side": [1],
            "gender_category": ["men"],
            "best_of": [5],
            "result_type": ["played"],
            "is_default_result": [False],
            "is_rating_eligible": [True],
            "has_result": [True],
        }
    )
    with_unknown = build_win_rates_against_table(
        missing_player_match, players, gender="men", opponent_group="chinese"
    )
    unknown_row = with_unknown.filter(pl.col("player_sk") == 999).row(0, named=True)
    assert unknown_row["player_name"] == "Unknown Player"
    assert unknown_row["style"] == "Unknown"
    assert unknown_row["flag_url"] is None

    kpis = compute_matchup_kpis(base)
    assert kpis.players_shown == 3
    assert kpis.top_win_player == "Chen CHINA"
    assert kpis.top_win_pct == pytest.approx(100.0)
    assert kpis.top_win_record == "1-0"

    empty_kpis = compute_matchup_kpis(base.head(0))
    assert empty_kpis.players_shown == 0
    assert empty_kpis.top_win_player is None
    assert empty_kpis.top_diff_player is None


def test_exact_win_rate_ranking_avoids_rounding_inversions() -> None:
    # Player A: 23/38 = 60.526% (displays 60.5%)
    # Player B: 26/43 = 60.465% (displays 60.5%)
    # Player A must rank above Player B even though B has more matches.
    players = pl.DataFrame(
        {
            "player_sk": [1, 2, 3],
            "player_name": ["Higher True Rate", "More Matches Lower Rate", "Lefty Opp"],
            "organization_code": ["FRA", "FRA", "GER"],
            "country_code": ["FRA", "FRA", "GER"],
            "gender": ["M", "M", "M"],
            "hand": ["Right", "Right", "Left"],
            "grip": ["Shakehand", "Shakehand", "Shakehand"],
            "style": ["Attacker", "Attacker", "Attacker"],
        }
    )
    rows: list[dict[str, object]] = []
    match_sk = 1
    for p_sk, wins, total in ((1, 23, 38), (2, 26, 43)):
        for i in range(total):
            rows.append(
                {
                    "match_sk": match_sk,
                    "p1_player_sk": p_sk,
                    "p2_player_sk": 3,
                    "winner_side": 1 if i < wins else 2,
                    "gender_category": "men",
                    "best_of": 5,
                    "result_type": "played",
                    "is_default_result": False,
                    "is_rating_eligible": True,
                    "has_result": True,
                }
            )
            match_sk += 1

    table = build_win_rates_against_table(
        pl.DataFrame(rows), players, gender="men", opponent_group="left_handers"
    )
    assert table["player_sk"].to_list() == [1, 2]
    assert table["vs_win_pct"].to_list() == [60.5, 60.5]
    assert table["rank"].to_list() == [1, 2]

    # Filtering preserves exact-rate rank ordering too
    filtered = filter_win_rates_against_rows(table, min_matches=5)
    assert filtered["player_sk"].to_list() == [1, 2]
    assert compute_matchup_kpis(filtered).top_win_player == "Higher True Rate"


def test_empty_inputs_and_profile_options() -> None:
    players = _sample_players()
    matches = _sample_matches()

    styles, grips, hands = available_profile_options(players)
    assert styles == ["Attacker", "Defender", "Unknown"]
    assert grips == ["Penhold", "Shakehand"]
    assert hands == ["Left", "Right"]
    assert available_profile_options(players.head(0)) == ([], [], [])

    for spec in OPPONENT_GROUP_SPECS:
        empty_tbl = build_win_rates_against_table(
            matches.head(0), players, gender="men", opponent_group=spec.key
        )
        assert empty_tbl.is_empty()
        assert "diff_pp" in empty_tbl.columns
        assert filter_win_rates_against_rows(empty_tbl, min_matches=5).is_empty()


def test_win_rates_against_page_renders_and_controls_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_dir = project_root() / "app"
    monkeypatch.syspath_prepend(str(app_dir))

    # Navigate through Home.py entrypoint to verify route registration
    at = AppTest.from_file(app_dir / "Home.py").run(timeout=30)
    assert not at.exception
    at.switch_page("pages/11_Win_Rates_Against.py").run(timeout=30)
    assert not at.exception

    assert at.title[0].value == "Win Rates Against..."
    assert at.slider(key="wra_min_matches").value == 5
    assert len(at.dataframe) == 1
    initial_rows = len(at.dataframe[0].value)
    assert initial_rows > 0

    # Switch through all 4 opponent tables and verify each renders cleanly
    for label in ("Penholders", "Choppers", "Chinese Players", "Left-Handers"):
        at.segmented_control(key="wra_opponent_group").set_value(label).run(timeout=30)
        assert not at.exception
        assert len(at.dataframe) == 1
        assert len(at.dataframe[0].value) > 0

    # Test Women's Singles, Chinese Players + Hide Chinese players + profile columns
    at.segmented_control(key="wra_pool_choice").set_value("Women's Singles")
    at.segmented_control(key="wra_opponent_group").set_value("Chinese Players")
    at.segmented_control(key="wra_format").set_value("Best of 5")
    at.toggle(key="wra_show_profile").set_value(True)
    at.run(timeout=30)
    assert not at.exception
    women_chn_df = at.dataframe[0].value
    assert "org" in women_chn_df.columns
    assert "CHN" in set(women_chn_df["org"].tolist())

    at.toggle(key="wra_exclude_same_group_chinese").set_value(True).run(timeout=30)
    assert not at.exception
    non_chn_df = at.dataframe[0].value
    assert "CHN" not in set(non_chn_df["org"].tolist())
    assert len(non_chn_df) < len(women_chn_df)

    # Search that matches nobody should display info message cleanly
    at.text_input(key="wra_search_player").set_value("zzzz_no_such_player").run(
        timeout=30
    )
    assert not at.exception
    assert len(at.info) >= 1
