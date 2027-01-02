"""Integration tests for the ``corrections`` schema (migration 032).

Runs against ``tt_stats_test``, verifying CHECK constraints, partial unique
indexes, reversible active/reverted lifecycles, append-only audit logging,
Postgres-side DOB redaction, and restore-mode audit suppression.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection
from psycopg.errors import CheckViolation, RaiseException, UniqueViolation

pytestmark = pytest.mark.integration


def _fetch_logs(
    conn: Connection[Any],
    *,
    table_name: str | None = None,
) -> list[dict[str, Any]]:
    if table_name is None:
        return conn.execute(
            "SELECT * FROM corrections.change_log ORDER BY log_id ASC;"
        ).fetchall()
    return conn.execute(
        """
        SELECT *
        FROM corrections.change_log
        WHERE table_name = %s
        ORDER BY log_id ASC;
        """,
        (table_name,),
    ).fetchall()


def test_player_identity_valid_shapes_and_lifecycle(
    db_connection: Connection[Any],
) -> None:
    """All 6 ADR 0019 override shapes save cleanly and support revert/reactivate."""
    rows = [
        # 1. WTT link
        ("ttbl", "p1", "119585", None, None, "wtt link"),
        # 2. WTT-only NONE block
        ("ttbl_damen", "p2", "NONE", None, None, "no wtt profile"),
        # 3. Intra-league merge
        ("ttbl", "p3-old", None, "ttbl", "p3-new", "duplicate season ID"),
        # 4. Cross-league anchor link
        ("tleague", "p4", None, "ttbl_damen", "p4-anchor", "cross league"),
        # 5. Cross-league-only NONE/NONE block
        ("tleague", "p5", None, "NONE", "NONE", "distinct domestic player"),
        # 6. Dual block (NONE/NONE/NONE)
        ("tleague", "p6", "NONE", "NONE", "NONE", "distinct from WTT and leagues"),
    ]
    for params in rows:
        db_connection.execute(
            """
            INSERT INTO corrections.player_identity (
                source_system,
                source_player_id,
                target_ittf_id,
                target_source_system,
                target_source_player_id,
                note
            )
            VALUES (%s, %s, %s, %s, %s, %s);
            """,
            params,
        )

    # Active partial unique index blocks duplicate active row for the same key.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.player_identity (
                source_system, source_player_id, target_ittf_id, note
            )
            VALUES ('ttbl', 'p1', '999999', 'conflicting active link');
            """
        )

    # Revert p1 -> frees the key for a new active correction.
    row1 = db_connection.execute(
        """
        UPDATE corrections.player_identity
        SET status = 'reverted'
        WHERE source_system = 'ttbl' AND source_player_id = 'p1'
        RETURNING correction_id;
        """
    ).fetchone()
    assert row1 is not None
    cid1 = int(row1["correction_id"])

    row2 = db_connection.execute(
        """
        INSERT INTO corrections.player_identity (
            source_system, source_player_id, target_ittf_id, note
        )
        VALUES ('ttbl', 'p1', '222222', 'corrected ITTF link')
        RETURNING correction_id;
        """
    ).fetchone()
    assert row2 is not None
    cid2 = int(row2["correction_id"])

    # Cannot reactivate row1 while row2 is still active.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            UPDATE corrections.player_identity
            SET status = 'active'
            WHERE correction_id = %s;
            """,
            (cid1,),
        )

    # Reverting row2 allows reactivating row1.
    db_connection.execute(
        "UPDATE corrections.player_identity SET status = 'reverted' "
        "WHERE correction_id = %s;",
        (cid2,),
    )
    db_connection.execute(
        "UPDATE corrections.player_identity SET status = 'active' "
        "WHERE correction_id = %s;",
        (cid1,),
    )

    logs = _fetch_logs(db_connection, table_name="player_identity")
    p1_actions = [log["action"] for log in logs if log["row_key"] == "ttbl|p1"]
    assert p1_actions == ["insert", "revert", "insert", "revert", "reactivate"]


@pytest.mark.parametrize(
    ("params", "description"),
    [
        (("TTBL", "p1", "119585", None, None), "uppercase source_system"),
        (("none", "p1", "119585", None, None), "reserved source_system 'none'"),
        (("wtt", "p1", "119585", None, None), "reserved source_system 'wtt'"),
        (("ittf", "p1", "119585", None, None), "reserved source_system 'ittf'"),
        (("ttbl", " p1 ", "119585", None, None), "untrimmed source_player_id"),
        (("ttbl", "p1\n", "119585", None, None), "newline in source_player_id"),
        (("ttbl", "p1", "none", None, None), "lowercase NONE block"),
        (("ttbl", "p1", "0123", None, None), "leading zero ITTF ID"),
        (("ttbl", "p1", "123456.0", None, None), "Excel float ITTF ID"),
        (
            ("ttbl", "p1", "1" + "0" * 18, None, None),
            "19-digit ITTF ID exceeds 18-digit BIGINT-safe guard",
        ),
        (("ttbl", "p1", None, None, None), "all target columns NULL"),
        (
            ("ttbl", "p1", "119585", "ttbl", "p2"),
            "both target_ittf_id and target_source set",
        ),
        (
            ("ttbl", "p1", "119585", "NONE", "NONE"),
            "numeric target_ittf_id combined with cross-league NONE block",
        ),
        (
            ("ttbl", "p1", None, "NONE", "p2"),
            "half cross-league NONE block",
        ),
        (
            ("ttbl", "p1", None, "ttbl", "p1"),
            "intra-league self-loop",
        ),
        (
            ("ttbl", "p1", None, "TTBL", "p2"),
            "uppercase target_source_system",
        ),
        (
            ("ttbl", "p1", None, "wtt", "119585"),
            "reserved target_source_system 'wtt'",
        ),
        (
            ("ttbl", "p1", None, "ittf", "119585"),
            "reserved target_source_system 'ittf'",
        ),
    ],
)
def test_player_identity_rejects_invalid_shapes(
    db_connection: Connection[Any],
    params: tuple[Any, ...],
    description: str,
) -> None:
    """CHECK constraints reject every invalid player_identity shape."""
    with (
        pytest.raises(CheckViolation, match="player_identity"),
        db_connection.transaction(),
    ):
        db_connection.execute(
            """
            INSERT INTO corrections.player_identity (
                source_system,
                source_player_id,
                target_ittf_id,
                target_source_system,
                target_source_player_id
            )
            VALUES (%s, %s, %s, %s, %s);
            """,
            params,
        )
    assert description


def test_player_profile_constraints_uniqueness_and_dob_redaction(
    db_connection: Connection[Any],
) -> None:
    """DOB values are redacted on insert/update/revert/delete and blocked raw."""
    secret_dob = date(1994, 7, 19)
    updated_dob = date(1994, 7, 20)

    # Valid ITTF-keyed profile with DOB and style.
    row = db_connection.execute(
        """
        INSERT INTO corrections.player_profile (ittf_id, dob, style, note)
        VALUES ('210921', %s, 'Defender', 'verified bio')
        RETURNING correction_id;
        """,
        (secret_dob,),
    ).fetchone()
    assert row is not None
    cid = int(row["correction_id"])

    # Duplicate active ITTF key is blocked.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            "INSERT INTO corrections.player_profile (ittf_id, hand) "
            "VALUES ('210921', 'Left');"
        )

    # Valid source-keyed profile with NULL DOB.
    db_connection.execute(
        """
        INSERT INTO corrections.player_profile (
            source_system, source_player_id, hand, grip, style
        )
        VALUES (
            'ttbl',
            'de02b952-d217-4c03-9cb9-47bf89b5aefc',
            'Right',
            'Shakehand',
            'Attacker'
        );
        """
    )

    # Duplicate active source key is blocked.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.player_profile (
                source_system, source_player_id, hand
            )
            VALUES ('ttbl', 'de02b952-d217-4c03-9cb9-47bf89b5aefc', 'Left');
            """
        )

    # Update DOB, revert, then delete: no raw date may appear anywhere in change_log.
    db_connection.execute(
        "UPDATE corrections.player_profile SET dob = %s WHERE correction_id = %s;",
        (updated_dob, cid),
    )
    db_connection.execute(
        """
        UPDATE corrections.player_profile
        SET status = 'reverted'
        WHERE correction_id = %s;
        """,
        (cid,),
    )
    db_connection.execute(
        "DELETE FROM corrections.player_profile WHERE correction_id = %s;",
        (cid,),
    )

    logs = _fetch_logs(db_connection, table_name="player_profile")
    ittf_logs = [log for log in logs if log["row_key"] == "ittf|210921"]
    assert [log["action"] for log in ittf_logs] == [
        "insert",
        "update",
        "revert",
        "delete",
    ]
    for log in ittf_logs:
        serialized = f"{log['before_row']} {log['after_row']}"
        assert secret_dob.isoformat() not in serialized
        assert updated_dob.isoformat() not in serialized
    assert ittf_logs[0]["after_row"]["dob"] == "[redacted]"
    assert ittf_logs[1]["before_row"]["dob"] == "[redacted]"
    assert ittf_logs[1]["after_row"]["dob"] == "[redacted]"
    assert ittf_logs[2]["before_row"]["dob"] == "[redacted]"
    assert ittf_logs[2]["after_row"]["dob"] == "[redacted]"
    assert ittf_logs[3]["before_row"]["dob"] == "[redacted]"
    assert ittf_logs[3]["after_row"] is None

    # Row with NULL dob keeps dob=None (not "[redacted]").
    src_logs = [
        log
        for log in logs
        if log["row_key"] == "ttbl|de02b952-d217-4c03-9cb9-47bf89b5aefc"
    ]
    assert len(src_logs) == 1
    assert src_logs[0]["after_row"]["dob"] is None

    # Direct INSERT into change_log with an unredacted DOB is blocked at table level.
    with pytest.raises(CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.change_log (
                table_name, action, row_key, after_row
            )
            VALUES (
                'player_profile',
                'restore',
                'ittf|210921',
                '{"dob": "1994-07-19"}'::jsonb
            );
            """
        )

    # Reject empty placeholders, reserved wtt/ittf source_system, bad enum/DOB.
    invalid_cases = [
        ("INSERT INTO corrections.player_profile (ittf_id) VALUES ('100001');", ()),
        (
            "INSERT INTO corrections.player_profile "
            "(ittf_id, source_system, source_player_id, hand) "
            "VALUES ('100001', 'ttbl', 'p1', 'Left');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile "
            "(source_system, source_player_id, hand) "
            "VALUES ('ittf', '210921', 'Left');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile "
            "(source_system, source_player_id, hand) "
            "VALUES ('wtt', '210921', 'Left');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile (ittf_id, hand) "
            "VALUES ('100001', 'Ambidextrous');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile (ittf_id, dob) "
            "VALUES ('100001', %s);",
            (date(1850, 1, 1),),
        ),
        (
            "INSERT INTO corrections.player_profile (ittf_id, country_code) "
            "VALUES ('100001', 'jam');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile (ittf_id, country_code) "
            "VALUES ('100001', 'JA');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile (ittf_id, country_code) "
            "VALUES ('100001', 'JAMA');",
            (),
        ),
        (
            "INSERT INTO corrections.player_profile (ittf_id, country_code) "
            "VALUES ('100001', '123');",
            (),
        ),
    ]
    for sql_stmt, params in invalid_cases:
        with pytest.raises(CheckViolation), db_connection.transaction():
            db_connection.execute(sql_stmt, params)

    # Country-code-only override satisfies player_profile_has_override_check.
    cc_row = db_connection.execute(
        """
        INSERT INTO corrections.player_profile (ittf_id, country_code)
        VALUES ('100002', 'JAM')
        RETURNING country_code;
        """
    ).fetchone()
    assert cc_row is not None
    assert cc_row["country_code"] == "JAM"


def test_event_sponsor_constraints_and_uniqueness(
    db_connection: Connection[Any],
) -> None:
    """event_sponsor checks source rules and allows one active row per event."""
    db_connection.execute(
        """
        INSERT INTO corrections.event_sponsor (
            event_id, ball_sponsor, table_sponsor, table_sponsor_source
        )
        VALUES
            (2345, 'DHS', 'San-Ei', 'manual'),
            (2410, NULL, 'Butterfly', 'gemini_youtube'),
            (2500, 'Double Fish', NULL, NULL);
        """
    )

    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.event_sponsor (event_id, table_sponsor)
            VALUES (2345, 'DHS');
            """
        )

    # table_sponsor_source requires table_sponsor.
    with pytest.raises(CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.event_sponsor (
                event_id, ball_sponsor, table_sponsor, table_sponsor_source
            )
            VALUES (2600, 'DHS', NULL, 'gemini_youtube');
            """
        )

    # At least one sponsor is required, and tab/newline padding is rejected.
    with pytest.raises(CheckViolation), db_connection.transaction():
        db_connection.execute(
            "INSERT INTO corrections.event_sponsor (event_id) VALUES (2601);"
        )
    with pytest.raises(CheckViolation), db_connection.transaction():
        db_connection.execute(
            "INSERT INTO corrections.event_sponsor (event_id, table_sponsor) "
            "VALUES (2602, E'DHS\\t');"
        )


def test_league_match_score_constraints_and_uniqueness(
    db_connection: Connection[Any],
) -> None:
    """league_match_score accepts team rubbers, OMIT, NULL codes, and tournaments."""
    db_connection.execute(
        """
        INSERT INTO corrections.league_match_score (
            source_system,
            match_key,
            tie_id,
            rubber_ordinal,
            overall_scores,
            results_game_scores,
            result_code,
            note
        )
        VALUES
            ('ttbl', 'rub-1', 'tie-1', 1, NULL, NULL, 'WO', 'unlabelled walkover'),
            ('ttbl', 'rub-2', 'tie-1', 2, '3-1', 'OMIT', 'PLAYED', 'corrupted points'),
            ('tleague', '777:2', '777', 2, NULL, '11-5,11-5,11-5', NULL, 'score typo'),
            (
                'ettu',
                'euro-2026-qf-1',
                NULL,
                NULL,
                '4-2',
                '11-8,9-11,11-7,11-9,8-11,11-6',
                'PLAYED',
                'standalone tournament'
            );
        """
    )

    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.league_match_score (
                source_system, match_key, tie_id, rubber_ordinal, result_code, note
            )
            VALUES ('ttbl', 'rub-1', 'tie-1', 1, 'RET', 'duplicate active key');
            """
        )

    invalid_inserts = [
        ("wtt", "m1", None, None, "3-0", None, "WO", "wrong table"),
        ("ittf", "m1", None, None, "3-0", None, "WO", "reserved ittf"),
        ("ttbl", "rub-3", "tie-2", None, None, None, "WO", "missing ordinal"),
        ("ttbl", "rub-4", "tie-2", 1, None, "11-0,11-0,11-0", "WO", "games on WO"),
        ("ttbl", "rub-5", "tie-2", 1, None, None, None, "empty override"),
        ("ttbl", "rub-6", "tie-2", 1, None, None, "WO", "\t\n "),
        ("ttbl", "rub-7", "tie-2", 1, "3-0 WO", None, "WO", "suffix in league overall"),
        ("ttbl", "rub-8", "tie-2", 1, None, "omit", "PLAYED", "lowercase omit"),
    ]
    for params in invalid_inserts:
        with pytest.raises(CheckViolation), db_connection.transaction():
            db_connection.execute(
                """
                INSERT INTO corrections.league_match_score (
                    source_system,
                    match_key,
                    tie_id,
                    rubber_ordinal,
                    overall_scores,
                    results_game_scores,
                    result_code,
                    note
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                """,
                params,
            )


def test_wtt_match_score_and_format_constraints(
    db_connection: Connection[Any],
) -> None:
    """wtt_match_score allows '0-3 WO'/rejects OMIT; format enforces unique scopes."""
    db_connection.execute(
        """
        INSERT INTO corrections.wtt_match_score (
            event_id, document_code, overall_scores, results_game_scores, note
        )
        VALUES
            (
                2615,
                'TTEWSINGLES-----------CON2000200----------',
                '0-3 WO',
                NULL,
                'missing WO suffix'
            ),
            (
                2234,
                'TTEWSINGLES-----------R32-000400----------',
                NULL,
                '9-11,10-12,14-16,3-11,0-0',
                'frozen game score'
            );
        """
    )

    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.wtt_match_score (
                event_id, document_code, overall_scores, note
            )
            VALUES (
                2615,
                'TTEWSINGLES-----------CON2000200----------',
                '3-0',
                'duplicate active WTT match'
            );
            """
        )

    # OMIT and game scores alongside a default suffix are disallowed in WTT scores.
    with pytest.raises(CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.wtt_match_score (
                event_id, document_code, results_game_scores, note
            )
            VALUES (2234, 'DOC-OMIT', 'OMIT', 'OMIT unsupported in WTT');
            """
        )
    with pytest.raises(CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.wtt_match_score (
                event_id, document_code, overall_scores, results_game_scores, note
            )
            VALUES (2234, 'DOC-WO-GAMES', '0-3 WO', '0-11,0-11,0-11', 'games on WO');
            """
        )

    # Valid WTT match format overrides (scope-based and document-code-only).
    db_connection.execute(
        """
        INSERT INTO corrections.wtt_match_format (
            override_id,
            event_id,
            discipline,
            is_team_rubber,
            round_code,
            document_code,
            match_format,
            best_of,
            scheduled_games,
            scoring_rule,
            note
        )
        VALUES
            (
                'tokyo_2020_singles',
                2345,
                'singles',
                FALSE,
                NULL,
                NULL,
                'best_of_7',
                7,
                NULL,
                'games_won',
                'Olympic bo7'
            ),
            (
                'world_cup_groups',
                3001,
                'singles',
                FALSE,
                'GROUP',
                NULL,
                'fixed_4_games',
                NULL,
                4,
                'games_won',
                '4-game groups'
            ),
            (
                'single_doc_fix',
                3002,
                NULL,
                NULL,
                NULL,
                'TTEMSINGLES-----------R32-000100----------',
                'best_of_5',
                5,
                NULL,
                'games_won',
                'exact match'
            );
        """
    )

    # Duplicate active override_id is blocked.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.wtt_match_format (
                override_id, event_id, discipline, match_format, best_of,
                scoring_rule, note
            )
            VALUES (
                'tokyo_2020_singles', 9998, 'singles', 'best_of_5', 5,
                'games_won', 'duplicate override_id'
            );
            """
        )

    # Duplicate active (event_id, document_code) with different metadata is blocked.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.wtt_match_format (
                override_id, event_id, discipline, round_code, document_code,
                match_format, best_of, scoring_rule, note
            )
            VALUES (
                'single_doc_fix_shadow',
                3002,
                'singles',
                'R32',
                'TTEMSINGLES-----------R32-000100----------',
                'best_of_7',
                7,
                'games_won',
                'shadowing same document_code'
            );
            """
        )

    # Duplicate active scope (even with NULL round_code/document_code) is blocked.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.wtt_match_format (
                override_id,
                event_id,
                discipline,
                is_team_rubber,
                round_code,
                document_code,
                match_format,
                best_of,
                scheduled_games,
                scoring_rule,
                note
            )
            VALUES (
                'tokyo_2020_singles_dup',
                2345,
                'singles',
                FALSE,
                NULL,
                NULL,
                'best_of_5',
                5,
                NULL,
                'games_won',
                'shadowing scope'
            );
            """
        )

    # Mismatched or NULL best_of / scheduled_games are blocked.
    bad_formats = [
        ("bad_format_mismatch", "best_of_7", 5, None),
        ("bad_format_null_best_of", "best_of_7", None, None),
        ("bad_format_null_fixed", "fixed_4_games", None, None),
        ("bad_format_both_set", "best_of_5", 5, 5),
    ]
    for override_id, match_format, best_of, scheduled_games in bad_formats:
        with pytest.raises(CheckViolation), db_connection.transaction():
            db_connection.execute(
                """
                INSERT INTO corrections.wtt_match_format (
                    override_id,
                    event_id,
                    discipline,
                    match_format,
                    best_of,
                    scheduled_games,
                    scoring_rule,
                    note
                )
                VALUES (%s, 9999, 'singles', %s, %s, %s, 'games_won', 'invalid');
                """,
                (override_id, match_format, best_of, scheduled_games),
            )


def test_dismissal_noop_update_promote_immutability_and_restore_mode(
    db_connection: Connection[Any],
) -> None:
    """Verify dismissal, no-op idempotency, promote, immutability, and restore."""
    # Even when change_log is completely empty, UPDATE and DELETE are blocked.
    with (
        pytest.raises(RaiseException, match="append-only"),
        db_connection.transaction(),
    ):
        db_connection.execute("UPDATE corrections.change_log SET note = 'tampered';")
    with (
        pytest.raises(RaiseException, match="append-only"),
        db_connection.transaction(),
    ):
        db_connection.execute("DELETE FROM corrections.change_log;")

    row = db_connection.execute(
        """
        INSERT INTO corrections.dismissal (check_name, source_system, item_key, note)
        VALUES (
            'players_possible_duplicates', 'ttbl', 'id-a|id-b', 'confirmed two players'
        )
        RETURNING correction_id, updated_at;
        """
    ).fetchone()
    assert row is not None
    cid = int(row["correction_id"])
    orig_updated_at = row["updated_at"]

    # Duplicate active dismissal key is blocked.
    with pytest.raises(UniqueViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO corrections.dismissal (
                check_name, source_system, item_key, note
            )
            VALUES (
                'players_possible_duplicates', 'ttbl', 'id-a|id-b', 'duplicate'
            );
            """
        )

    # No-op UPDATE (even attempting to mutate updated_at) keeps updated_at & skips log.
    future_ts = datetime.now(tz=UTC) + timedelta(days=5)
    after_noop = db_connection.execute(
        """
        UPDATE corrections.dismissal
        SET note = 'confirmed two players', updated_at = %s
        WHERE correction_id = %s
        RETURNING updated_at;
        """,
        (future_ts, cid),
    ).fetchone()
    assert after_noop is not None
    assert after_noop["updated_at"] == orig_updated_at
    assert len(_fetch_logs(db_connection, table_name="dismissal")) == 1

    # Real UPDATE bumps updated_at and logs 'update'.
    after_real = db_connection.execute(
        """
        UPDATE corrections.dismissal
        SET note = 'confirmed two distinct players'
        WHERE correction_id = %s
        RETURNING updated_at;
        """,
        (cid,),
    ).fetchone()
    assert after_real is not None
    assert after_real["updated_at"] >= orig_updated_at
    assert [
        log["action"] for log in _fetch_logs(db_connection, table_name="dismissal")
    ] == [
        "insert",
        "update",
    ]

    # Promote action GUC logs 'promote' on insert AND on reactivating a reverted row.
    with db_connection.transaction():
        db_connection.execute("SET LOCAL corrections.audit_action = 'promote';")
        p_row = db_connection.execute(
            """
            INSERT INTO corrections.player_profile (ittf_id, hand, note)
            VALUES ('555555', 'Left', 'promoted from ttbl:old-id')
            RETURNING correction_id;
            """
        ).fetchone()
    assert p_row is not None
    p_cid = int(p_row["correction_id"])
    db_connection.execute(
        "UPDATE corrections.player_profile SET status = 'reverted' "
        "WHERE correction_id = %s;",
        (p_cid,),
    )
    with db_connection.transaction():
        db_connection.execute("SET LOCAL corrections.audit_action = 'promote';")
        db_connection.execute(
            """
            UPDATE corrections.player_profile
            SET status = 'active', note = 're-promoted'
            WHERE correction_id = %s;
            """,
            (p_cid,),
        )
    profile_logs = _fetch_logs(db_connection, table_name="player_profile")
    assert [log["action"] for log in profile_logs] == ["promote", "revert", "promote"]

    # Restore mode supports 'on'/'true', skips audit, preserves timestamps,
    # allows snapshot/restore log insert, and keeps sequence collision-free.
    past_ts = datetime.now(tz=UTC) - timedelta(days=30)
    log_count_before = len(_fetch_logs(db_connection))
    with db_connection.transaction():
        db_connection.execute("SET LOCAL corrections.suppress_audit = true;")
        db_connection.execute(
            """
            INSERT INTO corrections.event_sponsor (
                correction_id,
                event_id,
                table_sponsor,
                table_sponsor_source,
                status,
                note,
                created_at,
                updated_at
            )
            VALUES (42, 9001, 'DHS', 'manual', 'active', 'restored', %s, %s);
            """,
            (past_ts, past_ts),
        )
        # Updating under suppress_audit also preserves explicit updated_at.
        updated_restored = db_connection.execute(
            """
            UPDATE corrections.event_sponsor
            SET note = 'restored v2', updated_at = %s
            WHERE correction_id = 42
            RETURNING updated_at;
            """,
            (past_ts,),
        ).fetchone()
        assert updated_restored is not None
        assert updated_restored["updated_at"] == past_ts
        db_connection.execute(
            """
            SELECT setval(
                pg_get_serial_sequence('corrections.event_sponsor', 'correction_id'),
                (SELECT max(correction_id) FROM corrections.event_sponsor),
                true
            );
            """
        )
    assert len(_fetch_logs(db_connection)) == log_count_before

    # Direct snapshot restore log entry is accepted.
    db_connection.execute(
        """
        INSERT INTO corrections.change_log (table_name, action, row_key, note)
        VALUES ('snapshot', 'restore', 'snapshot.json', 'restored 1 row');
        """
    )

    # Next normal insert gets correction_id > 42 and logs normally.
    next_row = db_connection.execute(
        """
        INSERT INTO corrections.event_sponsor (event_id, table_sponsor)
        VALUES (9002, 'Butterfly')
        RETURNING correction_id;
        """
    ).fetchone()
    assert next_row is not None
    assert int(next_row["correction_id"]) == 43
    sponsor_logs = _fetch_logs(db_connection, table_name="event_sponsor")
    assert len(sponsor_logs) == 1
    assert sponsor_logs[0]["action"] == "insert"
    assert sponsor_logs[0]["row_key"] == "9002"
