"""Unit tests for the Glicko-2 rating engine."""

from __future__ import annotations

from datetime import date

import pytest

from tt_stats.analytics.glicko2 import (
    Glicko2Config,
    MatchInput,
    PlayerState,
    PointMatchInput,
    SetMatchInput,
    TableTypeMatchInput,
    _point_share_score_for_p1,
    _set_share_score_for_p1,
    apply_inactivity_decay,
    compute_glicko2_ratings,
    compute_point_glicko2_ratings,
    compute_set_glicko2_ratings,
    compute_table_type_glicko2_ratings,
    expected_win_probability,
    update_player_state,
)


def test_glickman_paper_worked_example() -> None:
    """Verify against Mark Glickman's published Glicko-2 worked example.

    Player at (1500, RD=200, vol=0.06) with tau=0.5 plays three opponents:
    - (1400, RD=30): win (1.0)
    - (1550, RD=100): loss (0.0)
    - (1700, RD=300): loss (0.0)

    Expected updated values from Glickman's paper:
    - rating ≈ 1464.06
    - RD ≈ 151.52
    - volatility ≈ 0.05999
    """
    config = Glicko2Config(tau=0.5)
    player = PlayerState(rating=1500.0, rd=200.0, vol=0.06)
    opponents = [
        (PlayerState(rating=1400.0, rd=30.0, vol=0.06), 1.0),
        (PlayerState(rating=1550.0, rd=100.0, vol=0.06), 0.0),
        (PlayerState(rating=1700.0, rd=300.0, vol=0.06), 0.0),
    ]

    updated = update_player_state(player, opponents, config)

    assert updated.rating == pytest.approx(1464.06, abs=0.02)
    assert updated.rd == pytest.approx(151.52, abs=0.02)
    assert updated.vol == pytest.approx(0.05999, abs=1e-4)


def test_equal_players_win_and_draw_symmetry() -> None:
    """Symmetric initial players produce mirror rating changes on win and 0 on draw."""
    config = Glicko2Config()
    matches = [
        MatchInput(
            match_sk=1,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 1),
            p1_player_sk=101,
            p2_player_sk=102,
            winner_side=1,
        ),
        MatchInput(
            match_sk=2,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 2),
            p1_player_sk=201,
            p2_player_sk=202,
            winner_side=None,  # draw
        ),
    ]

    rows, players_rated = compute_glicko2_ratings(matches, config)

    assert players_rated == 4
    assert len(rows) == 2

    win_row = rows[0]
    assert win_row.p1_expected_win_prob == pytest.approx(0.5)
    assert win_row.p1_actual_score == 1.0
    assert win_row.p1_post_rating > 1500.0
    assert win_row.p2_post_rating < 1500.0
    assert (win_row.p1_post_rating - 1500.0) == pytest.approx(
        1500.0 - win_row.p2_post_rating
    )
    assert win_row.p1_post_rd == pytest.approx(win_row.p2_post_rd)

    draw_row = rows[1]
    assert draw_row.p1_actual_score == 0.5
    assert draw_row.p1_post_rating == pytest.approx(1500.0)
    assert draw_row.p2_post_rating == pytest.approx(1500.0)
    assert draw_row.p1_post_rd < 350.0


def test_zero_decay_by_default_and_optional_decay() -> None:
    """Default config applies zero RD decay; setting rd_decay_days increases RD."""
    state = PlayerState(
        rating=1800.0,
        rd=80.0,
        vol=0.06,
        last_date=date(2024, 1, 1),
    )
    later = date(2025, 1, 1)

    no_decay = apply_inactivity_decay(state, later, Glicko2Config(rd_decay_days=None))
    assert no_decay.rd == pytest.approx(80.0)

    with_decay = apply_inactivity_decay(state, later, Glicko2Config(rd_decay_days=30.0))
    assert with_decay.rd > 80.0
    assert with_decay.rd <= 350.0


def test_event_mode_uses_pre_event_ratings_for_all_matches_in_event() -> None:
    """In event mode, all matches in the same event see pre-event ratings."""
    config = Glicko2Config(update_mode="event")
    matches = [
        MatchInput(
            match_sk=1,
            event_sk=500,
            gender_category="women",
            rating_date=date(2025, 3, 1),
            p1_player_sk=1,
            p2_player_sk=2,
            winner_side=1,
        ),
        MatchInput(
            match_sk=2,
            event_sk=500,
            gender_category="women",
            rating_date=date(2025, 3, 2),
            p1_player_sk=1,
            p2_player_sk=3,
            winner_side=1,
        ),
    ]

    rows, _ = compute_glicko2_ratings(matches, config)
    assert rows[0].p1_pre_rating == pytest.approx(1500.0)
    assert rows[1].p1_pre_rating == pytest.approx(1500.0)
    assert rows[0].p1_post_rating == pytest.approx(rows[1].p1_post_rating)


def test_expected_win_probability_monotonic() -> None:
    """Higher-rated player always has >50% expected win probability."""
    strong = PlayerState(rating=1900.0, rd=60.0, vol=0.06)
    weak = PlayerState(rating=1500.0, rd=60.0, vol=0.06)

    prob = expected_win_probability(strong, weak)
    assert 0.5 < prob < 1.0
    assert expected_win_probability(weak, strong) == pytest.approx(1.0 - prob)


def test_config_validation() -> None:
    """Invalid Glicko-2 config values raise ValueError."""
    with pytest.raises(ValueError, match="initial_rd"):
        Glicko2Config(initial_rd=0.0)
    with pytest.raises(ValueError, match="tau"):
        Glicko2Config(tau=-0.1)
    with pytest.raises(ValueError, match="rd_decay_days"):
        Glicko2Config(rd_decay_days=0.0)


def test_table_type_glicko2_isolates_pools_and_ignores_other() -> None:
    """Asian and European table pools are isolated and 'Other' matches are ignored."""
    config = Glicko2Config()
    matches = [
        TableTypeMatchInput(
            match_sk=1,
            event_sk=10,
            gender_category="men",
            table_group="Asian",
            rating_date=date(2025, 1, 1),
            p1_player_sk=1,
            p2_player_sk=2,
            winner_side=1,
        ),
        TableTypeMatchInput(
            match_sk=2,
            event_sk=20,
            gender_category="men",
            table_group="European",
            rating_date=date(2025, 1, 2),
            p1_player_sk=1,
            p2_player_sk=3,
            winner_side=1,
        ),
        TableTypeMatchInput(
            match_sk=3,
            event_sk=30,
            gender_category="men",
            table_group="Other",
            rating_date=date(2025, 1, 3),
            p1_player_sk=1,
            p2_player_sk=4,
            winner_side=2,
        ),
    ]

    rows, players_rated = compute_table_type_glicko2_ratings(matches, config)

    assert len(rows) == 2
    assert players_rated == 3  # Players 1, 2, 3 (player 4 only played 'Other')

    asian_row, euro_row = rows
    assert asian_row.table_group == "Asian"
    assert euro_row.table_group == "European"
    assert asian_row.p1_pre_rating == pytest.approx(1500.0)
    assert euro_row.p1_pre_rating == pytest.approx(1500.0)
    assert euro_row.p1_pre_rd == pytest.approx(350.0)
    assert euro_row.p1_post_rating == pytest.approx(asian_row.p1_post_rating)
    assert euro_row.as_tuple()[3] == "European"
    assert euro_row.as_tuple()[5] == 1
    assert len(euro_row.as_tuple()) == 22

    empty_rows, empty_players = compute_table_type_glicko2_ratings(
        [matches[2]],
        config,
    )
    assert empty_rows == []
    assert empty_players == 0


def test_table_type_glicko2_isolates_gender_within_table_group() -> None:
    """Men's and Women's rating pools remain isolated inside each table group."""
    config = Glicko2Config(separate_gender_pools=True)
    matches = [
        TableTypeMatchInput(
            match_sk=1,
            event_sk=10,
            gender_category="men",
            table_group="Asian",
            rating_date=date(2025, 2, 1),
            p1_player_sk=10,
            p2_player_sk=20,
            winner_side=1,
        ),
        TableTypeMatchInput(
            match_sk=2,
            event_sk=10,
            gender_category="women",
            table_group="Asian",
            rating_date=date(2025, 2, 2),
            p1_player_sk=10,
            p2_player_sk=30,
            winner_side=2,
        ),
    ]

    rows, players_rated = compute_table_type_glicko2_ratings(matches, config)

    assert len(rows) == 2
    assert players_rated == 3
    assert rows[0].p1_post_rating > 1500.0
    assert rows[1].p1_pre_rating == pytest.approx(1500.0)
    assert rows[1].p1_pre_rd == pytest.approx(350.0)


def test_set_share_score_validation_and_values() -> None:
    """Fractional set score computes sets_won / total and rejects invalid counts."""
    assert _set_share_score_for_p1(3, 2) == pytest.approx(0.6)
    assert _set_share_score_for_p1(2, 3) == pytest.approx(0.4)
    assert _set_share_score_for_p1(3, 0) == pytest.approx(1.0)
    assert _set_share_score_for_p1(2, 2) == pytest.approx(0.5)

    with pytest.raises(ValueError, match="non-negative"):
        _set_share_score_for_p1(-1, 3)
    with pytest.raises(ValueError, match="positive"):
        _set_share_score_for_p1(0, 0)


def test_compute_set_glicko2_ratings_fractional_scaling_and_draws() -> None:
    """3-0 shifts ratings more than 3-2, 2-2 keeps 1500, and pools stay isolated."""
    config = Glicko2Config(separate_gender_pools=True)
    matches = [
        SetMatchInput(
            match_sk=1,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 1),
            p1_player_sk=1,
            p2_player_sk=2,
            games_won_p1=3,
            games_won_p2=0,
        ),
        SetMatchInput(
            match_sk=2,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 2),
            p1_player_sk=3,
            p2_player_sk=4,
            games_won_p1=3,
            games_won_p2=2,
        ),
        SetMatchInput(
            match_sk=3,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 3),
            p1_player_sk=5,
            p2_player_sk=6,
            games_won_p1=2,
            games_won_p2=2,
        ),
        SetMatchInput(
            match_sk=4,
            event_sk=10,
            gender_category="women",
            rating_date=date(2025, 1, 4),
            p1_player_sk=1,
            p2_player_sk=7,
            games_won_p1=1,
            games_won_p2=3,
        ),
    ]

    rows, players_rated = compute_set_glicko2_ratings(matches, config)

    assert len(rows) == 4
    assert players_rated == 7
    assert len(rows[0].as_tuple()) == 23
    assert [r.rating_seq for r in rows] == [1, 2, 3, 4]

    sweep, close, draw, women = rows
    assert sweep.p1_actual_score == pytest.approx(1.0)
    assert close.p1_actual_score == pytest.approx(0.6)
    assert sweep.p1_post_rating > close.p1_post_rating > 1500.0
    assert (sweep.p1_post_rating - 1500.0) == pytest.approx(
        1500.0 - sweep.p2_post_rating
    )
    assert (close.p1_post_rating - 1500.0) == pytest.approx(
        1500.0 - close.p2_post_rating
    )

    assert draw.p1_actual_score == pytest.approx(0.5)
    assert draw.p1_post_rating == pytest.approx(1500.0)
    assert draw.p2_post_rating == pytest.approx(1500.0)
    assert draw.p1_post_rd < 350.0

    # Player 1 in women's pool starts fresh at 1500 / 350.
    assert women.p1_pre_rating == pytest.approx(1500.0)
    assert women.p1_pre_rd == pytest.approx(350.0)
    assert women.p1_actual_score == pytest.approx(0.25)


def test_point_share_score_validation_and_values() -> None:
    """Fractional point score computes points_won / total and rejects bad inputs."""
    assert _point_share_score_for_p1(33, 22) == pytest.approx(0.6)
    assert _point_share_score_for_p1(25, 25) == pytest.approx(0.5)

    with pytest.raises(ValueError, match="non-negative"):
        _point_share_score_for_p1(-1, 30)
    with pytest.raises(ValueError, match="positive"):
        _point_share_score_for_p1(0, 0)


def test_compute_point_glicko2_ratings_scaling_draws_and_isolation() -> None:
    """Bigger point margin shifts ratings more; equal points keeps 1500."""
    config = Glicko2Config(separate_gender_pools=True)
    matches = [
        PointMatchInput(
            match_sk=1,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 1),
            p1_player_sk=1,
            p2_player_sk=2,
            points_won_p1=33,
            points_won_p2=15,
        ),
        PointMatchInput(
            match_sk=2,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 2),
            p1_player_sk=3,
            p2_player_sk=4,
            points_won_p1=45,
            points_won_p2=43,
        ),
        PointMatchInput(
            match_sk=3,
            event_sk=10,
            gender_category="men",
            rating_date=date(2025, 1, 3),
            p1_player_sk=5,
            p2_player_sk=6,
            points_won_p1=40,
            points_won_p2=40,
        ),
        PointMatchInput(
            match_sk=4,
            event_sk=10,
            gender_category="women",
            rating_date=date(2025, 1, 4),
            p1_player_sk=1,
            p2_player_sk=7,
            points_won_p1=20,
            points_won_p2=33,
        ),
    ]

    rows, players_rated = compute_point_glicko2_ratings(matches, config)

    assert len(rows) == 4
    assert players_rated == 7
    assert len(rows[0].as_tuple()) == 23
    assert [r.rating_seq for r in rows] == [1, 2, 3, 4]

    blowout, close, tie_pts, women = rows
    assert blowout.p1_actual_score == pytest.approx(33.0 / 48.0)
    assert close.p1_actual_score == pytest.approx(45.0 / 88.0)
    assert blowout.p1_post_rating > close.p1_post_rating > 1500.0
    assert (blowout.p1_post_rating - 1500.0) == pytest.approx(
        1500.0 - blowout.p2_post_rating
    )

    assert tie_pts.p1_actual_score == pytest.approx(0.5)
    assert tie_pts.p1_post_rating == pytest.approx(1500.0)
    assert tie_pts.p2_post_rating == pytest.approx(1500.0)
    assert tie_pts.p1_post_rd < 350.0

    assert women.p1_pre_rating == pytest.approx(1500.0)
    assert women.p1_pre_rd == pytest.approx(350.0)
    assert women.p1_actual_score == pytest.approx(20.0 / 53.0)


def test_rating_seq_tracks_same_day_replay_order() -> None:
    """rating_seq increments in replay order even when match_sk is out of order."""
    config = Glicko2Config()
    same_day = date(2025, 11, 9)
    matches = [
        MatchInput(
            match_sk=900,
            event_sk=1,
            gender_category="men",
            rating_date=same_day,
            p1_player_sk=1,
            p2_player_sk=2,
            winner_side=1,
        ),
        MatchInput(
            match_sk=100,
            event_sk=1,
            gender_category="men",
            rating_date=same_day,
            p1_player_sk=1,
            p2_player_sk=3,
            winner_side=2,
        ),
    ]

    rows, _ = compute_glicko2_ratings(matches, config)
    assert [r.match_sk for r in rows] == [900, 100]
    assert [r.rating_seq for r in rows] == [1, 2]
    assert rows[1].p1_pre_rating == pytest.approx(rows[0].p1_post_rating)
