"""Unit and security tests for the local-only Review UI shell."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from tt_stats.review_ui import ReviewUIConfig, SecurityConfig, create_app
from tt_stats.review_ui.cli import main as cli_main
from tt_stats.review_ui.data import discover_review_metadata
from tt_stats.review_ui.security import (
    CSP_POLICY,
    MAX_BODY_BYTES,
    PROXY_FORBIDDEN_HEADERS,
    SESSION_COOKIE_NAME,
    LocalSecurityMiddleware,
    _extract_csrf_from_body,
    _is_loopback_client,
    validate_loopback_host,
)


def _dummy_app(
    *,
    require_token: bool = True,
    db_called: list[bool] | None = None,
) -> tuple[Any, SecurityConfig]:
    sec = SecurityConfig(
        host="127.0.0.1",
        port=8505,
        require_token=require_token,
    )

    @contextmanager
    def _fail_db() -> Any:
        if db_called is not None:
            db_called.append(True)
        raise AssertionError("Database should not be queried on rejected request")
        yield  # pragma: no cover

    cfg = ReviewUIConfig(
        security=sec,
        connection_factory=_fail_db,
    )
    return create_app(cfg), sec


@pytest.mark.parametrize(
    ("raw_host", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("localhost", "localhost"),
        ("LOCALHOST", "localhost"),
        ("::1", "::1"),
        ("[::1]", "::1"),
    ],
)
def test_validate_loopback_host_accepts_loopback(raw_host: str, expected: str) -> None:
    assert validate_loopback_host(raw_host) == expected


@pytest.mark.parametrize(
    "bad_host",
    ["0.0.0.0", "::", "192.168.1.20", "10.0.0.5", "example.com", ""],  # noqa: S104
)
def test_validate_loopback_host_rejects_non_loopback(bad_host: str) -> None:
    with pytest.raises(ValueError, match="non-loopback"):
        validate_loopback_host(bad_host)


def test_cli_refuses_non_loopback_host(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["--host", "0.0.0.0", "--port", "8505"])  # noqa: S104
    assert rc == 2
    assert "non-loopback" in capsys.readouterr().err


def test_host_header_dns_rebinding_blocked() -> None:
    called: list[bool] = []
    app, sec = _dummy_app(require_token=True, db_called=called)
    client = TestClient(app, base_url="http://127.0.0.1:8505")

    for bad_host in (
        "evil.com",
        "evil.com:8505",
        "127.0.0.1.evil.com:8505",
        "192.168.1.5:8505",
    ):
        resp = client.get(
            f"/?token={sec.startup_token}",
            headers={"Host": bad_host},
            follow_redirects=False,
        )
        assert resp.status_code == 403
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["cache-control"] == "no-store, max-age=0"
        assert resp.headers["content-security-policy"] == CSP_POLICY
    assert not called


def test_startup_token_bootstrap_and_unauthenticated_gate() -> None:
    called: list[bool] = []
    app, sec = _dummy_app(require_token=True, db_called=called)
    client = TestClient(app, base_url="http://127.0.0.1:8505")

    # Unauthenticated GET / and /static/style.css are blocked before DB or files.
    unauth = client.get("/")
    assert unauth.status_code == 403
    assert unauth.headers["content-security-policy"] == CSP_POLICY
    assert unauth.headers["cache-control"] == "no-store, max-age=0"
    assert unauth.headers["x-content-type-options"] == "nosniff"
    assert unauth.headers["x-frame-options"] == "DENY"
    assert unauth.headers["referrer-policy"] == "same-origin"

    static_unauth = client.get("/static/style.css")
    assert static_unauth.status_code == 403
    assert not called

    # Bad startup token is rejected and never echoed back.
    bad_tok = client.get("/?token=wrong-secret-xyz")
    assert bad_tok.status_code == 403
    assert "wrong-secret-xyz" not in bad_tok.text

    # Valid startup token sets HttpOnly SameSite=Strict cookie and redirects to /.
    boot = client.get(
        f"/?token={sec.startup_token}",
        follow_redirects=False,
    )
    assert boot.status_code == 303
    assert boot.headers["location"] == "/"
    set_cookie = boot.headers["set-cookie"]
    assert f"{SESSION_COOKIE_NAME}={sec.session_cookie_value}" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=Strict" in set_cookie

    # Static asset succeeds once authenticated and carries security headers.
    css = client.get("/static/style.css")
    assert css.status_code == 200
    assert css.headers["content-security-policy"] == CSP_POLICY
    assert css.headers["cache-control"] == "no-store, max-age=0"
    assert not called


def test_origin_referer_csrf_and_body_cap_on_writes() -> None:
    app, sec = _dummy_app(require_token=True)
    client = TestClient(app, base_url="http://127.0.0.1:8505")
    client.get(f"/?token={sec.startup_token}", follow_redirects=False)

    # Missing Origin/Referer/Sec-Fetch-Site -> 403.
    r_no_origin = client.post("/", data={"_csrf": sec.csrf_token})
    assert r_no_origin.status_code == 403

    # Evil Origin -> 403.
    r_evil_origin = client.post(
        "/",
        headers={"Origin": "https://evil.example"},
        data={"_csrf": sec.csrf_token},
    )
    assert r_evil_origin.status_code == 403

    # Opaque null Origin -> 403.
    r_null_origin = client.post(
        "/",
        headers={"Origin": "null"},
        data={"_csrf": sec.csrf_token},
    )
    assert r_null_origin.status_code == 403

    # Cross-site Sec-Fetch-Site -> 403 even with matching Origin.
    r_cross = client.post(
        "/",
        headers={
            "Origin": "http://127.0.0.1:8505",
            "Sec-Fetch-Site": "cross-site",
        },
        data={"_csrf": sec.csrf_token},
    )
    assert r_cross.status_code == 403

    # Evil Referer (when Origin omitted) -> 403.
    r_evil_ref = client.post(
        "/",
        headers={"Referer": "https://evil.example/page"},
        data={"_csrf": sec.csrf_token},
    )
    assert r_evil_ref.status_code == 403

    # Valid Origin but missing or invalid CSRF token -> 403.
    r_no_csrf = client.post("/", headers={"Origin": "http://127.0.0.1:8505"}, data={})
    assert r_no_csrf.status_code == 403
    r_bad_csrf = client.post(
        "/",
        headers={"Origin": "http://127.0.0.1:8505"},
        data={"_csrf": "bad-token"},
    )
    assert r_bad_csrf.status_code == 403

    # Oversized body (> 1 MiB) -> 413.
    r_big = client.post(
        "/",
        headers={
            "Origin": "http://127.0.0.1:8505",
            "X-CSRF-Token": sec.csrf_token,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        content=b"a=" + (b"x" * (MAX_BODY_BYTES + 64)),
    )
    assert r_big.status_code == 413

    # Valid Origin + valid form _csrf passes middleware -> 405 on read-only route.
    r_ok_form = client.post(
        "/",
        headers={"Origin": "http://127.0.0.1:8505"},
        data={"_csrf": sec.csrf_token},
    )
    assert r_ok_form.status_code == 405

    # Valid Origin + valid X-CSRF-Token header passes middleware -> 405.
    r_ok_hdr = client.post(
        "/",
        headers={
            "Origin": "http://127.0.0.1:8505",
            "X-CSRF-Token": sec.csrf_token,
        },
    )
    assert r_ok_hdr.status_code == 405

    # Valid same-origin Referer + valid CSRF passes middleware -> 405.
    r_ok_ref = client.post(
        "/",
        headers={"Referer": "http://127.0.0.1:8505/done"},
        data={"_csrf": sec.csrf_token},
    )
    assert r_ok_ref.status_code == 405


def test_security_config_normalizes_ipv6_host_and_allows_loopback_hosts() -> None:
    sec = SecurityConfig(host="[::1]", port=8505, require_token=True)
    assert sec.host == "::1"
    assert sec.launch_url.startswith("http://[::1]:8505/?token=")
    assert "[[" not in sec.launch_url

    app, sec2 = _dummy_app(require_token=True)
    client = TestClient(app, base_url="http://127.0.0.1:8505")
    for good_host in ("LOCALHOST:8505", "[::1]:8505", "127.0.0.1:8505"):
        r = client.get(
            f"/?token={sec2.startup_token}",
            headers={"Host": good_host},
            follow_redirects=False,
        )
        assert r.status_code == 303

    for bad_host in ("localhost.:8505", "127.0.0.1:9999", ""):
        r = client.get(
            f"/?token={sec2.startup_token}",
            headers={"Host": bad_host},
            follow_redirects=False,
        )
        assert r.status_code == 403


def test_http_500_response_still_sets_all_security_headers() -> None:
    sec = SecurityConfig(host="127.0.0.1", port=8505, require_token=True)

    @contextmanager
    def _boom_db() -> Any:
        raise RuntimeError("simulated db outage")
        yield  # pragma: no cover

    app = create_app(ReviewUIConfig(security=sec, connection_factory=_boom_db))
    client = TestClient(
        app,
        base_url="http://127.0.0.1:8505",
        raise_server_exceptions=False,
    )
    client.get(f"/?token={sec.startup_token}", follow_redirects=False)
    r500 = client.get("/")
    assert r500.status_code == 500
    assert r500.headers["content-security-policy"] == CSP_POLICY
    assert r500.headers["cache-control"] == "no-store, max-age=0"
    assert r500.headers["x-content-type-options"] == "nosniff"
    assert r500.headers["x-frame-options"] == "DENY"
    assert r500.headers["referrer-policy"] == "same-origin"
    assert "simulated db outage" not in r500.text


def test_multipart_csrf_strictness_and_post_body_replay() -> None:
    sec = SecurityConfig(host="127.0.0.1", port=8505, require_token=True)
    boundary = "----TestBoundary123"
    ctype = f"multipart/form-data; boundary={boundary}"

    # Trailing CRLF inside CSRF value must NOT be stripped into a match.
    bad_mp = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="_csrf"\r\n\r\n'
        f"{sec.csrf_token}\r\n\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    assert _extract_csrf_from_body(ctype, bad_mp) != sec.csrf_token

    # Spoofed non-Content-Disposition header mentioning name="_csrf" is ignored.
    spoof_mp = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="other"\r\n'
        'X-Fake: name="_csrf"\r\n\r\n'
        f"{sec.csrf_token}\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    assert _extract_csrf_from_body(ctype, spoof_mp) is None

    # End-to-end replay check: downstream Starlette route reads request.form() cleanly.
    async def _echo_form(request: Request) -> JSONResponse:
        form = await request.form()
        return JSONResponse({"field": form.get("field"), "csrf": form.get("_csrf")})

    mini_app = Starlette(
        routes=[Route("/echo", endpoint=_echo_form, methods=["POST"])],
        middleware=[Middleware(LocalSecurityMiddleware, config=sec)],
    )
    client = TestClient(mini_app, base_url="http://127.0.0.1:8505")
    client.get(f"/?token={sec.startup_token}", follow_redirects=False)

    r_url = client.post(
        "/echo",
        headers={"Origin": "http://127.0.0.1:8505"},
        data={"_csrf": sec.csrf_token, "field": "hello"},
    )
    assert r_url.status_code == 200
    assert r_url.json() == {"field": "hello", "csrf": sec.csrf_token}

    r_mp = client.post(
        "/echo",
        headers={"Origin": "http://127.0.0.1:8505"},
        files={"_csrf": (None, sec.csrf_token), "field": (None, "world")},
    )
    assert r_mp.status_code == 200
    assert r_mp.json() == {"field": "world", "csrf": sec.csrf_token}


def test_discover_review_metadata_picks_up_future_league_automatically(
    tmp_path: Path,
) -> None:
    """Adding League #5 (e.g. ETTU) in dbt manifest auto-registers in the Review UI."""
    dbt_dir = tmp_path / "dbt"
    target_dir = dbt_dir / "target"
    target_dir.mkdir(parents=True)
    outside = tmp_path / "secret.sql"
    outside.write_text("select 999;", encoding="utf-8")

    manifest = {
        "nodes": {
            "model.tt_stats.stg_ettu__rubbers": {
                "resource_type": "model",
                "name": "stg_ettu__rubbers",
                "schema": "staging_ettu",
            },
            "model.tt_stats.ettu__dim_players": {
                "resource_type": "model",
                "name": "ettu__dim_players",
                "schema": "marts_ettu",
            },
            "test.tt_stats.warn_disabled_test": {
                "resource_type": "test",
                "name": "warn_disabled_test",
                "compiled_code": "select 1;",
                "config": {
                    "enabled": False,
                    "meta": {
                        "review_ui": {
                            "tab": "scores",
                            "check_name": "disabled",
                            "source_system": "ettu",
                            "key_columns": ["rubber_id"],
                        }
                    },
                },
            },
            "test.tt_stats.warn_escape_path": {
                "resource_type": "test",
                "name": "warn_escape_path",
                "compiled_path": "../secret.sql",
                "config": {
                    "meta": {
                        "review_ui": {
                            "tab": "scores",
                            "check_name": "escape_attempt",
                            "source_system": "ettu",
                            "key_columns": ["rubber_id"],
                        }
                    }
                },
            },
            "test.tt_stats.warn_int_ettu_suspected_defaults": {
                "resource_type": "test",
                "name": "warn_int_ettu_suspected_defaults",
                "description": "ETTU suspected defaults",
                "compiled_code": "select 'e1' as rubber_id;",
                "config": {
                    "meta": {
                        "review_ui": {
                            "tab": "scores",
                            "check_name": "senior_singles_suspected_defaults",
                            "source_system": "ettu",
                            "key_columns": ["rubber_id"],
                        }
                    }
                },
            },
            "test.tt_stats.assert_ettu_match_score_overrides_valid": {
                "resource_type": "test",
                "name": "assert_ettu_match_score_overrides_valid",
                "test_metadata": {
                    "name": "match_score_overrides_valid",
                    "kwargs": {
                        "model": (
                            "{{ get_where_subquery("
                            "ref('ettu_match_score_overrides')) }}"
                        ),
                        "staging_rubbers_model": "stg_ettu__rubbers",
                        "tie_id_column": "tie_id",
                        "rubber_ordinal_column": "rubber_ordinal",
                        "unassigned_player_policy": "disallow_all",
                        "check_finished": True,
                    },
                },
            },
            "model.tt_stats.stg_mltt__rubbers": {
                "resource_type": "model",
                "name": "stg_mltt__rubbers",
                "schema": "staging_mltt",
            },
            "test.tt_stats.assert_mltt_match_score_overrides_valid": {
                "resource_type": "test",
                "name": "assert_mltt_match_score_overrides_valid",
                "test_metadata": {
                    "name": "match_score_overrides_valid",
                    "kwargs": {
                        "model": (
                            "{{ get_where_subquery("
                            "ref('mltt_match_score_overrides')) }}"
                        ),
                        "staging_rubbers_model": "stg_mltt__rubbers",
                        "tie_id_column": "tie_id",
                        "rubber_ordinal_column": "rubber_number",
                        "unassigned_player_policy": "disallow_all",
                        "check_finished": True,
                        "exclude_cross_gender": True,
                    },
                },
            },
        }
    }
    manifest_path = target_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    meta = discover_review_metadata(manifest_path)
    assert meta.manifest_available is True
    assert {"ettu", "mltt"} <= set(meta.discovered_sources)
    assert len(meta.warning_tests) == 1
    assert meta.warning_tests[0].node_name == "warn_int_ettu_suspected_defaults"
    assert meta.warning_tests[0].source_system == "ettu"
    assert meta.warning_tests[0].tab == "scores"
    by_league = {c.league: c for c in meta.league_score_configs}
    assert set(by_league) == {"ettu", "mltt"}
    assert by_league["ettu"].staging_schema == "staging_ettu"
    assert by_league["ettu"].exclude_cross_gender is False
    assert by_league["mltt"].staging_schema == "staging_mltt"
    assert by_league["mltt"].exclude_cross_gender is True


@pytest.mark.parametrize(
    ("client", "expected"),
    [
        (None, True),
        (("127.0.0.1", 51234), True),
        (("127.0.0.2", 51234), True),
        (("::1", 51234), True),
        (("::ffff:127.0.0.1", 51234), True),
        (("localhost", 51234), True),
        (("testclient", 50000), True),
        (("192.168.1.50", 51234), False),
        (("10.0.0.5", 51234), False),
        (("203.0.113.10", 51234), False),
        (("2001:db8::1", 51234), False),
        (("evil.example", 51234), False),
        ((), False),
    ],
)
def test_is_loopback_client_validation(client: object, expected: bool) -> None:
    assert _is_loopback_client(client) is expected


@pytest.mark.parametrize("proxy_header", PROXY_FORBIDDEN_HEADERS)
def test_reverse_proxy_headers_blocked(proxy_header: str) -> None:
    called: list[bool] = []
    app, sec = _dummy_app(require_token=True, db_called=called)
    client = TestClient(app, base_url="http://127.0.0.1:8505")

    resp = client.get(
        f"/?token={sec.startup_token}",
        headers={proxy_header: "203.0.113.42"},
        follow_redirects=False,
    )
    assert resp.status_code == 403
    assert b"reverse-proxied" in resp.content
    assert resp.headers["cache-control"] == "no-store, max-age=0"
    assert resp.headers["x-frame-options"] == "DENY"
    assert not called


def test_non_loopback_peer_socket_blocked_in_middleware() -> None:
    import asyncio

    sec = SecurityConfig(host="127.0.0.1", port=8505, require_token=False)
    reached_inner = False

    async def _inner(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal reached_inner
        reached_inner = True

    mw = LocalSecurityMiddleware(_inner, config=sec)
    sent: list[dict[str, Any]] = []

    async def _receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _send(message: Message) -> None:
        sent.append(dict(message))

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1:8505")],
        "client": ("192.168.1.50", 54321),
    }
    asyncio.run(mw(scope, _receive, _send))
    assert not reached_inner
    assert sent[0]["status"] == 403
    assert b"non-loopback client" in sent[1]["body"]


def test_origin_null_allowed_only_with_same_origin_sec_fetch_site() -> None:
    sec = SecurityConfig(host="127.0.0.1", port=8505, require_token=True)

    async def _ok(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    app = Starlette(
        routes=[Route("/write", _ok, methods=["POST"])],
        middleware=[Middleware(LocalSecurityMiddleware, config=sec)],
    )
    client = TestClient(app, base_url="http://127.0.0.1:8505")
    client.cookies.set(SESSION_COOKIE_NAME, sec.session_cookie_value)

    # Same-origin POST where browser privacy settings send Origin: null -> allowed
    # because Sec-Fetch-Site is browser-enforced "same-origin" + cookie + CSRF.
    ok_resp = client.post(
        "/write",
        data={"_csrf": sec.csrf_token},
        headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"ok": True}

    # Cross-site sandboxed iframe (Origin: null + cross-site) stays blocked.
    cross_resp = client.post(
        "/write",
        data={"_csrf": sec.csrf_token},
        headers={"Origin": "null", "Sec-Fetch-Site": "cross-site"},
    )
    assert cross_resp.status_code == 403

    # Origin: null without Sec-Fetch-Site: same-origin -> blocked.
    bare_resp = client.post(
        "/write",
        data={"_csrf": sec.csrf_token},
        headers={"Origin": "null"},
    )
    assert bare_resp.status_code == 403
