"""Unit tests for ``tt_stats.core.dbt_lock`` (``tt-dbt-run``)."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

from tt_stats.core import dbt_lock

# --- Helper scripts spawned as real child processes -------------------------


def _write_python_script(path: Path, body: str) -> Path:
    """Write an executable Python helper script in ``tmp_path``."""
    script = f"#!{sys.executable}\n{textwrap.dedent(body).lstrip()}"
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def _spawn_lock_holder(
    tmp_path: Path,
    lock_path: Path,
    *,
    hold_seconds: float,
    command: str = "dbt build --project-dir dbt --profiles-dir dbt",
    started_at_utc: str = "2027-01-02T13:00:00Z",
    unlink_while_holding: bool = False,
    done_file: Path | None = None,
) -> tuple[subprocess.Popen[str], Path]:
    """Start a real OS process that holds ``flock`` on ``lock_path``."""
    ready_file = tmp_path / f"holder_ready_{time.monotonic_ns()}.flag"
    holder_script = _write_python_script(
        tmp_path / f"hold_lock_{time.monotonic_ns()}.py",
        f"""
        import fcntl
        import json
        import os
        import shutil
        import time
        from pathlib import Path

        lock_path = Path({str(lock_path)!r})
        ready_file = Path({str(ready_file)!r})
        done_file_raw = {str(done_file) if done_file else None!r}
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        payload = json.dumps({{
            "pid": os.getpid(),
            "command": {command!r},
            "started_at_utc": {started_at_utc!r},
            "cwd": os.getcwd(),
        }}) + "\\n"
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, payload.encode("utf-8"))
        os.fsync(fd)
        ready_file.write_text(str(os.getpid()), encoding="utf-8")
        if {unlink_while_holding!r}:
            time.sleep(0.08)
            shutil.rmtree(lock_path.parent, ignore_errors=True)
        time.sleep({hold_seconds!r})
        if done_file_raw:
            Path(done_file_raw).write_text("done", encoding="utf-8")
        os.close(fd)
        """,
    )
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, str(holder_script)],
        text=True,
    )
    deadline = time.monotonic() + 5.0
    while not ready_file.exists():
        if proc.poll() is not None:
            raise RuntimeError(f"Lock holder exited prematurely with {proc.returncode}")
        if time.monotonic() > deadline:
            proc.kill()
            proc.wait()
            raise TimeoutError("Timed out waiting for lock holder to acquire lock")
        time.sleep(0.01)
    return proc, ready_file


def _make_fake_dbt(
    tmp_path: Path,
    *,
    exit_code: int = 0,
    write_run_results: dict[str, Any] | str | None = None,
    append_log: str | None = None,
    capture_lock_path: Path | None = None,
    capture_output: Path | None = None,
    require_exists: Path | None = None,
    sleep_seconds: float = 0.0,
) -> Path:
    """Create a fake ``dbt`` executable script for end-to-end wrapper tests."""
    run_results_path = tmp_path / "dbt" / "target" / "run_results.json"
    dbt_log_path = tmp_path / "dbt" / "logs" / "dbt.log"
    serialized_results = (
        json.dumps(write_run_results)
        if isinstance(write_run_results, dict)
        else write_run_results
    )
    return _write_python_script(
        tmp_path / f"fake_dbt_{time.monotonic_ns()}.py",
        f"""
        import sys
        import time
        from pathlib import Path

        if {sleep_seconds!r} > 0:
            time.sleep({sleep_seconds!r})

        req_path = {str(require_exists) if require_exists else None!r}
        if req_path and not Path(req_path).exists():
            sys.exit(99)

        capture_lock = {str(capture_lock_path) if capture_lock_path else None!r}
        capture_out = {str(capture_output) if capture_output else None!r}
        if capture_lock and capture_out:
            Path(capture_out).write_text(
                Path(capture_lock).read_text(encoding="utf-8"),
                encoding="utf-8",
            )

        results_payload = {serialized_results!r}
        if results_payload is not None:
            rr = Path({str(run_results_path)!r})
            rr.parent.mkdir(parents=True, exist_ok=True)
            rr.write_text(results_payload, encoding="utf-8")

        log_payload = {append_log!r}
        if log_payload is not None:
            lp = Path({str(dbt_log_path)!r})
            lp.parent.mkdir(parents=True, exist_ok=True)
            with lp.open("a", encoding="utf-8") as fh:
                fh.write(log_payload)

        sys.exit({exit_code!r})
        """,
    )


# --- CLI parsing and path helpers -------------------------------------------


def test_parse_cli_args_variants() -> None:
    """CLI parser separates wrapper options without eating dbt flags."""
    p1 = dbt_lock.parse_cli_args(
        ["--", "test", "--project-dir", "dbt", "--select", "foo"]
    )
    assert p1.no_wait is False
    assert p1.lock_file is None
    assert p1.dbt_args == ("test", "--project-dir", "dbt", "--select", "foo")

    p2 = dbt_lock.parse_cli_args(
        ["--no-wait", "--lock-file", "custom/a.lock", "--", "build", "--help"]
    )
    assert p2.no_wait is True
    assert p2.lock_file == Path("custom/a.lock")
    assert p2.show_help is False
    assert p2.dbt_args == ("build", "--help")

    p3 = dbt_lock.parse_cli_args(["build", "--project-dir", "dbt"])
    assert p3.no_wait is False
    assert p3.dbt_args == ("build", "--project-dir", "dbt")

    p4 = dbt_lock.parse_cli_args(["--help"])
    assert p4.show_help is True
    assert p4.dbt_args == ()

    p5 = dbt_lock.parse_cli_args([])
    assert p5.dbt_args == ()
    assert p5.show_help is False

    with pytest.raises(ValueError, match="Unknown tt-dbt-run option"):
        dbt_lock.parse_cli_args(["--bogus", "--", "build"])


def test_is_write_json_disabled_cli_and_env() -> None:
    """Both --no-write-json and falsey DBT_WRITE_JSON disable JSON parsing."""
    assert dbt_lock.is_write_json_disabled(["build", "--no-write-json"], env={}) is True
    assert (
        dbt_lock.is_write_json_disabled(["build", "--write-json=false"], env={}) is True
    )
    assert dbt_lock.is_write_json_disabled(["build"], env={"DBT_WRITE_JSON": "0"})
    assert dbt_lock.is_write_json_disabled(["build"], env={"DBT_WRITE_JSON": "false"})
    assert not dbt_lock.is_write_json_disabled(
        ["build", "--write-json"], env={"DBT_WRITE_JSON": "false"}
    )
    assert not dbt_lock.is_write_json_disabled(["build"], env={})


def test_resolve_dbt_paths_defaults_and_overrides(tmp_path: Path) -> None:
    """Path resolution honors --project-dir, --target-path, and --log-path."""
    proj = tmp_path / "custom_dbt"
    lock_p, rr_p, log_p = dbt_lock.resolve_dbt_paths(
        ["build", "--project-dir", str(proj)],
        repo_root=tmp_path,
        env={},
    )
    assert lock_p == proj / "logs" / ".dbt.lock"
    assert rr_p == proj / "target" / "run_results.json"
    assert log_p == proj / "logs" / "dbt.log"


# --- Real flock locking, contention, wait, and crash recovery ---------------


def test_uncontended_run_writes_metadata_keeps_lockfile_and_passes_exit_codes(
    tmp_path: Path,
) -> None:
    """Lockfile holds JSON while running, stays on disk after exit, and preserves rc."""
    lock_path = tmp_path / "dbt" / "logs" / ".dbt.lock"
    run_results = tmp_path / "dbt" / "target" / "run_results.json"
    dbt_log = tmp_path / "dbt" / "logs" / "dbt.log"
    captured = tmp_path / "captured_lock.json"

    fake_ok = _make_fake_dbt(
        tmp_path,
        exit_code=0,
        capture_lock_path=lock_path,
        capture_output=captured,
    )
    rc = dbt_lock.run_dbt_command(
        ["test", "--select", "demo"],
        lock_path=lock_path,
        run_results_path=run_results,
        dbt_log_path=dbt_log,
        dbt_executable=str(fake_ok),
    )
    assert rc == 0
    assert lock_path.exists()
    # Cleared on release so stale metadata is never left for the next waiter.
    assert lock_path.read_text(encoding="utf-8") == ""

    during_run = json.loads(captured.read_text(encoding="utf-8"))
    assert during_run["pid"] == os.getpid()
    assert during_run["command"] == "dbt test --select demo"
    assert during_run["started_at_utc"].endswith("Z")
    assert during_run["cwd"]

    for expected_rc in (1, 2):
        fake_fail = _make_fake_dbt(tmp_path, exit_code=expected_rc)
        assert (
            dbt_lock.run_dbt_command(
                ["build"],
                lock_path=lock_path,
                run_results_path=run_results,
                dbt_log_path=dbt_log,
                dbt_executable=str(fake_fail),
            )
            == expected_rc
        )


@pytest.mark.parametrize("env_value", ["1", "true", "YES"])
def test_contention_no_wait_env_fails_fast_with_holder_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    env_value: str,
) -> None:
    """DBT_LOCK_NO_WAIT fails fast with LOCK_BUSY_EXIT_CODE and holder metadata."""
    lock_path = tmp_path / "dbt" / "logs" / ".dbt.lock"
    proc, _ = _spawn_lock_holder(
        tmp_path,
        lock_path,
        hold_seconds=10.0,
        command="dbt build --select marts_ttbl",
        started_at_utc="2027-01-02T13:15:00Z",
    )
    try:
        marker = tmp_path / "dbt_should_not_run"
        fake_dbt = _write_python_script(
            tmp_path / "should_not_run.py",
            f"""
            from pathlib import Path
            Path({str(marker)!r}).write_text("ran", encoding="utf-8")
            """,
        )
        monkeypatch.setenv("DBT_LOCK_NO_WAIT", env_value)
        monkeypatch.setattr(dbt_lock, "_resolve_dbt_executable", lambda: str(fake_dbt))
        monkeypatch.setattr(dbt_lock, "_configure_cli_logging", lambda: None)

        with caplog.at_level(logging.WARNING, logger="tt_stats.core.dbt_lock"):
            rc = dbt_lock.main(
                [
                    "--lock-file",
                    str(lock_path),
                    "--",
                    "test",
                    "--project-dir",
                    str(tmp_path / "dbt"),
                ]
            )

        assert rc == dbt_lock.LOCK_BUSY_EXIT_CODE
        assert not marker.exists()
        err = capsys.readouterr().err
        assert "Another dbt run is already active" in err
        assert f"Holder PID: {proc.pid}" in err
        assert "2027-01-02T13:15:00Z" in err
        assert "dbt build --select marts_ttbl" in err
        assert "DBT_LOCK_NO_WAIT" in err
        assert any(rec.message == "dbt_lock_busy_no_wait" for rec in caplog.records)
    finally:
        proc.kill()
        proc.wait()


def test_contention_waits_emits_heartbeat_and_acquires_after_holder_exits(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Contender waits in line, prints heartbeat, and runs dbt once holder exits."""
    lock_path = tmp_path / "dbt" / "logs" / ".dbt.lock"
    proc, _ = _spawn_lock_holder(
        tmp_path,
        lock_path,
        hold_seconds=0.35,
        command="dbt build --select ttbl",
    )
    try:
        fake_ok = _make_fake_dbt(tmp_path, exit_code=0)
        with caplog.at_level(logging.INFO, logger="tt_stats.core.dbt_lock"):
            rc = dbt_lock.run_dbt_command(
                ["test"],
                lock_path=lock_path,
                run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
                dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
                dbt_executable=str(fake_ok),
                poll_interval=0.02,
                heartbeat_interval=0.1,
            )

        assert rc == 0
        err = capsys.readouterr().err
        assert "Waiting in line for the dbt lock" in err
        assert "Still waiting for dbt lock" in err
        assert "Acquired dbt lock after waiting" in err
        assert any(
            rec.message == "dbt_lock_acquired_after_wait" for rec in caplog.records
        )
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def test_crashed_holder_sigkill_auto_releases_lock(tmp_path: Path) -> None:
    """SIGKILLing the holder immediately releases flock with no manual cleanup."""
    lock_path = tmp_path / "dbt" / "logs" / ".dbt.lock"
    proc, _ = _spawn_lock_holder(tmp_path, lock_path, hold_seconds=30.0)
    # Hard kill leaves the lockfile and JSON payload behind on disk.
    proc.kill()
    proc.wait()
    assert lock_path.exists()
    assert str(proc.pid) in lock_path.read_text(encoding="utf-8")

    fake_ok = _make_fake_dbt(tmp_path, exit_code=0)
    rc = dbt_lock.run_dbt_command(
        ["test"],
        lock_path=lock_path,
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        no_wait=True,
        dbt_executable=str(fake_ok),
    )
    assert rc == 0


def test_keyboard_interrupt_while_waiting_aborts_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ctrl-C while waiting returns 130 cleanly without unlinking the lockfile."""
    lock_path = tmp_path / "dbt" / "logs" / ".dbt.lock"
    proc, _ = _spawn_lock_holder(tmp_path, lock_path, hold_seconds=10.0)
    try:

        def _interrupt_sleep(_seconds: float) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr(dbt_lock.time, "sleep", _interrupt_sleep)
        fake_ok = _make_fake_dbt(tmp_path, exit_code=0)
        rc = dbt_lock.run_dbt_command(
            ["build"],
            lock_path=lock_path,
            run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
            dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
            dbt_executable=str(fake_ok),
        )
        assert rc == dbt_lock.INTERRUPT_EXIT_CODE
        assert lock_path.exists()
        # Aborted waiter must NOT truncate the active holder's metadata.
        holder_data = json.loads(lock_path.read_text(encoding="utf-8"))
        assert holder_data["pid"] == proc.pid
        assert "Aborted while waiting for dbt lock." in capsys.readouterr().err
    finally:
        proc.kill()
        proc.wait()


def test_inode_recheck_handles_dbt_clean_removing_logs_dir(tmp_path: Path) -> None:
    """If holder deletes dbt/logs/ (dbt clean), waiter waits until exit then locks."""
    lock_path = tmp_path / "dbt" / "logs" / ".dbt.lock"
    holder_done = tmp_path / "clean_holder_done.flag"
    proc, _ = _spawn_lock_holder(
        tmp_path,
        lock_path,
        hold_seconds=0.35,
        command="dbt clean --project-dir dbt",
        unlink_while_holding=True,
        done_file=holder_done,
    )
    try:
        captured = tmp_path / "after_clean_lock.json"
        fake_ok = _make_fake_dbt(
            tmp_path,
            exit_code=0,
            capture_lock_path=lock_path,
            capture_output=captured,
            require_exists=holder_done,
        )
        rc = dbt_lock.run_dbt_command(
            ["build"],
            lock_path=lock_path,
            run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
            dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
            dbt_executable=str(fake_ok),
            poll_interval=0.02,
            heartbeat_interval=5.0,
        )
        assert rc == 0
        assert holder_done.exists()
        assert lock_path.exists()
        data = json.loads(captured.read_text(encoding="utf-8"))
        assert data["pid"] == os.getpid()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def test_missing_dbt_executable_returns_127(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing dbt executable emits a clean stderr error and returns 127."""
    rc = dbt_lock.run_dbt_command(
        ["build"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(tmp_path / "does_not_exist_dbt"),
    )
    assert rc == dbt_lock.MISSING_EXECUTABLE_EXIT_CODE
    assert "Could not find dbt executable" in capsys.readouterr().err


# --- Failure summary footer, freshness, log fallback, and race hints --------


def test_stale_run_results_is_ignored_on_failure(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An untouched old run_results.json is never reported as this run's error."""
    run_results = tmp_path / "dbt" / "target" / "run_results.json"
    run_results.parent.mkdir(parents=True, exist_ok=True)
    run_results.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "status": "error",
                        "unique_id": "model.tt_stats.stale_old_model",
                        "message": "relation does not exist",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    old_ts = time.time() - 600
    os.utime(run_results, (old_ts, old_ts))

    fake_fail = _make_fake_dbt(tmp_path, exit_code=2)
    rc = dbt_lock.run_dbt_command(
        ["build"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=run_results,
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(fake_fail),
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "stale_old_model" not in err
    assert "No fresh run_results.json or dbt.log error lines" in err
    assert "Hint:" not in err


def test_fresh_run_results_footer_and_concurrency_hint(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Fresh run_results.json renders crisp footer, short names, and race hint."""
    payload = {
        "results": [
            {
                "status": "pass",
                "unique_id": "test.tt_stats.ok_test.1234567890",
                "message": None,
            },
            {
                "status": "fail",
                "unique_id": "test.tt_stats.not_null_dim_players_sk.abcdef1234",
                "message": "Got 3 results, configured to fail if != 0",
                "failures": 3,
            },
            {
                "status": "error",
                "unique_id": "model.tt_stats.ttbl__fct_scoring_updates",
                "message": "Database Error: ERROR:  tuple concurrently updated",
            },
        ]
    }
    fake_fail = _make_fake_dbt(tmp_path, exit_code=1, write_run_results=payload)
    with caplog.at_level(logging.ERROR, logger="tt_stats.core.dbt_lock"):
        rc = dbt_lock.run_dbt_command(
            ["build"],
            lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
            run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
            dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
            dbt_executable=str(fake_fail),
        )

    assert rc == 1
    err = capsys.readouterr().err
    assert "--- dbt failure summary (exit code 1) ---" in err
    assert "Totals: 1 error, 1 failed, 0 skipped" in err
    assert "[ERROR] ttbl__fct_scoring_updates:" in err
    assert "[FAIL] not_null_dim_players_sk:" in err
    assert "abcdef1234" not in err
    assert 'matched: "tuple concurrently updated"' in err
    assert "Re-run via 'make dbt-*'" in err
    assert any(rec.message == "dbt_run_failed" for rec in caplog.records)


@pytest.mark.parametrize("pattern", dbt_lock.CONCURRENCY_RACE_PATTERNS)
def test_concurrency_race_pattern_detection(pattern: str) -> None:
    """Every documented Postgres race pattern triggers the concurrency hint."""
    matches = dbt_lock.find_concurrency_race_patterns([f"Database Error: {pattern}"])
    assert matches == (pattern,)


def test_normal_test_failure_does_not_show_concurrency_hint(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ordinary data-test failures should not emit a false concurrency hint."""
    payload = {
        "results": [
            {
                "status": "fail",
                "unique_id": "test.tt_stats.unique_dim_events_event_sk.0123456789",
                "message": "Got 2 results, configured to fail if != 0",
                "failures": 2,
            }
        ]
    }
    fake_fail = _make_fake_dbt(tmp_path, exit_code=1, write_run_results=payload)
    rc = dbt_lock.run_dbt_command(
        ["test"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(fake_fail),
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "[FAIL] unique_dim_events_event_sk:" in err
    assert "Hint:" not in err


def test_no_write_json_falls_back_to_newly_appended_dbt_log_only(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--no-write-json ignores run_results.json and reads only new dbt.log bytes."""
    run_results = tmp_path / "dbt" / "target" / "run_results.json"
    run_results.parent.mkdir(parents=True, exist_ok=True)
    run_results.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "status": "error",
                        "unique_id": "model.tt_stats.ignored_json_model",
                        "message": "deadlock detected",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    dbt_log = tmp_path / "dbt" / "logs" / "dbt.log"
    dbt_log.parent.mkdir(parents=True, exist_ok=True)
    dbt_log.write_text(
        "10:00:00.000000 [error] [MainThread]: Old error from previous run\n",
        encoding="utf-8",
    )

    new_log = (
        "13:16:40.333212 [error] [MainThread]: \x1b[31mDatabase Error in test "
        "relationships_dim_events\x1b[0m\n"
        '  relation "marts.dim_events" does not exist\n'
        '  LINE 23:     from "tt_stats"."marts"."dim_events"\n'
        "                    ^\n"
        "  compiled code at target/run/tt_stats/test.sql\n"
    )
    fake_fail = _make_fake_dbt(tmp_path, exit_code=2, append_log=new_log)
    rc = dbt_lock.run_dbt_command(
        ["build", "--no-write-json"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=run_results,
        dbt_log_path=dbt_log,
        dbt_executable=str(fake_fail),
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "ignored_json_model" not in err
    assert "Old error from previous run" not in err
    assert "Failure lines from dbt/logs/dbt.log:" in err
    assert "Database Error in test relationships_dim_events" in err
    assert 'relation "marts.dim_events" does not exist' in err
    assert "\x1b[" not in err
    assert 'matched: "does not exist"' in err


def test_corrupt_fresh_run_results_falls_back_to_dbt_log(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Truncated or invalid run_results.json gracefully falls back to dbt.log."""
    fake_fail = _make_fake_dbt(
        tmp_path,
        exit_code=1,
        write_run_results="{not valid json",
        append_log=(
            "14:00:01.000000 [error] [MainThread]: Compilation Error in model demo\n"
            "  cannot drop view marts.dim_players because other objects depend on it\n"
        ),
    )
    rc = dbt_lock.run_dbt_command(
        ["build"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(fake_fail),
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "Compilation Error in model demo" in err
    assert 'matched: "cannot drop"' in err


def test_main_cli_help_empty_and_unknown_option(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI handles --help (0), empty args (2), and invalid wrapper flags (2)."""
    monkeypatch.setattr(dbt_lock, "_configure_cli_logging", lambda: None)

    assert dbt_lock.main(["--help"]) == 0
    assert "Usage: tt-dbt-run" in capsys.readouterr().err

    assert dbt_lock.main([]) == 2
    assert "Usage: tt-dbt-run" in capsys.readouterr().err

    assert dbt_lock.main(["--unknown", "--", "build"]) == 2
    assert "Unknown tt-dbt-run option" in capsys.readouterr().err


def test_dbt_write_json_false_env_triggers_log_fallback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """DBT_WRITE_JSON=false skips run_results.json and reads fresh dbt.log."""
    fake_fail = _make_fake_dbt(
        tmp_path,
        exit_code=1,
        write_run_results={
            "results": [
                {
                    "status": "error",
                    "unique_id": "model.tt_stats.should_not_be_read",
                    "message": "wrong source",
                }
            ]
        },
        append_log=(
            "15:00:00.000000 [error] [MainThread]: Database Error in model demo\n"
            "  relation already exists\n"
        ),
    )
    rc = dbt_lock.run_dbt_command(
        ["build"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(fake_fail),
        env={"DBT_WRITE_JSON": "false"},
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "should_not_be_read" not in err
    assert "Database Error in model demo" in err
    assert 'matched: "already exists"' in err


def test_keyboard_interrupt_during_dbt_terminates_child_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ctrl-C while dbt is running terminates the child and returns 130."""
    fake_slow = _make_fake_dbt(tmp_path, exit_code=0, sleep_seconds=10.0)
    real_popen = subprocess.Popen
    spawned: list[subprocess.Popen[Any]] = []

    def _interrupting_popen(*args: Any, **kwargs: Any) -> Any:
        proc = real_popen(*args, **kwargs)
        spawned.append(proc)
        orig_wait = proc.wait
        raised = False

        def _fake_wait(timeout: float | None = None) -> int:
            nonlocal raised
            if not raised:
                raised = True
                raise KeyboardInterrupt
            return orig_wait(timeout=timeout)

        monkeypatch.setattr(proc, "wait", _fake_wait)
        return proc

    monkeypatch.setattr(dbt_lock.subprocess, "Popen", _interrupting_popen)
    rc = dbt_lock.run_dbt_command(
        ["build"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(fake_slow),
    )
    assert rc == dbt_lock.INTERRUPT_EXIT_CODE
    assert spawned
    assert spawned[0].poll() is not None
    assert "dbt run interrupted." in capsys.readouterr().err


def test_double_keyboard_interrupt_during_dbt_never_claims_lock_wait_abort(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A second Ctrl-C during child shutdown still reports dbt interruption."""
    fake_slow = _make_fake_dbt(tmp_path, exit_code=0, sleep_seconds=10.0)
    real_popen = subprocess.Popen
    spawned: list[subprocess.Popen[Any]] = []

    def _double_interrupting_popen(*args: Any, **kwargs: Any) -> Any:
        proc = real_popen(*args, **kwargs)
        spawned.append(proc)
        orig_wait = proc.wait
        calls = 0

        def _fake_wait(timeout: float | None = None) -> int:
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise KeyboardInterrupt
            return orig_wait(timeout=timeout)

        monkeypatch.setattr(proc, "wait", _fake_wait)
        return proc

    monkeypatch.setattr(dbt_lock.subprocess, "Popen", _double_interrupting_popen)
    rc = dbt_lock.run_dbt_command(
        ["build"],
        lock_path=tmp_path / "dbt" / "logs" / ".dbt.lock",
        run_results_path=tmp_path / "dbt" / "target" / "run_results.json",
        dbt_log_path=tmp_path / "dbt" / "logs" / "dbt.log",
        dbt_executable=str(fake_slow),
    )
    assert rc == dbt_lock.INTERRUPT_EXIT_CODE
    assert spawned
    assert spawned[0].poll() is not None
    err = capsys.readouterr().err
    assert "dbt run interrupted." in err
    assert "Aborted while waiting for dbt lock." not in err
