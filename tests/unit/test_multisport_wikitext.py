"""Unit tests for the multisport Wikipedia catalog and wikitext parser."""

from __future__ import annotations

from pathlib import Path

import pytest

from tt_stats.multisport import (
    MULTISPORT_PAGE_CATALOG,
    PAGE_SPECS_BY_KEY,
    PARSER_VERSION,
    MultisportPageSpec,
    extract_linked_titles,
    parse_page_wikitext,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "multisport"


def _load_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


class TestCatalogIntegrity:
    def test_catalog_contains_all_27_pages_across_12_events(self) -> None:
        assert len(MULTISPORT_PAGE_CATALOG) == 27
        assert len(PAGE_SPECS_BY_KEY) == 27
        events = {spec.event_key for spec in MULTISPORT_PAGE_CATALOG}
        assert len(events) == 12
        assert events == {
            "asian-games-2022",
            "asian-games-2026",
            "commonwealth-games-2022",
            "european-games-2023",
            "europe-top-16-2021",
            "european-championships-2022",
            "european-championships-2024",
            "summer-universiade-2025",
            "european-championships-2020",
            "europe-top-16-2022",
            "europe-top-16-2023",
            "europe-top-16-2024",
        }

    def test_catalog_keys_titles_roles_and_dates_are_valid(self) -> None:
        seen_lang_titles: set[tuple[str, str]] = set()
        for spec in MULTISPORT_PAGE_CATALOG:
            assert spec.lang in {"en", "de"}
            assert spec.page_role in {"ms", "ws", "mt", "wt", "both_singles"}
            assert spec.event_start_date <= spec.event_end_date
            assert spec.round_dates, f"Empty round_dates on {spec.page_key}"
            pair = (spec.lang, spec.page_title)
            assert pair not in seen_lang_titles
            seen_lang_titles.add(pair)
            for rcode, rdate in spec.round_dates.items():
                assert spec.event_start_date <= rdate <= spec.event_end_date, (
                    f"{spec.page_key} round {rcode} date {rdate} outside window"
                )

        # Verify 2022 Asian Games uses real 2023 dates (never copy-pasted 2018).
        ag22_ms = PAGE_SPECS_BY_KEY["ag2022_ms"]
        assert ag22_ms.round_dates["SF"] == "2023-10-02"
        assert ag22_ms.round_dates["F"] == "2023-10-02"
        assert PAGE_SPECS_BY_KEY["ag2022_ws"].round_dates["F"] == "2023-10-01"
        assert PAGE_SPECS_BY_KEY["cwg2022_ms"].country == "England"
        assert PAGE_SPECS_BY_KEY["top16_2021"].country == "Greece"


class TestTitleExtractionAndPlayerResolution:
    def test_extract_linked_titles_precleans_and_filters_namespaces(self) -> None:
        wikitext = (
            "\n== Men's singles ==\n"
            '<ref name="sched" />\n'
            "{{4TeamBracket\n"
            "| RD1=Semifinals\n"
            "| RD2=Final\n"
            "| RD1-seed1=[[#Group 1|Gr1]]\n"
            "| RD1-team1='''{{gold1}}{{RDseed|1}}{{flagicon|CHN}} "
            "[[Wang_Chuqin#Career|Wang C.]]'''<!-- comment [[Ignored Player]] -->\n"
            "| RD1-score1=4\n"
            "| RD1-team2={{flagicon|SVK}} [[wang Yang (table tennis)|Wang Yang]] "
            "[[File:Medal.svg|12px]] [[Category:Test]]\n"
            "| RD1-score2=1\n"
            "}}\n"
            "== Men's doubles ==\n"
            "{{4TeamBracket\n"
            "| RD1=Semifinals\n"
            "| RD1-team1=[[Doubles Only Player]]\n"
            "| RD1-score1=4\n"
            "| RD1-team2=[[Other Doubles Player]]\n"
            "| RD1-score2=0\n"
            "}}\n"
            "== References ==\n"
            "<ref>[[Reference Author]]</ref>\n"
        )
        titles = extract_linked_titles(wikitext)
        assert titles == ["Wang Chuqin", "Wang Yang (table tennis)"]

    def test_redirects_disambiguators_disambiguation_fallback_and_unlinked(
        self,
    ) -> None:
        spec = MultisportPageSpec(
            page_key="test_ms",
            event_key="test-event-2025",
            event_name="Test Event",
            event_type="Multi-Sport Games",
            lang="en",
            page_title="Test Event",
            page_role="ms",
            city="Berlin",
            country="Germany",
            continent_code="EU",
            timezone="Europe/Berlin",
            event_start_date="2025-05-01",
            event_end_date="2025-05-05",
            round_dates={"SF": "2025-05-04", "F": "2025-05-05"},
        )
        wikitext = (
            "\n===Finals===\n"
            "{{4TeamBracket\n"
            "| RD1=Semifinals\n"
            "| RD2=Final\n"
            "| RD1-team1='''{{bronze3}}{{RDseed|2}}{{flagicon|SVK}} "
            "[[Wang Yang (table tennis)|Wang Y.]]'''\n"
            "| RD1-score1=4\n"
            "| RD1-team2={{flagicon|KOR}} [[Shin Yubin]]\n"
            "| RD1-score2=2\n"
            "| RD1-team3='''{{flagicon|CHN}} [[Li Ming]]'''\n"
            "| RD1-score3=4\n"
            "| RD1-team4={{flagicon|GER}} Plain Unlinked Player\n"
            "| RD1-score4=0\n"
            "}}\n"
        )
        res = parse_page_wikitext(
            spec,
            wikitext,
            redirect_map={"Shin Yubin": "Shin Yu-bin"},
            disambiguation_titles={"Li Ming"},
        )
        assert res["parser_version"] == PARSER_VERSION
        assert len(res["matches"]) == 2
        m1, m2 = res["matches"]

        # Keep disambiguator in player_id/wiki_title, strip from full_name.
        assert m1["p1_id"] == "en:Wang Yang (table tennis)"
        assert m1["p1_wiki_title"] == "Wang Yang (table tennis)"
        assert m1["p1_name"] == "Wang Yang"
        # Flag template picked over medal and RDseed templates.
        assert m1["p1_country_raw"] == "SVK"

        # Redirect resolved.
        assert m1["p2_id"] == "en:Shin Yu-bin"
        assert m1["p2_wiki_title"] == "Shin Yu-bin"
        assert m1["p2_name"] == "Shin Yu-bin"

        # Disambiguation page falls back to event-scoped key.
        assert m2["p1_id"] == "en_scoped:test-event-2025:M:CHN:li-ming"
        assert m2["p1_wiki_title"] == "Li Ming"
        # Unlinked player falls back to unlinked event-scoped key.
        assert m2["p2_id"] == "en_unlinked:test-event-2025:M:GER:plain-unlinked-player"
        assert m2["p2_wiki_title"] is None

        players_by_id = {p["player_id"]: p for p in res["players"]}
        assert players_by_id[m2["p1_id"]]["is_disambiguation_fallback"] is True
        assert players_by_id[m2["p1_id"]]["is_wikilinked"] is True
        assert players_by_id[m2["p2_id"]]["is_wikilinked"] is False
        assert players_by_id[m2["p2_id"]]["is_disambiguation_fallback"] is False


class TestRealWikitextFixtures:
    def test_ag2022_ms_legs_nbsp_and_12_6_typo(self) -> None:
        spec = PAGE_SPECS_BY_KEY["ag2022_ms"]
        res = parse_page_wikitext(spec, _load_fixture("ag2022_ms_bracket.wikitext"))
        assert res["diagnostics"]["unparsed_blocks"] == []
        assert res["diagnostics"]["brackets_found"] == 2
        assert res["diagnostics"]["score_mismatches"] == 1

        typo_matches = [m for m in res["matches"] if m["has_score_mismatch"]]
        assert len(typo_matches) == 1
        tm = typo_matches[0]
        assert tm["p1_name"] == "Lin Yun-ju"
        assert tm["p2_name"] == "Amir Hossein Hodaei"
        assert tm["games"] == [[12, 6], [11, 6], [11, 2], [11, 6]]
        assert tm["winner_side"] == 1
        assert tm["data_tier"] == "A"
        assert tm["best_of"] == 7

        # Fan Zhendong QF has &nbsp; in games 5-7, which must be treated as empty.
        fan_qf = next(
            m
            for m in res["matches"]
            if m["round_code"] == "QF" and m["p1_name"] == "Fan Zhendong"
        )
        assert len(fan_qf["games"]) == 4
        assert fan_qf["has_score_mismatch"] is False

    def test_ag2026_ms_sets_cap_drops_stray_8th_game(self) -> None:
        spec = PAGE_SPECS_BY_KEY["ag2026_ms"]
        res = parse_page_wikitext(spec, _load_fixture("ag2026_ms_sets_cap.wikitext"))
        assert res["diagnostics"]["unparsed_blocks"] == []
        assert res["diagnostics"]["score_mismatches"] == 0

        harimoto_qf = next(
            m
            for m in res["matches"]
            if m["round_code"] == "QF" and m["p2_name"] == "Tomokazu Harimoto"
        )
        assert harimoto_qf["p1_name"] == "Noshad Alamiyan"
        assert len(harimoto_qf["games"]) == 7
        assert harimoto_qf["games_won_p1"] == 4
        assert harimoto_qf["games_won_p2"] == 3
        assert harimoto_qf["winner_side"] == 1
        assert harimoto_qf["has_score_mismatch"] is False

    def test_ag2026_mt_not_played_and_duplicate_pair_tie(self) -> None:
        spec = PAGE_SPECS_BY_KEY["ag2026_mt"]
        res = parse_page_wikitext(spec, _load_fixture("ag2026_mt_teambox.wikitext"))
        assert res["diagnostics"]["unparsed_blocks"] == []
        assert res["diagnostics"]["team_boxes_found"] == 2
        assert res["diagnostics"]["not_played_skipped"] == 2
        assert len(res["ties"]) == 2
        assert len(res["matches"]) == 8

        # CHN vs MAC had 3 played + 2 not played rubbers.
        chn_tie = next(t for t in res["ties"] if t["team_1_code"] == "CHN")
        assert chn_tie["team_1_score"] == 3
        assert chn_tie["team_2_score"] == 0
        assert chn_tie["tie_state"] == "Finished"
        assert chn_tie["match_date_local"] == "2026-09-20"

        # MAC vs QAT rubber 5 repeats rubber 2 pair and is logged in diagnostics.
        dups = res["diagnostics"]["duplicate_pair_ties"]
        assert len(dups) == 1
        assert dups[0]["first_rubber"] == 2
        assert dups[0]["duplicate_rubber"] == 5
        assert dups[0]["tie_id"] == "asian-games-2026:mt:GROUP:group-a:MAC:QAT"

    def test_cwg2022_groups_rowspan_stray_quote_wo_and_bronze(self) -> None:
        spec_ms = PAGE_SPECS_BY_KEY["cwg2022_ms"]
        res_ms = parse_page_wikitext(
            spec_ms, _load_fixture("cwg2022_groups_and_ko.wikitext")
        )
        assert res_ms["diagnostics"]["unparsed_blocks"] == []

        # Group 14 has 6 matches with rowspan=6 on Date and rowspan=2 on Time.
        g14 = [m for m in res_ms["matches"] if m["group_label"] == "Group 14"]
        assert len(g14) == 6
        assert all(m["match_date_local"] == "2022-08-03" for m in g14)
        assert g14[0]["match_time_local"] == "17:10"
        assert g14[1]["match_time_local"] == "17:10"

        # Group 9 stray trailing quote '''4'''-0' parses cleanly.
        cogill = next(m for m in res_ms["matches"] if m["p1_name"] == "Theo Cogill")
        assert cogill["games_won_p1"] == 4
        assert cogill["games_won_p2"] == 0
        assert cogill["has_score_mismatch"] is False

        # Group 3 9-22 typo is flagged.
        mutua = next(m for m in res_ms["matches"] if m["p2_name"] == "Brian Mutua")
        assert mutua["has_score_mismatch"] is True
        assert mutua["games"][0] == [9, 22]

        # Bronze medal match from 4TeamBracket 3rd- params.
        bronze = [m for m in res_ms["matches"] if m["round_code"] == "BRONZE"]
        assert len(bronze) == 1
        assert bronze[0]["best_of"] == 7

        # WS Group 6: Set 1 'w/o' overrides '''4'''-0 score.
        spec_ws = PAGE_SPECS_BY_KEY["cwg2022_ws"]
        res_ws = parse_page_wikitext(
            spec_ws, _load_fixture("cwg2022_ws_group_wo.wikitext")
        )
        morin = next(
            m
            for m in res_ws["matches"]
            if m["p1_name"] == "Katherine Morin" and m["p2_name"] == "Sonam Sultana"
        )
        assert morin["result_status"] == "WO"
        assert morin["data_tier"] == "B"
        assert morin["games"] == []
        assert morin["winner_side"] == 1

    def test_cwg2022_teamboxes_doubles_horizontal_bar_mismatch_and_repeat_tie(
        self,
    ) -> None:
        spec_mt = PAGE_SPECS_BY_KEY["cwg2022_mt"]
        res_mt = parse_page_wikitext(
            spec_mt, _load_fixture("cwg2022_mt_teambox.wikitext")
        )
        assert res_mt["diagnostics"]["unparsed_blocks"] == []
        assert len(res_mt["ties"]) == 3

        # IND vs SGP appears in both Group 3 and Final with distinct tie_ids.
        ind_sgp_ties = [
            t
            for t in res_mt["ties"]
            if {t["team_1_code"], t["team_2_code"]} == {"IND", "SGP"}
        ]
        assert len(ind_sgp_ties) == 2
        assert {t["round_code"] for t in ind_sgp_ties} == {"GROUP", "F"}
        assert len({t["tie_id"] for t in ind_sgp_ties}) == 2

        # Rubber 1 is doubles; doubles-only players stay out of singles registry.
        doubles = [m for m in res_mt["matches"] if m["discipline"] == "doubles"]
        assert len(doubles) == 3
        for dm in doubles:
            assert dm["rubber_number"] == 1
            assert dm["p1_partner_id"] is not None
            assert dm["p2_partner_id"] is not None

        # Edward Ly vs Jason Pontoise has 4 games (3-1) vs declared 3-0.
        ly_match = next(m for m in res_mt["matches"] if m["p1_name"] == "Edward Ly")
        assert ly_match["games_won_p1"] == 3
        assert ly_match["games_won_p2"] == 0
        assert len(ly_match["games"]) == 4
        assert ly_match["has_score_mismatch"] is True

        # WT mixed plain hyphen and U+2015 horizontal bar in one detail string.
        spec_wt = PAGE_SPECS_BY_KEY["cwg2022_wt"]
        res_wt = parse_page_wikitext(
            spec_wt, _load_fixture("cwg2022_wt_mixed_dash.wikitext")
        )
        assert res_wt["diagnostics"]["unparsed_blocks"] == []
        assert all(
            m["data_tier"] == "A" and len(m["games"]) >= 3 for m in res_wt["matches"]
        )
        assert all(not m["has_score_mismatch"] for m in res_wt["matches"])

    def test_eg2023_qual_bronze_wo_typo_and_teambox_wo(self) -> None:
        spec_ms = PAGE_SPECS_BY_KEY["eg2023_ms"]
        res_ms = parse_page_wikitext(
            spec_ms, _load_fixture("eg2023_ms_bracket.wikitext")
        )
        assert res_ms["diagnostics"]["unparsed_blocks"] == []

        # 2TeamBracket is QUAL Bo7.
        qual = [m for m in res_ms["matches"] if m["round_code"] == "QUAL"]
        assert len(qual) == 1
        assert qual[0]["best_of"] == 7
        assert qual[0]["has_score_mismatch"] is False

        # Bronze w/o Alexis Lebrun vs Andrej Gacina.
        bronze = next(m for m in res_ms["matches"] if m["round_code"] == "BRONZE")
        assert bronze["result_status"] == "WO"
        assert bronze["p1_name"] == "Alexis Lebrun"
        assert bronze["winner_side"] == 1

        # Dang Qiu vs Paul Drinkhall 11-19 typo keeps bolded winner_side=1.
        qiu = next(
            m
            for m in res_ms["matches"]
            if m["p1_name"] == "Dang Qiu" and m["p2_name"] == "Paul Drinkhall"
        )
        assert qiu["has_score_mismatch"] is True
        assert qiu["winner_side"] == 1
        assert qiu["games"][-1] == [11, 19]

        # WT teambox: strips <br>[... Report] from time and parses detail4=w/o.
        spec_wt = PAGE_SPECS_BY_KEY["eg2023_wt"]
        res_wt = parse_page_wikitext(
            spec_wt, _load_fixture("eg2023_wt_teambox.wikitext")
        )
        assert res_wt["diagnostics"]["unparsed_blocks"] == []
        assert res_wt["ties"][0]["match_time_local"] == "16:00"
        wo_rubber = next(m for m in res_wt["matches"] if m["rubber_number"] == 4)
        assert wo_rubber["result_status"] == "WO"
        assert wo_rubber["games"] == []
        assert wo_rubber["games_won_p1"] == 0
        assert wo_rubber["games_won_p2"] == 0
        assert wo_rubber["winner_side"] == 2
        assert wo_rubber["p1_name"] == "Sofia Polcanova"

    def test_ec2022_sports_table_prelim_and_tier_a_qf_dedupe(self) -> None:
        spec_ms = PAGE_SPECS_BY_KEY["ec2022_ms"]
        res_ms = parse_page_wikitext(
            spec_ms, _load_fixture("ec2022_ms_groups_prelim_qf.wikitext")
        )
        assert res_ms["diagnostics"]["unparsed_blocks"] == []
        assert res_ms["diagnostics"]["deduped_matches"] == 1

        # Group 1: team1=POL is Tomas Polansky (CZE), mirrored matches deduped to 3.
        grp = [m for m in res_ms["matches"] if m["round_code"] == "GROUP"]
        assert len(grp) == 3
        polansky_match = next(m for m in grp if m["p1_name"] == "Tomáš Polanský")
        assert polansky_match["p1_country_raw"] == "CZE"
        assert polansky_match["best_of"] == 5

        # Preliminary 32TeamBracket is QUAL Bo5.
        prelim = [m for m in res_ms["matches"] if m["round_code"] == "QUAL"]
        assert len(prelim) == 16
        assert all(m["best_of"] == 5 for m in prelim)

        # Overlapping QF prefers Section 1 Tier A over Finals Tier B.
        falck_qf = next(
            m
            for m in res_ms["matches"]
            if m["round_code"] == "QF" and m["p2_name"] == "Mattias Falck"
        )
        assert falck_qf["data_tier"] == "A"
        assert falck_qf["games_won_p1"] == 2
        assert falck_qf["games_won_p2"] == 4
        assert len(falck_qf["games"]) == 6

        # WS Group 24: non-ASCII code MES and dual W/O TOM vs ZEQ via win_/loss_.
        spec_ws = PAGE_SPECS_BY_KEY["ec2022_ws"]
        res_ws = parse_page_wikitext(
            spec_ws, _load_fixture("ec2022_ws_group_wo.wikitext")
        )
        assert res_ws["diagnostics"]["unparsed_blocks"] == []
        assert len(res_ws["matches"]) == 6
        wo_match = next(m for m in res_ws["matches"] if m["result_status"] == "WO")
        assert wo_match["p1_name"] == "Kateřina Tomanovská"
        assert wo_match["p2_name"] == "Linda Zeqiri"
        assert wo_match["winner_side"] == 1

    def test_universiade_cross_table_boldwinner_ret_and_mismatch(self) -> None:
        spec_ms = PAGE_SPECS_BY_KEY["uni2025_ms"]
        res_ms = parse_page_wikitext(
            spec_ms, _load_fixture("uni2025_ms_group_and_ko.wikitext")
        )
        assert res_ms["diagnostics"]["unparsed_blocks"] == []

        # Group 38 dual W/O Zandecki vs Faulkner resolved via W/L columns.
        g38_wo = next(
            m
            for m in res_ms["matches"]
            if m["group_label"] == "Group 38" and m["result_status"] == "WO"
        )
        assert g38_wo["p1_name"] == "Jan Zandecki"
        assert g38_wo["p2_name"] == "Adam Faulkner"
        assert g38_wo["winner_side"] == 1

        # KO R128 w/o Dursun vs Moldaliev.
        r128_wo = next(
            m
            for m in res_ms["matches"]
            if m["round_code"] == "R128" and m["result_status"] == "WO"
        )
        assert r128_wo["p2_name"] == "Uğurcan Dursun"
        assert r128_wo["winner_side"] == 2

        # WS RET Abraamian vs Harac + QF 0-5 mismatch Omoda vs Ng.
        spec_ws = PAGE_SPECS_BY_KEY["uni2025_ws"]
        res_ws = parse_page_wikitext(
            spec_ws, _load_fixture("uni2025_ws_ret_and_mismatch.wikitext")
        )
        assert res_ws["diagnostics"]["unparsed_blocks"] == []
        ret_match = next(m for m in res_ws["matches"] if m["result_status"] == "RET")
        assert ret_match["p1_name"] == "Elizabet Abraamian"
        assert ret_match["p2_name"] == "Ece Haraç"
        assert ret_match["winner_side"] == 1
        assert ret_match["games"] == [[11, 8], [11, 1], [11, 4]]

        omoda_qf = next(m for m in res_ws["matches"] if m["p1_name"] == "Kotomi Omoda")
        assert omoda_qf["has_score_mismatch"] is True
        assert omoda_qf["games_won_p1"] == 0
        assert omoda_qf["games_won_p2"] == 5
        assert omoda_qf["winner_side"] == 2

    def test_de_turnierplan_wo_ref_preclean_and_skip_doubles(self) -> None:
        spec_ec20 = PAGE_SPECS_BY_KEY["ec2020_de"]
        res_ec20 = parse_page_wikitext(
            spec_ec20, _load_fixture("de_ec2020_singles_and_skip_doubles.wikitext")
        )
        assert res_ec20["diagnostics"]["unparsed_blocks"] == []
        # Full 64-player men's singles = 63 matches; Turnierplan32-kompakt skipped.
        assert len(res_ec20["matches"]) == 63
        assert all(m["gender"] == "M" for m in res_ec20["matches"])
        assert all(m["discipline"] == "singles" for m in res_ec20["matches"])

        # Tokic vs Filus (en-dash vs '''4''') in R32 must be WO, not 4-0 PLAYED.
        tokic = next(
            m
            for m in res_ec20["matches"]
            if m["round_code"] == "R32" and m["p1_name"] == "Bojan Tokič"
        )
        assert tokic["result_status"] == "WO"
        assert tokic["winner_side"] == 2
        assert tokic["games_won_p1"] == 0
        assert tokic["games_won_p2"] == 0

        # de Top 16 2022: both genders, {{CODE|#}} countries, key disambiguator.
        spec_top22 = PAGE_SPECS_BY_KEY["top16_2022_de"]
        res_top22 = parse_page_wikitext(
            spec_top22, _load_fixture("de_top16_2022.wikitext")
        )
        assert res_top22["diagnostics"]["unparsed_blocks"] == []
        assert len(res_top22["matches"]) == 30
        assert sum(1 for m in res_top22["matches"] if m["gender"] == "M") == 15
        assert sum(1 for m in res_top22["matches"] if m["gender"] == "F") == 15
        wang = next(m for m in res_top22["matches"] if m["p2_name"] == "Wang Yang")
        assert wang["p2_id"] == "de:Wang Yang (Tischtennisspieler)"
        assert wang["p2_country_raw"] == "SVK"

    def test_team_page_ignores_standings_sports_table_and_overview_bracket(
        self,
    ) -> None:
        spec_mt = PAGE_SPECS_BY_KEY["ag2022_mt"]
        wikitext = (
            "\n=== Preliminary ===\n"
            "====Group A====\n"
            "{{#invoke:Sports table|main|style=WL\n"
            "|team1=CHN |team2=VIE\n"
            "|name_CHN={{flagIOC2|CHN|2022 Asian Games}}\n"
            "|name_VIE={{flagIOC2|VIE|2022 Asian Games}}\n"
            "|match_CHN_VIE=3-0\n"
            "}}\n"
            "{{AsianGamesTeambox\n"
            "|date = 22 September\n"
            "|team1 = {{flagIOC2-rt|CHN|2022 Asian Games}}\n"
            "|score1 = 3\n"
            "|score2 = 0\n"
            "|team2 = {{flagIOC2|VIE|2022 Asian Games}}\n"
            "|score1-1 = 3 |score2-1 = 0 |player1-1 = '''[[Wang Chuqin]]''' "
            "|player2-1 = [[Đinh Anh Hoàng]] |detail1 = 11-7, 12-10, 11-2\n"
            "|score1-2 = 3 |score2-2 = 0 |player1-2 = '''[[Ma Long]]''' "
            "|player2-2 = [[Nguyễn Anh Tú]] |detail2 = 11-8, 11-5, 11-3\n"
            "|score1-3 = 3 |score2-3 = 2 |player1-3 = '''[[Liang Jingkun]]''' "
            "|player2-3 = [[Đoàn Bá Tuấn Anh]] "
            "|detail3 = 11-0, 9-11, 8-11, 11-3, 11-8\n"
            "}}\n"
            "===Knockout round===\n"
            "{{16TeamBracket\n"
            "| RD1=Round of 16\n"
            "| RD1-team1={{flagIOC2|CHN|2022 Asian Games}}\n"
            "| RD1-score1=3\n"
            "| RD1-team2={{flagIOC2|VIE|2022 Asian Games}}\n"
            "| RD1-score2=0\n"
            "}}\n"
        )
        res = parse_page_wikitext(spec_mt, wikitext)
        assert res["diagnostics"]["team_boxes_found"] == 1
        assert res["diagnostics"]["brackets_found"] == 0
        assert res["diagnostics"]["group_tables_found"] == 0
        assert len(res["ties"]) == 1
        assert len(res["matches"]) == 3
        assert all(m["is_team_rubber"] is True for m in res["matches"])

    @pytest.mark.parametrize("page_key", sorted(PAGE_SPECS_BY_KEY))
    def test_empty_wikitext_returns_valid_empty_payload(self, page_key: str) -> None:
        spec = PAGE_SPECS_BY_KEY[page_key]
        res = parse_page_wikitext(spec, "")
        assert res["page_key"] == page_key
        assert res["event_key"] == spec.event_key
        assert res["matches"] == []
        assert res["ties"] == []
        assert res["players"] == []
        assert res["diagnostics"]["unparsed_blocks"] == []

    def test_ko_dedupe_prefers_section_rubber_id_regardless_of_order(self) -> None:
        spec = PAGE_SPECS_BY_KEY["ec2024_ms"]
        finals_block = (
            "=== Finals ===\n"
            "{{8TeamBracket\n"
            "| RD1=Quarterfinals\n"
            "| RD2=Semifinals\n"
            "| RD3=Final\n"
            "| RD1-team1='''{{flagathlete|[[Player Alpha]]|GER}}'''\n"
            "| RD1-score1=4\n"
            "| RD1-team2={{flagathlete|[[Player Beta]]|FRA}}\n"
            "| RD1-score2=2\n"
            "}}\n"
        )
        section_block = (
            "=== Section 1 ===\n"
            "{{16TeamBracket\n"
            "| RD1=Round of 64\n"
            "| RD2=Round of 32\n"
            "| RD3=Round of 16\n"
            "| RD4=Quarterfinals\n"
            "| RD4-team1='''{{flagathlete|[[Player Alpha]]|GER}}'''\n"
            "| RD4-score1=4\n"
            "| RD4-team2={{flagathlete|[[Player Beta]]|FRA}}\n"
            "| RD4-score2=2\n"
            "}}\n"
        )
        res_sec_first = parse_page_wikitext(spec, section_block + "\n" + finals_block)
        res_fin_first = parse_page_wikitext(spec, finals_block + "\n" + section_block)
        assert len(res_sec_first["matches"]) == 1
        assert len(res_fin_first["matches"]) == 1
        assert res_sec_first["matches"][0]["rubber_id"] == (
            "european-championships-2024:M:QF:sec1_m1"
        )
        assert (
            res_fin_first["matches"][0]["rubber_id"]
            == res_sec_first["matches"][0]["rubber_id"]
        )
        assert res_fin_first["diagnostics"]["deduped_matches"] == 1

    def test_cwg_group_tier_b_flags_invalid_set_score_and_ref_whitespace(self) -> None:
        spec = PAGE_SPECS_BY_KEY["cwg2022_ms"]
        wikitext = (
            "==Preliminary stage==\n"
            "===Group 1===\n"
            "<ref>Note with trailing space in closing tag</ref >\n"
            '{| class="wikitable"\n'
            "!Date !! Time !! Player 1 !! Score !! Player 2 "
            "!! Set 1 !! Set 2 !! Set 3 !! Set 4 !! Set 5 !! Set 6 !! Set 7\n"
            "|-\n"
            "|3 August || 10:00 || {{flagCGFathlete|[[Player One]]|ENG|2022}} "
            "|| '''3'''-1 || {{flagCGFathlete|[[Player Two]]|SCO|2022}} "
            "|| || || || || || ||\n"
            "|}\n"
        )
        res = parse_page_wikitext(spec, wikitext)
        assert res["diagnostics"]["unparsed_blocks"] == []
        assert len(res["matches"]) == 1
        match = res["matches"][0]
        assert match["data_tier"] == "B"
        assert match["has_score_mismatch"] is True
        assert res["diagnostics"]["score_mismatches"] == 1

    def test_non_player_event_redirects_are_ignored(self) -> None:
        spec_m = PAGE_SPECS_BY_KEY["ec2024_ms"]
        spec_w = PAGE_SPECS_BY_KEY["ec2024_ws"]
        bracket = (
            "=== Finals ===\n"
            "{{4TeamBracket\n"
            "| RD1=Semifinals\n"
            "| RD2=Final\n"
            "| RD1-team1='''{{flagathlete|[[%s]]|CRO}}'''\n"
            "| RD1-score1=4\n"
            "| RD1-team2={{flagathlete|[[Felix Lebrun]]|FRA}}\n"
            "| RD1-score2=2\n"
            "}}\n"
        )
        redirects = {
            "Filip Zeljko": "Croatia at the 2024 Summer Olympics",
            "Ivana Malobabić": "Croatia at the 2024 Summer Olympics",
            "Liu Yangzi": "Table tennis at the 2022 Commonwealth Games",
            "Felix Lebrun": "Félix Lebrun",
        }
        res_m = parse_page_wikitext(
            spec_m, bracket % "Filip Zeljko", redirect_map=redirects
        )
        res_w = parse_page_wikitext(
            spec_w, bracket % "Ivana Malobabić", redirect_map=redirects
        )
        assert res_m["matches"][0]["p1_id"] == "en:Filip Zeljko"
        assert res_m["matches"][0]["p2_id"] == "en:Félix Lebrun"
        assert res_w["matches"][0]["p1_id"] == "en:Ivana Malobabić"
        assert res_m["matches"][0]["p1_id"] != res_w["matches"][0]["p1_id"]
