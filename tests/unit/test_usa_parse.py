"""Unit tests for USA Omnipong HTML parsers and signed-score expansion."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.usa_api import decode_usa_html
from tt_stats.usa.parse import (
    check_omnipong_html_errors,
    classify_tournament,
    count_finished_matches,
    expand_signed_game_scores,
    normalize_omnipong_player_name,
    parse_date_range,
    parse_draw_page,
    parse_listing_years,
    parse_roster_page,
    parse_summary_page,
    parse_year_listing,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "usa"


def _load_fixture(name: str) -> str:
    return decode_usa_html((FIXTURES_DIR / name).read_bytes(), content_type="text/html")


def test_check_omnipong_html_errors_rejects_iis_and_asp_shells() -> None:
    iis_500 = (
        "<html><head><title>500 - Internal server error.</title></head>"
        "<body><h2>500 - Internal server error.</h2></body></html>"
    )
    with pytest.raises(ApiPayloadError):
        check_omnipong_html_errors(iis_500)

    vb_err = "<html><body>Microsoft VBScript runtime error '800a000d'</body></html>"
    with pytest.raises(ApiPayloadError):
        check_omnipong_html_errors(vb_err)


def test_parse_listing_years_and_year_listing_dedupes_state() -> None:
    years = parse_listing_years(_load_fixture("index.html"))
    assert years == [2020, 2021, 2024, 2025, 2026, 2027]

    items = parse_year_listing(_load_fixture("listing_2025.html"), year=2025)
    assert [item["tournament_id"] for item in items] == [4625, 3912]

    nat, us_open = items
    assert nat["event_family"] == "us_nationals"
    assert nat["event_year"] == 2025
    assert nat["city"] == "Ontario"
    assert nat["state"] == "CA"
    assert nat["start_date"] == "2025-06-28"
    assert nat["end_date"] == "2025-07-04"
    assert nat["has_results_link"] is True

    assert us_open["event_family"] == "us_open"
    assert us_open["tournament_name"] == "2025 US OPEN TABLE TENNIS CHAMPIONSHIPS"
    assert us_open["city"] == "Las Vegas"
    assert us_open["state"] == "NV"
    assert us_open["start_date"] == "2025-12-16"
    assert us_open["end_date"] == "2025-12-21"


def test_classify_tournament_handles_future_2027_and_excludes_non_targets() -> None:
    assert classify_tournament(
        7001, "2027 US NATIONAL TABLE TENNIS CHAMPIONSHIPS", fallback_year=2027
    ) == ("us_nationals", 2027)
    assert classify_tournament(
        7002, "2027 U.S. Open Table Tennis Championships", fallback_year=2027
    ) == ("us_open", 2027)
    assert (
        classify_tournament(
            7003, "2027 US Adult National Ranking Tournament I", fallback_year=2027
        )
        is None
    )
    assert (
        classify_tournament(7004, "2027 US OPEN TEAM CHAMPIONSHIPS", fallback_year=2027)
        is None
    )
    assert (
        classify_tournament(
            7005, "2027 USATT Pacific Regional Championships", fallback_year=2027
        )
        is None
    )


def test_parse_date_range_edge_cases() -> None:
    assert parse_date_range("12/28/24 - 01/02/25") == (
        date(2024, 12, 28),
        date(2025, 1, 2),
    )
    assert parse_date_range("06/28/25") == (date(2025, 6, 28), date(2025, 6, 28))
    assert parse_date_range("02/30/25 - 03/01/25") == (None, None)


def test_parse_summary_page_keeps_only_senior_singles_with_sponsor_suffix() -> None:
    parsed = parse_summary_page(_load_fixture("summary_4625.html"), tournament_id=4625)
    assert parsed["tournament_id"] == 4625
    assert parsed["total_events_found"] == 7

    events = parsed["senior_singles_events"]
    assert len(events) == 2
    ms, ws = events
    assert ms["category"] == "MS"
    assert ms["ev"] == 1
    assert ms["st"] == 1
    assert ms["event_label"] == "Men's Singles Hsing Family"
    assert ms["first_place"] == "Kanak Jha"
    assert ws["category"] == "WS"
    assert ws["ev"] == 2
    assert ws["st"] == 2


def test_parse_summary_page_accepts_sponsor_prefix_and_excludes_youth_hardbat() -> None:
    html = """
    <html><body><h3>2022 US National Table Tennis Championships</h3>
    <table>
      <tr><td><a href="T-tourney.asp?t=112&amp;r=2357&amp;ev=1&amp;st=1&amp;dv=0">
        Hsing Family Men&#39;s Singles</a></td><td>Nikhil Kumar</td></tr>
      <tr><td><a href="T-tourney.asp?t=112&amp;r=2357&amp;ev=2&amp;st=2&amp;dv=0">
        Hsing Family Women&#39;s Singles</a></td><td>Lily Zhang</td></tr>
      <tr><td><a href="T-tourney.asp?t=112&amp;r=2357&amp;ev=93&amp;st=93&amp;dv=0">
        Hsing Family U21 Men&#39;s Singles</a></td><td>Sharon Alguetti</td></tr>
      <tr><td><a href="T-tourney.asp?t=112&amp;r=2357&amp;ev=35&amp;st=35&amp;dv=0">
        Hardbat Men&#39;s Singles RR</a></td><td>Someone</td></tr>
      <tr><td><a href="T-tourney.asp?t=112&amp;r=2357&amp;ev=15&amp;st=15&amp;dv=0">
        Men&#39;s 40+ Singles</a></td><td>Yu Shao</td></tr>
      <tr><td><a href="T-tourney.asp?t=112&amp;r=2357&amp;ev=120&amp;st=120&amp;dv=0">
        Men&#39;s Doubles</a></td><td>Team</td></tr>
    </table></body></html>
    """
    parsed = parse_summary_page(html, tournament_id=2357)
    events = parsed["senior_singles_events"]
    assert [(e["category"], e["ev"], e["st"]) for e in events] == [
        ("MS", 1, 1),
        ("WS", 2, 2),
    ]


def test_parse_roster_page_handles_accents_hyphens_and_mixed_state_codes() -> None:
    parsed = parse_roster_page(_load_fixture("roster_3912.html"), tournament_id=3912)
    players = {p["omnipong_player_id"]: p for p in parsed["players"]}
    assert len(players) == 9

    acuna = players[187983]
    assert acuna["name_raw"] == "Acu\u00f1a Villalta, Omar Antonio"
    assert acuna["full_name"] == "Omar Antonio Acu\u00f1a Villalta"
    assert acuna["state_code_raw"] == "SV"
    assert acuna["club_name"] == "El Salvador"
    assert acuna["seed_rating"] is None

    # Verify non-ISO Omnipong codes CH/CN/FN are preserved raw and never coerced.
    assert players[188001]["state_code_raw"] == "CN"
    assert players[188002]["state_code_raw"] == "CH"
    assert players[188002]["club_name"] is None
    assert players[185192]["state_code_raw"] == "FN"
    assert players[188536]["state_code_raw"] is None
    assert players[76939]["seed_rating"] == 2650
    assert players[76939]["elig_rating"] == 2723
    assert normalize_omnipong_player_name("-Sun, (joe) Mingzhou") == (
        "Sun, (joe) Mingzhou",
        "(joe) Mingzhou Sun",
    )


def test_parse_draw_page_stage1_rr_markers_and_mirror_consistency() -> None:
    parsed = parse_draw_page(
        _load_fixture("draw_4625_rr.html"),
        tournament_id=4625,
        ev=1,
        st=1,
        category="MS",
    )
    assert parsed["stage_type"] == "rr"
    assert [(s["ev"], s["st"], s["stage_label"]) for s in parsed["stages"]] == [
        (1, 1, "Stage 1"),
        (1, 1001, "Stage 2"),
    ]
    matches = {m["match_key"]: m for m in parsed["matches"]}
    assert len(matches) == 12
    assert all(m["mirror_consistent"] for m in matches.values())
    assert count_finished_matches(parsed["matches"]) == 11

    # Group 1 A vs D: W 4,0,9 / L -4,0,-9
    bagel = matches["MS:ST1:G1:A-D"]
    assert bagel["winner_side"] == 1
    assert bagel["winner_score_tokens"] == ["4", "0", "9"]
    assert bagel["has_zero_token"] is True
    assert bagel["is_default"] is False

    # Group 1 A vs C: W Default / L Default
    wo = matches["MS:ST1:G1:A-C"]
    assert wo["is_default"] is True
    assert wo["winner_side"] == 1
    assert wo["game_state"] == "Finished"

    # Group 9 B vs C: L 6,0,0,0 vs W -6,0,0,0 (C won!)
    ret_like = matches["MS:ST1:G9:B-C"]
    assert ret_like["winner_side"] == 2
    assert ret_like["winner_score_tokens"] == ["-6", "0", "0", "0"]
    assert ret_like["has_zero_token"] is True

    # Group 9 C vs D: Skipped Match
    skipped = matches["MS:ST1:G9:C-D"]
    assert skipped["is_skipped"] is True
    assert skipped["game_state"] == "Skipped"
    assert skipped["winner_side"] is None


def test_parse_draw_page_stage2_ko_advancement_bye_default_and_bo7() -> None:
    parsed = parse_draw_page(
        _load_fixture("draw_3912_ko.html"),
        tournament_id=3912,
        ev=1,
        st=1001,
        category="MS",
    )
    assert parsed["stage_type"] == "ko"
    matches = {m["match_key"]: m for m in parsed["matches"]}
    assert len(matches) == 15
    assert count_finished_matches(parsed["matches"]) == 14

    # R16 Match-1: Bye
    m1 = matches["MS:ST1001:R16:M1"]
    assert m1["is_bye"] is True
    assert m1["game_state"] == "Bye"
    assert m1["p1_omnipong_player_id"] == 188536
    assert m1["p2_omnipong_player_id"] is None

    # R16 Match-2: Kim, Byeonghun must NOT be misclassified as a Bye!
    m2 = matches["MS:ST1001:R16:M2"]
    assert m2["is_bye"] is False
    assert m2["game_state"] == "Finished"
    assert m2["p2_full_name"] == "Byeonghun Kim"
    assert m2["winner_side"] == 1
    assert m2["winner_score_tokens"] == ["8", "6", "-5", "0"]

    # R16 Match-3: Default
    m3 = matches["MS:ST1001:R16:M3"]
    assert m3["is_default"] is True
    assert m3["game_state"] == "Finished"
    assert m3["winner_side"] == 1

    # R16 Match-4: Deuce tokens
    m4 = matches["MS:ST1001:R16:M4"]
    assert m4["winner_side"] == 1
    assert m4["winner_score_tokens"] == ["-14", "-9", "1", "2", "1"]

    # QF, SF, F carry Bo7 scores
    qf1 = matches["MS:ST1001:QF:M1"]
    assert qf1["winner_side"] == 1
    assert qf1["winner_score_tokens"] == ["5", "8", "-2", "8", "6"]

    final = matches["MS:ST1001:F:M1"]
    assert final["winner_side"] == 1
    assert final["winner_score_tokens"] == ["7", "6", "8", "-5", "-3", "-10", "8"]


def test_parse_draw_page_ko_ongoing_unplayed_slot() -> None:
    ongoing_html = """<html><body>
    <h3>2026 US OPEN</h3><h3>Men's Singles</h3>
    <table><tr><td>
    <table>
      <tr><th>Finals</th></tr>
      <tr><td><a href="T-tourney.asp?t=109&r=5943&p=101">Doe, John</a></td></tr>
      <tr><td>Final-1</td></tr>
      <tr><td><a href="T-tourney.asp?t=109&r=5943&p=102">Roe, Mark</a></td></tr>
    </table>
    </td><td>
    <table>
      <tr><th>Champion</th></tr>
      <tr><td></td></tr>
      <tr><td></td></tr>
    </table>
    </td></tr></table></body></html>"""
    parsed = parse_draw_page(
        ongoing_html, tournament_id=5943, ev=1, st=1001, category="MS"
    )
    assert parsed["stage_type"] == "ko"
    assert len(parsed["matches"]) == 1
    assert parsed["matches"][0]["game_state"] == "Scheduled"
    assert parsed["matches"][0]["winner_side"] is None
    assert parsed["finished_matches_count"] == 0


def test_expand_signed_game_scores_all_notations_and_zero_cases() -> None:
    # Standard 5-game comeback from winner_side=1 and winner_side=2.
    games1, mal1, amb1 = expand_signed_game_scores(
        ["-7", "-3", "7", "8", "7"], winner_side=1, best_of=5
    )
    assert games1 == [(7, 11), (3, 11), (11, 7), (11, 8), (11, 7)]
    assert not mal1
    assert not amb1

    games2, _, _ = expand_signed_game_scores(
        ["-7", "-3", "7", "8", "7"], winner_side=2, best_of=5
    )
    assert games2 == [(11, 7), (11, 3), (7, 11), (8, 11), (7, 11)]

    # Deuce games (14 -> 16-14, -10 -> 10-12, 12 -> 14-12).
    deuce, mal_d, amb_d = expand_signed_game_scores(
        ["14", "2", "6"], winner_side=1, best_of=5
    )
    assert deuce == [(16, 14), (11, 2), (11, 6)]
    assert not mal_d
    assert not amb_d

    deuce2, _, _ = expand_signed_game_scores(
        ["-10", "9", "12", "-8", "7"], winner_side=1, best_of=5
    )
    assert deuce2 == [(10, 12), (11, 9), (14, 12), (8, 11), (11, 7)]

    # Explicit -0 vs +0.
    explicit_z, mal_ez, amb_ez = expand_signed_game_scores(
        ["-0", "+0", "5", "7"], winner_side=1, best_of=5
    )
    assert explicit_z == [(0, 11), (11, 0), (11, 5), (11, 7)]
    assert not mal_ez
    assert not amb_ez

    # Bare 0 winner bagel (Bo5: W 4,0,9 and 8,6,-5,0 and W -6,0,0,0).
    b1, _, amb_b1 = expand_signed_game_scores(["4", "0", "9"], winner_side=1, best_of=5)
    assert b1 == [(11, 4), (11, 0), (11, 9)]
    assert not amb_b1

    b2, _, amb_b2 = expand_signed_game_scores(
        ["8", "6", "-5", "0"], winner_side=1, best_of=5
    )
    assert b2 == [(11, 8), (11, 6), (5, 11), (11, 0)]
    assert not amb_b2

    ret_z, _, amb_rz = expand_signed_game_scores(
        ["-6", "0", "0", "0"], winner_side=2, best_of=5
    )
    assert ret_z == [(11, 6), (0, 11), (0, 11), (0, 11)]
    assert not amb_rz

    # Bare 0 loser bagel in Bo5 (0,8,6,5 -> 3 positive wins, so 0 MUST be 0-11!)
    loser_b_bo5, _, amb_lb5 = expand_signed_game_scores(
        ["0", "8", "6", "5"], winner_side=1, best_of=5
    )
    assert loser_b_bo5 == [(0, 11), (11, 8), (11, 6), (11, 5)]
    assert not amb_lb5

    # Same tokens in Bo7 (0,8,6,5 -> needs 4 wins, so 0 MUST be 11-0!)
    winner_b_bo7, _, amb_wb7 = expand_signed_game_scores(
        ["0", "8", "6", "5"], winner_side=1, best_of=7
    )
    assert winner_b_bo7 == [(11, 0), (11, 8), (11, 6), (11, 5)]
    assert not amb_wb7

    # Ambiguous double-bagel (Bo5: 2 positive wins + 2 bare zeros -> 1 win, 1 loss).
    _, _, amb_both = expand_signed_game_scores(
        ["0", "0", "5", "7"], winner_side=1, best_of=5
    )
    assert amb_both is True

    # Malformed token flagged cleanly.
    _, mal_bad, _ = expand_signed_game_scores(
        ["5", "bad", "7"], winner_side=1, best_of=5
    )
    assert mal_bad is True
