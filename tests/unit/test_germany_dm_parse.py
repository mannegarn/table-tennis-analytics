"""Unit tests for Germany DM MKTT HTML/XML parsers on real and edge fixtures."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.germany_dm.parse import (
    count_decided_matches,
    is_nonzero_score_token,
    is_senior_dm_title,
    parse_archive_index,
    parse_group_page,
    parse_ko_page,
    parse_schedule_page,
    parse_starters_page,
    parse_subdir_response,
    parse_turnierinfo_xml,
    parse_type_navigation,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "germany_dm"


# --- index.php & getSubdir.php & turnierinfo.xml ----------------------------


def test_parse_archive_index_matches_all_senior_editions_and_excludes_others() -> None:
    html = (FIXTURES / "index_excerpt.html").read_text(encoding="utf-8")
    editions = parse_archive_index(html)
    assert [
        (e["event_year"], e["mktt_id"], e["edition_number"], e["city"])
        for e in editions
    ] == [
        (2020, "235b5005", 88, "Chemnitz"),
        (2021, "471514ed", 89, "Bremen"),
        (2022, "262ef000", 90, "Saarbrücken"),
        (2023, "941b1d09", 91, "Nürnberg"),
        (2024, "3ed8cd53", 92, "Erfurt"),
        (2025, "d1f2cd71", 93, "Erfurt"),
        (2026, "9bcfb68a", 94, "Erfurt"),
    ]
    assert is_senior_dm_title(
        "95. Nationale Deutsche Meisterschaften Damen/Erwachsene "
        "im Rahmen der TT-Finals"
    )
    assert not is_senior_dm_title("Nationale Deutsche Meisterschaften Jugend")
    assert not is_senior_dm_title("Nationale Deutsche Meisterschaften Schüler 2019")
    assert not is_senior_dm_title("Deutsche Meisterschaften Leistungsklassen")
    assert not is_senior_dm_title(
        "Deutsche Einzelmeisterschaften Seniorinnen und Senioren"
    )


def test_parse_subdir_response_handles_dots_and_rejects_errors() -> None:
    assert (
        parse_subdir_response(
            "./89._nationale_deutsche_meisterschaften_damen-herren_2021-08-28/index.html",
            mktt_id="471514ed",
        )
        == "89._nationale_deutsche_meisterschaften_damen-herren_2021-08-28"
    )
    expected_2026 = (
        "94_nationale_deutsche_meisterschaften_damen_erwachsene_"
        "im_rahmen_der_tt_finals_2026-06-05"
    )
    assert (
        parse_subdir_response(
            f"./{expected_2026}/index.html",
            mktt_id="9bcfb68a",
        )
        == expected_2026
    )
    for bad in ("", "<html>404 Not Found</html>", "../etc/passwd"):
        with pytest.raises(ApiPayloadError):
            parse_subdir_response(bad, mktt_id="9bcfb68a")


def test_parse_turnierinfo_xml_real_fixtures_and_xxe_guard() -> None:
    info_2026 = parse_turnierinfo_xml(
        (FIXTURES / "2026_turnierinfo.xml").read_text(encoding="utf-8")
    )
    assert info_2026["start_date"] == "2026-06-05"
    assert info_2026["city"] == "Erfurt"
    assert info_2026["last_updated_date"] == "2026-06-07"
    assert info_2026["last_updated_at"] is not None
    assert "+02:00" in info_2026["last_updated_at"]

    info_2021 = parse_turnierinfo_xml(
        (FIXTURES / "2021_turnierinfo.xml").read_text(encoding="utf-8")
    )
    assert info_2021["start_date"] == "2021-08-28"
    assert info_2021["city"] == "Bremen"
    assert info_2021["last_updated_date"] == "2021-08-29"

    xxe = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><item/>'
    with pytest.raises(ApiPayloadError, match="DOCTYPE"):
        parse_turnierinfo_xml(xxe)


# --- type navigation (group + KO discovery) ---------------------------------


def test_parse_type_navigation_2026_groups_and_2021_straight_ko() -> None:
    nav_2026 = parse_type_navigation(
        (FIXTURES / "2026_type_1.html").read_text(encoding="utf-8"),
        category="MS",
    )
    assert nav_2026["ko_files"] == ["ko_type_1_0_0.html"]
    assert [(g["draw_file"], g["group_label"]) for g in nav_2026["groups"]] == [
        ("group_9.html", "A"),
        ("group_10.html", "B"),
        ("group_11.html", "C"),
        ("group_12.html", "D"),
        ("group_13.html", "E"),
        ("group_14.html", "F"),
        ("group_15.html", "G"),
        ("group_16.html", "H"),
    ]

    nav_2021 = parse_type_navigation(
        (FIXTURES / "2021_ko_type_1_0_0.html").read_text(encoding="utf-8"),
        category="MS",
    )
    assert nav_2021["groups"] == []
    assert nav_2021["ko_files"] == ["ko_type_1_0_0.html"]


# --- starters.html ----------------------------------------------------------


def test_parse_starters_page_singles_only_and_umlauts() -> None:
    parsed = parse_starters_page(
        (FIXTURES / "2026_starters_excerpt.html").read_text(encoding="utf-8"),
        event_year=2026,
    )
    assert parsed["event_year"] == 2026
    players = parsed["players"]
    assert len(players) == 8
    by_id = {p["player_id"]: p for p in players}
    assert "2026:F:61" in by_id
    assert by_id["2026:F:61"]["full_name"] == "Luisa Düchting"
    assert by_id["2026:F:61"]["display_name_comma"] == "Düchting, Luisa"
    assert by_id["2026:F:60"]["club_name"] == "TTK Großburgwedel"
    assert by_id["2026:M:31"]["full_name"] == "Dang Qiu"
    assert by_id["2026:M:31"]["qttr_value"] == 2603
    assert by_id["2026:M:20"]["club_name"] == "1. FC Saarbrücken-TT"
    # Mixed-only entrants (65, 66) must NOT appear in senior singles starters.
    assert "2026:M:66" not in by_id
    assert "2026:F:65" not in by_id


# --- zeitplan.html (broken <TR><TR><HR> row repair) -------------------------


def test_parse_schedule_page_repairs_broken_tr_td_and_skips_doubles() -> None:
    parsed = parse_schedule_page(
        (FIXTURES / "2026_zeitplan_excerpt.html").read_text(encoding="utf-8"),
        event_year=2026,
        reference_date=date(2026, 6, 5),
    )
    slots = parsed["slots"]
    # 2 Damen groups + 1 Erwachsene group + 2 R16 + 2 Finals = 7 slots.
    # Mixed and Damen Doppel rows must be excluded.
    assert len(slots) == 7

    # First row immediately after <TR><TR><TD colspan='8'><HR></TD></TR> must survive!
    first_women_group = slots[0]
    assert first_women_group["category"] == "WS"
    assert first_women_group["round_code"] == "GROUP"
    assert first_women_group["group_label"] == "A"
    assert first_women_group["match_date"] == "2026-06-06"
    assert first_women_group["start_time_local"] == "10:00"
    assert first_women_group["p1_name_raw"] == "Neumann, Josephina"
    assert first_women_group["p2_name_raw"] == "Krüger, Lena"
    assert first_women_group["table_number"] == 1

    finals = [s for s in slots if s["round_code"] == "F"]
    assert len(finals) == 2
    assert finals[0]["category"] == "WS"
    assert finals[0]["match_date"] == "2026-06-07"
    assert finals[0]["start_time_local"] == "15:40"
    assert finals[1]["category"] == "MS"
    assert finals[1]["p1_name_raw"] == "Qiu, Dang"
    assert finals[1]["p2_name_raw"] == "Franziska, Patrick"


# --- group_*.html -----------------------------------------------------------


def test_parse_group_page_real_2026_group_a() -> None:
    parsed = parse_group_page(
        (FIXTURES / "2026_group_9.html").read_text(encoding="utf-8"),
        event_year=2026,
        category="MS",
        draw_file="group_9.html",
        reference_date=date(2026, 6, 5),
        group_label_hint="A",
    )
    assert parsed["group_label"] == "A"
    assert count_decided_matches(parsed) == 3
    matches = parsed["matches"]
    assert len(matches) == 3

    m1, m2, m3 = matches
    assert m1["match_key"] == "MS:GA:M1"
    assert m1["p1_name_raw"] == "Schweiger, Tom Fabian"
    assert m1["p2_name_raw"] == "Robben, Bennet"
    assert m1["overall_score_raw"] == "3-1"
    assert m1["game_scores_raw"] == ["11-5", "9-11", "11-7", "11-3"]
    assert m1["result_time_local"] == "10:25"

    assert m2["match_key"] == "MS:GA:M2"
    assert m2["overall_score_raw"] == "2-3"
    assert m2["game_scores_raw"] == ["9-11", "11-5", "4-11", "11-5", "9-11"]
    assert m2["winner_side_hint"] == 2

    assert m3["match_key"] == "MS:GA:M3"
    assert m3["overall_score_raw"] == "3-0"
    assert m3["game_scores_raw"] == ["11-5", "11-7", "11-9"]

    # Embedded group-page Zeitplan table with broken <TR><TR> must parse all 3 slots!
    assert len(parsed["schedule_slots"]) == 3
    assert parsed["schedule_slots"][0]["match_date"] == "2026-06-06"
    assert parsed["schedule_slots"][0]["start_time_local"] == "10:30"
    assert parsed["schedule_slots"][0]["table_number"] == 1
    assert parsed["schedule_slots"][0]["slot_source"] == "group_page"


# --- ko_type_*.html (tooltip order & 16/32 draw verification) ---------------


@pytest.mark.parametrize(
    ("fixture_name", "year", "category", "expected_draw", "expected_matches"),
    [
        ("2026_ko_type_1_0_0.html", 2026, "MS", 16, 15),
        ("2021_ko_type_1_0_0.html", 2021, "MS", 32, 31),
        ("2021_ko_type_2_0_0.html", 2021, "WS", 32, 31),
    ],
)
def test_parse_ko_page_real_fixtures_tooltip_player_order(
    fixture_name: str,
    year: int,
    category: str,
    expected_draw: int,
    expected_matches: int,
) -> None:
    parsed = parse_ko_page(
        (FIXTURES / fixture_name).read_text(encoding="utf-8"),
        event_year=year,
        category=category,  # type: ignore[arg-type]
        draw_file=f"ko_type_{1 if category == 'MS' else 2}_0_0.html",
    )
    assert parsed["draw_size"] == expected_draw
    assert len(parsed["matches"]) == expected_matches
    assert count_decided_matches(parsed) == expected_matches

    for match in parsed["matches"]:
        assert match["game_state"] == "Finished"
        assert match["is_bye"] is False
        assert match["is_walkover"] is False
        ov1, ov2 = (int(x) for x in match["overall_score_raw"].split("-"))
        g1 = sum(
            1
            for g in match["game_scores_raw"]
            if int(g.split("-")[0]) > int(g.split("-")[1])
        )
        g2 = sum(
            1
            for g in match["game_scores_raw"]
            if int(g.split("-")[1]) > int(g.split("-")[0])
        )
        # Verify 100% agreement between Top:Bottom score, tooltip, and winner.
        assert (g1, g2) == (ov1, ov2)
        expected_adv = match["p1_name_raw"] if ov1 > ov2 else match["p2_name_raw"]
        assert match["advancing_name_raw"] == expected_adv


# --- Walkovers, retirements, byes, scheduled, error shells ------------------


def test_parse_ko_walkover_bye_retirement_and_scheduled_edge_cases() -> None:
    # Minimal 4-draw KO bracket (7 rows x 3 cols: SF + F + Champion).
    html = (
        "<!DOCTYPE html><html><head><title>95. NDM</title></head><body>"
        '<div id="KO4"><table>'
        "<tr><td><span class='mktt_kowinner'>Alpha, A</span></td>"
        "<td></td><td></td></tr>"
        "<tr><td><span class='mktt_ko_ergebnisse' "
        "title='0 : 0\n0 : 0\n0 : 0\n0 : 0'>4 : 0</span></td>"
        "<td>Alpha, A</td><td></td></tr>"
        "<tr><td>Beta, B</td><td></td><td></td></tr>"
        "<tr><td></td><td></td><td></td></tr>"
        "<tr><td><span class='mktt_kowinner'>Gamma, C</span></td>"
        "<td></td><td></td></tr>"
        "<tr><td></td><td>Gamma, C</td><td></td></tr>"
        "<tr><td>Freilos</td><td></td><td></td></tr>"
        "</table></div></body></html>"
    )

    parsed = parse_ko_page(
        html,
        event_year=2027,
        category="MS",
        draw_file="ko_type_1_0_0.html",
    )
    by_key = {m["match_key"]: m for m in parsed["matches"]}

    # SF1: Alpha vs Beta with 0:0 games -> Finished walkover (counts as decided).
    sf1 = by_key["MS:SF:M1"]
    assert sf1["is_walkover"] is True
    assert sf1["game_state"] == "Finished"
    assert sf1["winner_side_hint"] == 1

    # SF2: Gamma vs Freilos -> Bye (does NOT count toward decided matches).
    sf2 = by_key["MS:SF:M2"]
    assert sf2["is_bye"] is True
    assert sf2["p2_name_raw"] is None

    # Final: Alpha vs Gamma, no score and no champion -> Scheduled.
    final = by_key["MS:F:M1"]
    assert final["game_state"] == "Scheduled"
    assert final["is_walkover"] is False
    assert count_decided_matches(parsed) == 1


def test_parse_group_walkover_retirement_and_unscored_tokens() -> None:
    html = (
        "<!DOCTYPE html><html><head><title>95. NDM</title></head><body>"
        "<td class='mktt_gruppenname'>Gruppe B</td>"
        "<table class='mktt_group_single_results'>"
        "<tr><th>Rd.</th><th>Uhrzeit</th><th>Spieler 1</th>"
        "<th>Spieler 2</th><th>Einzelsätze</th><th>Sätze</th></tr>"
        "<tr><td>1</td><td>10:00</td><td>A, A</td><td>B, B</td>"
        "<td>kampflos</td><td>3 : 0</td></tr>"
        "<tr><td>2</td><td>11:00</td><td>B, B</td><td>C, C</td>"
        "<td>11:8 | Aufgabe</td><td>0 : 3</td></tr>"
        "<tr><td>3</td><td>12:00</td><td>A, A</td><td>C, C</td>"
        "<td></td><td>0 : 0</td></tr>"
        "</table></body></html>"
    )

    parsed = parse_group_page(
        html,
        event_year=2027,
        category="WS",
        draw_file="group_2.html",
    )
    m1, m2, m3 = parsed["matches"]
    assert m1["is_walkover"] is True
    assert m1["result_hint"] == "WO"
    assert m1["game_state"] == "Finished"

    assert m2["result_hint"] == "RET"
    assert m2["game_state"] == "Finished"

    # Unscored 0:0 stub must stay Scheduled and NOT count as decided!
    assert m3["game_state"] == "Scheduled"
    assert count_decided_matches(parsed) == 2

    for zero_val in (None, "", "0", 0, False, "0-0", "0 : 0"):
        assert is_nonzero_score_token(zero_val) is False
    assert is_nonzero_score_token("3-1") is True
    assert is_nonzero_score_token(11) is True


def test_error_maintenance_pages_raise_api_payload_error() -> None:
    for title in ("404 Nicht gefunden", "Wartungsarbeiten", "503 Service Unavailable"):
        bad_html = f"<html><head><title>{title}</title></head><body>err</body></html>"
        with pytest.raises(ApiPayloadError, match="error/maintenance"):
            parse_starters_page(bad_html, event_year=2026)
