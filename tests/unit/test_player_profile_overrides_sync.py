"""Unit tests for syncing missing profiles into player_profile_overrides.csv."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tt_stats.players import profile_overrides_sync
from tt_stats.players.profile_overrides_sync import (
    PlayerProfileMetadata,
    merge_profile_override_rows,
    read_profile_overrides_csv,
    render_profile_overrides_csv,
    sync_profile_overrides_csv,
)


def test_merge_preserves_manual_edits_and_backfills_name_country_dob() -> None:
    existing = [
        # Legacy WTT row without source_system / source_player_id / country_code cols.
        {
            "ittf_id": "100001",
            "player_name": "",
            "dob": "",
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "notes": "Verified from WTT bio",
        },
        {
            "ittf_id": "100002",
            "source_system": "",
            "source_player_id": "",
            "player_name": "Existing Name",
            "country_code": "GER",
            "dob": "1995-05-10",
            "hand": "Left",
            "grip": "",
            "style": "",
            "notes": "",
        },
        # Existing TTBL-only row with manual style override preserved.
        {
            "ittf_id": "",
            "source_system": "ttbl",
            "source_player_id": "perm-ttbl-1",
            "player_name": "Max MUSTERMANN",
            "country_code": "",
            "dob": "",
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Defender",
            "notes": "Checked Bundesliga video",
        },
    ]
    warehouse = [
        PlayerProfileMetadata(
            ittf_id="100001",
            player_name="Alex MORGAN",
            country_code="USA",
            dob=date(1990, 1, 15),
            hand="Right",
            grip="Shakehand",
            style="Attacker",
            is_missing_profile=False,
        ),
        PlayerProfileMetadata(
            ittf_id="100002",
            player_name="Warehouse Name",
            country_code="FRA",
            dob=date(1995, 5, 10),
            hand="Right",
            grip="Shakehand",
            style=None,
            is_missing_profile=True,
        ),
        PlayerProfileMetadata(
            ittf_id="200500",
            player_name="Jane DOE",
            country_code="JPN",
            dob=date(2002, 11, 3),
            hand="Right",
            grip=None,
            style=None,
            is_missing_profile=True,
        ),
        PlayerProfileMetadata(
            ittf_id="99999",
            player_name="Bob SMITH",
            country_code="ENG",
            dob=None,
            hand=None,
            grip="Penhold",
            style="Attacker",
            is_missing_profile=True,
        ),
        PlayerProfileMetadata(
            ittf_id=None,
            source_system="ttbl",
            source_player_id="perm-ttbl-1",
            player_name="Max MUSTERMANN",
            country_code="GER",
            dob=date(2001, 4, 20),
            hand="Right",
            grip="Shakehand",
            style="Defender",
            is_missing_profile=False,
        ),
        PlayerProfileMetadata(
            ittf_id=None,
            source_system="ttbl",
            source_player_id="perm-ttbl-2",
            player_name="Lukas WEBER",
            country_code="GER",
            dob=date(2004, 8, 12),
            hand="Left",
            grip=None,
            style=None,
            is_missing_profile=True,
        ),
    ]

    rows, added, backfilled = merge_profile_override_rows(existing, warehouse)

    assert added == 3
    assert backfilled == 2
    assert [
        (r["ittf_id"], r["source_system"], r["source_player_id"]) for r in rows
    ] == [
        ("99999", "", ""),
        ("100001", "", ""),
        ("100002", "", ""),
        ("200500", "", ""),
        ("", "ttbl", "perm-ttbl-1"),
        ("", "ttbl", "perm-ttbl-2"),
    ]

    assert rows[0] == {
        "ittf_id": "99999",
        "source_system": "",
        "source_player_id": "",
        "player_name": "Bob SMITH",
        "country_code": "ENG",
        "dob": "",
        "hand": "",
        "grip": "Penhold",
        "style": "Attacker",
        "notes": "",
    }
    assert rows[1] == {
        "ittf_id": "100001",
        "source_system": "",
        "source_player_id": "",
        "player_name": "Alex MORGAN",
        "country_code": "USA",
        "dob": "1990-01-15",
        "hand": "Right",
        "grip": "Shakehand",
        "style": "Attacker",
        "notes": "Verified from WTT bio",
    }
    assert rows[2] == {
        "ittf_id": "100002",
        "source_system": "",
        "source_player_id": "",
        "player_name": "Existing Name",
        "country_code": "GER",
        "dob": "1995-05-10",
        "hand": "Left",
        "grip": "",
        "style": "",
        "notes": "",
    }
    assert rows[3] == {
        "ittf_id": "200500",
        "source_system": "",
        "source_player_id": "",
        "player_name": "Jane DOE",
        "country_code": "JPN",
        "dob": "2002-11-03",
        "hand": "Right",
        "grip": "",
        "style": "",
        "notes": "",
    }
    assert rows[4] == {
        "ittf_id": "",
        "source_system": "ttbl",
        "source_player_id": "perm-ttbl-1",
        "player_name": "Max MUSTERMANN",
        "country_code": "GER",
        "dob": "2001-04-20",
        "hand": "Right",
        "grip": "Shakehand",
        "style": "Defender",
        "notes": "Checked Bundesliga video",
    }
    assert rows[5] == {
        "ittf_id": "",
        "source_system": "ttbl",
        "source_player_id": "perm-ttbl-2",
        "player_name": "Lukas WEBER",
        "country_code": "GER",
        "dob": "2004-08-12",
        "hand": "Left",
        "grip": "",
        "style": "",
        "notes": "",
    }


def test_render_and_read_roundtrip(tmp_path: Path) -> None:
    rows = [
        {
            "ittf_id": "100001",
            "source_system": "",
            "source_player_id": "",
            "player_name": "Alex MORGAN",
            "country_code": "USA",
            "dob": "1990-01-15",
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "notes": "",
        },
        {
            "ittf_id": "",
            "source_system": "ttbl",
            "source_player_id": "perm-ttbl-2",
            "player_name": "Lukas WEBER",
            "country_code": "GER",
            "dob": "2004-08-12",
            "hand": "Left",
            "grip": "",
            "style": "",
            "notes": "",
        },
    ]
    csv_path = tmp_path / "player_profile_overrides.csv"
    csv_path.write_text(render_profile_overrides_csv(rows), encoding="utf-8")

    assert read_profile_overrides_csv(csv_path) == rows


def test_sync_skips_when_dim_players_missing(tmp_path: Path) -> None:
    csv_path = tmp_path / "player_profile_overrides.csv"
    mock_conn = MagicMock()
    mock_conn.execute.return_value.fetchone.return_value = {"has_dim_players": False}

    result = sync_profile_overrides_csv(csv_path=csv_path, conn=mock_conn)

    assert result.wrote_file is False
    assert (
        result.skipped_reason == "marts.dim_players, marts_ttbl.dim_players, "
        "marts_ttbl_damen.dim_players, or marts_tleague.dim_players "
        "not built yet"
    )
    assert not csv_path.exists()


def test_sync_writes_idempotently_and_cli_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_path = tmp_path / "player_profile_overrides.csv"
    conn = MagicMock()
    exists_cursor = MagicMock()
    exists_cursor.fetchone.return_value = {"has_dim_players": True}
    rows_cursor = MagicMock()
    rows_cursor.fetchall.return_value = [
        {
            "ittf_id": "200500",
            "source_system": None,
            "source_player_id": None,
            "player_name": "Jane DOE",
            "country_code": "JPN",
            "dob": date(2002, 11, 3),
            "hand": "Right",
            "grip": None,
            "style": None,
            "is_missing_profile": True,
        }
    ]
    conn.execute.side_effect = [
        exists_cursor,
        exists_cursor,
        rows_cursor,
        exists_cursor,
        exists_cursor,
        rows_cursor,
    ]

    first = sync_profile_overrides_csv(csv_path=csv_path, conn=conn)
    assert first.wrote_file is True
    assert first.added_rows == 1
    assert csv_path.exists()

    second = sync_profile_overrides_csv(csv_path=csv_path, conn=conn)
    assert second.wrote_file is False
    assert second.added_rows == 0

    monkeypatch.setattr(profile_overrides_sync, "configure_logging", lambda: None)
    monkeypatch.setattr(
        profile_overrides_sync, "sync_profile_overrides_csv", lambda _p: second
    )
    assert profile_overrides_sync.main(["--csv", str(csv_path)]) == 0
    assert "already up to date" in capsys.readouterr().out


def test_merge_promotes_reconciled_ttbl_row_to_ittf_without_losing_edits() -> None:
    existing = [
        {
            "ittf_id": "",
            "source_system": "ttbl",
            "source_player_id": "perm-ttbl-99",
            "player_name": "Yongyin Li",
            "country_code": "CHN",
            "dob": "1999-06-21",
            "hand": "Left",
            "grip": "Shakehand",
            "style": "Attacker",
            "notes": "Bundesliga video",
        }
    ]
    warehouse = [
        PlayerProfileMetadata(
            ittf_id="200999",
            player_name="LI Yongyin",
            country_code="CHN",
            dob=date(1999, 6, 21),
            hand="Left",
            grip="Shakehand",
            style=None,
            is_missing_profile=True,
        )
    ]
    redirects = {(1, "ttbl", "perm-ttbl-99"): (0, "200999", "")}

    rows, added, backfilled = merge_profile_override_rows(
        existing,
        warehouse,
        key_redirects=redirects,
    )

    assert added == 0
    assert backfilled == 1
    assert len(rows) == 1
    assert rows[0] == {
        "ittf_id": "200999",
        "source_system": "",
        "source_player_id": "",
        "player_name": "Yongyin Li",
        "country_code": "CHN",
        "dob": "1999-06-21",
        "hand": "Left",
        "grip": "Shakehand",
        "style": "Attacker",
        "notes": "Bundesliga video",
    }


def test_sync_redirects_ttbl_damen_rows_and_appends_damen_missing(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "player_profile_overrides.csv"
    csv_path.write_text(
        render_profile_overrides_csv(
            [
                {
                    "ittf_id": "",
                    "source_system": "ttbl_damen",
                    "source_player_id": "NU1227864",
                    "player_name": "Mateja Jeger Majstorovic",
                    "country_code": "CRO",
                    "dob": "",
                    "hand": "Right",
                    "grip": "Shakehand",
                    "style": "Attacker",
                    "notes": "Bundesliga Damen video",
                }
            ]
        ),
        encoding="utf-8",
    )

    conn = MagicMock()
    exists_cursor = MagicMock()
    exists_cursor.fetchone.return_value = {"has_dim_players": True}
    has_map_cursor = MagicMock()
    has_map_cursor.fetchone.return_value = {"has_id_map": True}
    redirect_cursor = MagicMock()
    redirect_cursor.fetchall.return_value = [
        {
            "raw_player_id": "NU1227864",
            "canonical_player_id": "NU1227864",
            "ittf_id": "112453",
        }
    ]
    rows_cursor = MagicMock()
    rows_cursor.fetchall.return_value = [
        {
            "ittf_id": "112453",
            "source_system": None,
            "source_player_id": None,
            "player_name": "Mateja JEGER",
            "country_code": "CRO",
            "dob": date(1995, 1, 13),
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "is_missing_profile": False,
        },
        {
            "ittf_id": None,
            "source_system": "ttbl_damen",
            "source_player_id": "NU141407",
            "player_name": "Qianhong Gotsch",
            "country_code": "GER",
            "dob": None,
            "hand": None,
            "grip": None,
            "style": None,
            "is_missing_profile": True,
        },
    ]
    conn.execute.side_effect = [
        exists_cursor,
        has_map_cursor,
        redirect_cursor,
        exists_cursor,
        rows_cursor,
    ]

    result = sync_profile_overrides_csv(csv_path=csv_path, conn=conn)

    assert result.wrote_file is True
    assert result.added_rows == 1
    assert result.backfilled_rows == 1
    synced = read_profile_overrides_csv(csv_path)
    assert synced == [
        {
            "ittf_id": "112453",
            "source_system": "",
            "source_player_id": "",
            "player_name": "Mateja Jeger Majstorovic",
            "country_code": "CRO",
            "dob": "1995-01-13",
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "notes": "Bundesliga Damen video",
        },
        {
            "ittf_id": "",
            "source_system": "ttbl_damen",
            "source_player_id": "NU141407",
            "player_name": "Qianhong Gotsch",
            "country_code": "GER",
            "dob": "",
            "hand": "",
            "grip": "",
            "style": "",
            "notes": "",
        },
    ]


def test_sync_redirects_tleague_rows_and_appends_tleague_missing(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "player_profile_overrides.csv"
    csv_path.write_text(
        render_profile_overrides_csv(
            [
                {
                    "ittf_id": "",
                    "source_system": "tleague",
                    "source_player_id": "30112",
                    "player_name": "Madoka Edahiro",
                    "country_code": "JPN",
                    "dob": "2004-02-13",
                    "hand": "Right",
                    "grip": "Shakehand",
                    "style": "Attacker",
                    "notes": "T.League video",
                }
            ]
        ),
        encoding="utf-8",
    )

    conn = MagicMock()
    exists_cursor = MagicMock()
    exists_cursor.fetchone.return_value = {"has_dim_players": True}
    has_map_cursor = MagicMock()
    has_map_cursor.fetchone.return_value = {"has_id_map": True}
    redirect_cursor = MagicMock()
    redirect_cursor.fetchall.return_value = [
        {
            "raw_player_id": "30112",
            "canonical_player_id": "30112",
            "ittf_id": "200893",
        }
    ]
    rows_cursor = MagicMock()
    rows_cursor.fetchall.return_value = [
        {
            "ittf_id": "200893",
            "source_system": None,
            "source_player_id": None,
            "player_name": "Ai EDAHIRO",
            "country_code": "JPN",
            "dob": date(2004, 2, 13),
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "is_missing_profile": False,
        },
        {
            "ittf_id": None,
            "source_system": "tleague",
            "source_player_id": "10147",
            "player_name": "カン ドンス",
            "country_code": None,
            "dob": None,
            "hand": None,
            "grip": None,
            "style": None,
            "is_missing_profile": True,
        },
    ]
    conn.execute.side_effect = [
        exists_cursor,
        has_map_cursor,
        redirect_cursor,
        exists_cursor,
        rows_cursor,
    ]

    result = sync_profile_overrides_csv(csv_path=csv_path, conn=conn)

    assert result.wrote_file is True
    assert result.added_rows == 1
    assert result.backfilled_rows == 1
    synced = read_profile_overrides_csv(csv_path)
    assert synced == [
        {
            "ittf_id": "200893",
            "source_system": "",
            "source_player_id": "",
            "player_name": "Madoka Edahiro",
            "country_code": "JPN",
            "dob": "2004-02-13",
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "notes": "T.League video",
        },
        {
            "ittf_id": "",
            "source_system": "tleague",
            "source_player_id": "10147",
            "player_name": "カン ドンス",
            "country_code": "",
            "dob": "",
            "hand": "",
            "grip": "",
            "style": "",
            "notes": "",
        },
    ]
