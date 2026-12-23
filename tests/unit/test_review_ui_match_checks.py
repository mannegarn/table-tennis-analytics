"""Unit tests for inline identity field comparison badges in Review UI."""

from tt_stats.review_ui.data import describe_identity_fields


def test_dob_country_match_marks_name_differs_and_dob_country_match() -> None:
    fields = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "dob_country",
            "source_name": "Cheng Jing Qi",
            "target_name": "CHENG Jingqi",
            "source_dob": "1994-03-07",
            "target_dob": "1994-03-07",
            "source_country": "CHN",
            "target_country": "CHN",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert fields == {
        "name": ("bad", "Differs"),
        "dob": ("good", "Matches"),
        "country": ("good", "Matches"),
        "gender": None,
        "conflict": None,
    }


def test_dob_off_by_days_and_years_are_called_out_inline() -> None:
    one_day = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Senri TSUKASA",
            "target_name": "Senri TSUKASA",
            "source_dob": "2005-10-30",
            "target_dob": "2005-10-29",
            "source_country": "JPN",
            "target_country": "JPN",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert one_day["name"] == ("good", "Matches")
    assert one_day["dob"] == ("bad", "Differs (1d)")
    assert one_day["country"] == ("good", "Matches")
    assert one_day["conflict"] is None

    one_year = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Xu Chenhao",
            "target_name": "XU Chenhao",
            "source_dob": "1996-03-29",
            "target_dob": "1995-03-29",
            "source_country": "CHN",
            "target_country": "CHN",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert one_year["dob"] == ("bad", "Differs (1 yr)")


def test_country_switch_and_missing_dob_cases() -> None:
    country_diff = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Yui Hamamoto",
            "target_name": "Yui HAMAMOTO",
            "source_dob": "1998-07-28",
            "target_dob": "1998-07-28",
            "source_country": "JPN",
            "target_country": "AUT",
            "same_country": "false",
            "sibling_count": "1",
        }
    )
    assert country_diff == {
        "name": ("good", "Matches"),
        "dob": ("good", "Matches"),
        "country": ("bad", "Differs"),
        "gender": None,
        "conflict": None,
    }

    no_league_dob = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Test Player",
            "target_name": "Test PLAYER",
            "source_dob": "",
            "target_dob": "1999-01-01",
            "source_country": "GER",
            "target_country": "GER",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert no_league_dob == {
        "name": ("good", "Matches"),
        "dob": ("muted", "No league DOB"),
        "country": ("good", "Matches"),
        "gender": None,
        "conflict": None,
    }


def test_wtt_gender_is_compared_only_when_the_row_carries_it() -> None:
    base = {
        "review_type": "wtt_match",
        "match_reason": "name_and_dob_country",
        "source_name": "Mima Ito",
        "target_name": "Mima ITO",
        "source_dob": "2000-10-21",
        "target_dob": "2000-10-21",
        "source_country": "JPN",
        "target_country": "JPN",
        "same_country": "true",
        "sibling_count": "1",
        "gender": "F",
    }
    same = describe_identity_fields({**base, "target_gender": "F"})
    assert same["gender"] == ("good", "Matches")
    assert same["conflict"] == ("warn", "Needs check")

    other = describe_identity_fields({**base, "target_gender": "M"})
    assert other["gender"] == ("bad", "Differs")
    assert other["conflict"] is None

    unknown = describe_identity_fields({**base, "target_gender": ""})
    assert unknown["gender"] == ("muted", "Missing")

    # Cross-league rows have no target_gender key: no gender check, and the
    # all-match conflict note still shows.
    cross = describe_identity_fields({**base, "review_type": "cross_league_match"})
    assert cross["gender"] is None
    assert cross["conflict"] == ("warn", "Needs check")


def test_all_fields_matching_flags_multiple_wtt_ids() -> None:
    multi = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_and_dob_country",
            "source_name": "Laurens Devos",
            "target_name": "Laurens DEVOS",
            "source_dob": "2000-08-15",
            "target_dob": "2000-08-15",
            "source_country": "BEL",
            "target_country": "BEL",
            "same_country": "true",
            "sibling_count": "2",
        }
    )
    assert multi == {
        "name": ("good", "Matches"),
        "dob": ("good", "Matches"),
        "country": ("good", "Matches"),
        "gender": None,
        "conflict": ("warn", "Multiple WTT IDs"),
    }


def test_fuzzy_and_subset_name_reasons_show_similar_warning_pill() -> None:
    for reason in ("fuzzy_name", "name_subset"):
        fields = describe_identity_fields(
            {
                "review_type": "wtt_match",
                "match_reason": reason,
                "source_name": "WEN Rubio",
                "target_name": "WEN Ruibo",
                "source_dob": "",
                "target_dob": "2007-01-24",
                "source_country": "CHN",
                "target_country": "CHN",
                "same_country": "true",
                "sibling_count": "1",
            }
        )
        assert fields["name"] == ("warn", "Similar")
        assert fields["conflict"] is None


def test_intra_match_reason_uses_fuzzy_reason_when_not_exact() -> None:
    from tt_stats.players.identity_review import _intra_match_reason

    assert _intra_match_reason({"fuzzy_match_reason": "name_subset"}) == "name_subset"
    assert _intra_match_reason({"fuzzy_match_reason": "fuzzy_name"}) == "fuzzy_name"
    assert (
        _intra_match_reason(
            {
                "player_1_dob": "2000-01-01",
                "player_2_dob": "2000-01-01",
                "player_1_country": "ESP",
                "player_2_country": "ESP",
                "fuzzy_match_reason": "name_subset",
            }
        )
        == "dob_country"
    )


def test_birth_year_only_compares_years_without_auto_match_conflict() -> None:
    same_year = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Jakub Dyjas",
            "target_name": "DYJAS Jakub",
            "source_dob": "1995",
            "target_dob": "1995-10-09",
            "source_country": "POL",
            "target_country": "POL",
            "same_country": "true",
            "sibling_count": "1",
            "gender": "M",
            "target_gender": "M",
        }
    )
    assert same_year == {
        "name": ("good", "Matches"),
        "dob": ("good", "Year matches"),
        "country": ("good", "Matches"),
        "gender": ("good", "Matches"),
        "conflict": None,
    }

    diff_year = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Jakub Dyjas",
            "target_name": "DYJAS Jakub",
            "source_dob": "1995",
            "target_dob": "1998-04-01",
            "source_country": "POL",
            "target_country": "POL",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert diff_year["dob"] == ("bad", "Year differs (3 yr)")

    both_years = describe_identity_fields(
        {
            "review_type": "intra_league_dup",
            "match_reason": "name_subset",
            "source_name": "Manush SHAH",
            "target_name": "Manush Utpalbhai SHAH",
            "source_dob": "2001",
            "target_dob": "2001",
            "source_country": "IND",
            "target_country": "IND",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert both_years["dob"] == ("good", "Year matches")

    missing_wtt_dob = describe_identity_fields(
        {
            "review_type": "wtt_match",
            "match_reason": "name_tokens",
            "source_name": "Test Player",
            "target_name": "PLAYER Test",
            "source_dob": "1995",
            "target_dob": "",
            "source_country": "POL",
            "target_country": "POL",
            "same_country": "true",
            "sibling_count": "1",
        }
    )
    assert missing_wtt_dob["dob"] == ("muted", "No WTT DOB")
