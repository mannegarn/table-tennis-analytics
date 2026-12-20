"""Security middleware and loopback guards for the local-only Review UI.

Defenses enforced on every request:
1. Loopback-only bind validation (refuses non-loopback hosts at startup).
2. Strict ``Host`` header allowlist (blocks DNS rebinding).
3. Startup session token -> ``HttpOnly``, ``SameSite=Strict`` cookie bootstrap
   with immediate ``303`` redirect so ``?token=...`` is stripped from URLs.
4. ``Origin`` / ``Referer`` / ``Sec-Fetch-Site`` and session-bound CSRF token
   verification on all state-changing HTTP methods, with a 1 MiB body cap.
5. Strict response security headers on every response (no inline scripts/styles,
   ``Cache-Control: no-store`` so local birth dates are never cached to disk).
"""

from __future__ import annotations

import hmac
import ipaddress
import secrets
from collections.abc import Iterable
from dataclasses import dataclass, field
from html import escape
from urllib.parse import parse_qs, urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
PROXY_FORBIDDEN_HEADERS: tuple[str, ...] = (
    "forwarded",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
)
SAFE_HTTP_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})
SESSION_COOKIE_NAME = "pps_review_session"
CSRF_HEADER_NAME = "x-csrf-token"
CSRF_FORM_FIELD = "_csrf"
MAX_BODY_BYTES = 1024 * 1024  # 1 MiB

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "object-src 'none'"
)

SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("content-security-policy", CSP_POLICY),
    ("cache-control", "no-store, max-age=0"),
    ("pragma", "no-cache"),
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "same-origin"),
)


def validate_loopback_host(host: str) -> str:
    """Validate that ``host`` is strictly a loopback address.

    Raises ``ValueError`` for wildcard binds (``0.0.0.0``, ``::``), LAN IPs,
    or arbitrary hostnames so the local UI can never be exposed on a network.
    """
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    if cleaned not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing to bind Review UI to non-loopback host {host!r}. "
            f"Allowed hosts: {', '.join(sorted(LOOPBACK_HOSTS))}."
        )
    return cleaned


def build_allowed_hosts(
    port: int,
    extra_hosts: Iterable[str] = (),
) -> frozenset[str]:
    """Build the strict lowercase ``Host`` header allowlist for ``port``."""
    hosts: set[str] = {
        f"127.0.0.1:{port}",
        f"localhost:{port}",
        f"[::1]:{port}",
    }
    if port == 80:
        hosts.update({"127.0.0.1", "localhost", "[::1]"})
    for extra in extra_hosts:
        val = extra.strip().lower()
        if val:
            hosts.add(val)
    return frozenset(hosts)


def build_allowed_origins(
    port: int,
    extra_origins: Iterable[str] = (),
) -> frozenset[str]:
    """Build the strict lowercase ``Origin`` allowlist for ``port``."""
    origins: set[str] = {
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        f"http://[::1]:{port}",
    }
    if port == 80:
        origins.update({"http://127.0.0.1", "http://localhost", "http://[::1]"})
    for extra in extra_origins:
        val = extra.strip().lower().rstrip("/")
        if val:
            origins.add(val)
    return frozenset(origins)


@dataclass(frozen=True, slots=True)
class SecurityConfig:
    """Runtime security parameters for one local Review UI process."""

    host: str = "127.0.0.1"
    port: int = 8505
    startup_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    session_cookie_value: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    csrf_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    require_token: bool = True
    extra_allowed_hosts: tuple[str, ...] = ()
    extra_allowed_origins: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        normalized = validate_loopback_host(self.host)
        object.__setattr__(self, "host", normalized)
        if not (1 <= self.port <= 65535):
            raise ValueError(f"Invalid port: {self.port}")

    @property
    def allowed_hosts(self) -> frozenset[str]:
        """Exact lowercase ``Host`` header values accepted by this server."""
        return build_allowed_hosts(self.port, self.extra_allowed_hosts)

    @property
    def allowed_origins(self) -> frozenset[str]:
        """Exact lowercase ``Origin`` header values accepted for writes."""
        return build_allowed_origins(self.port, self.extra_allowed_origins)

    @property
    def launch_url(self) -> str:
        """One-click localhost URL containing the startup token."""
        host_fmt = f"[{self.host}]" if ":" in self.host else self.host
        if self.require_token:
            return f"http://{host_fmt}:{self.port}/?token={self.startup_token}"
        return f"http://{host_fmt}:{self.port}/"


def _parse_cookie_header(raw_cookie: str | None) -> dict[str, str]:
    """Parse an HTTP ``Cookie`` header into a simple name->value mapping."""
    if not raw_cookie:
        return {}
    cookies: dict[str, str] = {}
    for part in raw_cookie.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        key = name.strip()
        if key:
            cookies[key] = value.strip()
    return cookies


def _extract_origin_from_referer(referer: str) -> str | None:
    """Return ``scheme://netloc`` from a ``Referer`` URL, or None if invalid."""
    parsed = urlsplit(referer.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _extract_csrf_from_body(content_type: str, body: bytes) -> str | None:
    """Extract ``_csrf`` from URL-encoded or multipart form request bytes."""
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type == "application/x-www-form-urlencoded":
        try:
            decoded = body.decode("utf-8")
        except UnicodeDecodeError:
            return None
        parsed = parse_qs(decoded, keep_blank_values=True)
        values = parsed.get(CSRF_FORM_FIELD)
        return values[0] if values else None

    if media_type == "multipart/form-data":
        boundary: str | None = None
        for part in content_type.split(";")[1:]:
            key, sep, val = part.strip().partition("=")
            if sep and key.lower() == "boundary" and val:
                boundary = val.strip().strip('"')
                break
        if not boundary:
            return None
        try:
            delimiter = f"--{boundary}".encode("ascii")
        except UnicodeEncodeError:
            return None
        for chunk in body.split(delimiter)[1:]:
            if chunk.startswith(b"--"):
                break
            chunk = chunk.removeprefix(b"\r\n")
            if b"\r\n\r\n" not in chunk:
                continue
            head, _, payload = chunk.partition(b"\r\n\r\n")
            is_csrf_field = False
            for line in head.split(b"\r\n"):
                hdr_name, hdr_sep, hdr_val = line.partition(b":")
                if hdr_sep and hdr_name.strip().lower() == b"content-disposition":
                    params = [p.strip() for p in hdr_val.split(b";")]
                    if f'name="{CSRF_FORM_FIELD}"'.encode("ascii") in params:
                        is_csrf_field = True
                        break
            if is_csrf_field:
                raw_val = payload.removesuffix(b"\r\n")
                try:
                    return raw_val.decode("utf-8", errors="strict")
                except UnicodeDecodeError:
                    return None
        return None

    return None


def _is_loopback_client(client: object) -> bool:
    """Return True only when the ASGI client peer is loopback (or in-process test)."""
    if client is None:
        return True
    if not isinstance(client, tuple | list) or not client:
        return False
    raw_host = str(client[0]).strip().lower()
    if raw_host.startswith("[") and raw_host.endswith("]"):
        raw_host = raw_host[1:-1]
    if raw_host in {"localhost", "testclient"}:
        return True
    try:
        ip = ipaddress.ip_address(raw_host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped.is_loopback
    return ip.is_loopback


def _single_header(headers: Headers, name: str) -> tuple[str | None, bool]:
    """Return ``(value, is_duplicate)`` for a single-valued HTTP header."""
    values = headers.getlist(name)
    if len(values) > 1:
        return None, True
    if not values:
        return None, False
    return values[0], False


def _auth_page_html(message: str) -> bytes:
    """Render a minimal standalone HTML 403 gate page without any external assets."""
    safe_msg = escape(message)
    html = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>PingPongStats Local Review UI - Token Required</title></head>"
        "<body><main>"
        "<h1>PingPongStats Local Review UI</h1>"
        f"<p>{safe_msg}</p>"
        "<p>Run <code>make review-ui</code> in your terminal and open the "
        "<code>http://127.0.0.1</code> link it prints.</p>"
        "</main></body></html>"
    )
    return html.encode("utf-8")


async def _send_response(
    send: Send,
    *,
    status: int,
    body: bytes,
    content_type: str,
    extra_headers: Iterable[tuple[str, str]] = (),
) -> None:
    """Send a complete HTTP response with all mandatory security headers."""
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", content_type.encode("latin-1")),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    for name, value in SECURITY_HEADERS:
        headers.append((name.encode("latin-1"), value.encode("latin-1")))
    for name, value in extra_headers:
        headers.append((name.encode("latin-1"), value.encode("latin-1")))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


class LocalSecurityMiddleware:
    """Pure ASGI middleware enforcing localhost-only security boundaries."""

    def __init__(self, app: ASGIApp, *, config: SecurityConfig) -> None:
        self.app = app
        self.config = config
        self._allowed_hosts = config.allowed_hosts
        self._allowed_origins = config.allowed_origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope["type"]
        if scope_type == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope_type != "http":
            if scope_type == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return

        headers = Headers(scope=scope)
        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "/"))

        # 0. Reject non-loopback peer sockets and reverse-proxy forwarding headers
        #    so exact birth dates can never be served across a LAN or public proxy.
        if not _is_loopback_client(scope.get("client")):
            await _send_response(
                send,
                status=403,
                body=b"Forbidden: non-loopback client address blocked.",
                content_type="text/plain; charset=utf-8",
            )
            return

        if any(headers.getlist(h) for h in PROXY_FORBIDDEN_HEADERS):
            await _send_response(
                send,
                status=403,
                body=b"Forbidden: reverse-proxied requests are blocked.",
                content_type="text/plain; charset=utf-8",
            )
            return

        # 1. Strict single-valued Host header validation (DNS rebinding defense).
        raw_host, dup_host = _single_header(headers, "host")
        host_header = (raw_host or "").strip().lower()
        if dup_host or not host_header or host_header not in self._allowed_hosts:
            await _send_response(
                send,
                status=403,
                body=b"Forbidden: invalid Host header.",
                content_type="text/plain; charset=utf-8",
            )
            return

        # 2. Startup token -> HttpOnly SameSite=Strict session cookie bootstrap.
        if self.config.require_token:
            raw_qs = (scope.get("query_string") or b"").decode(
                "latin-1", errors="ignore"
            )
            params = parse_qs(raw_qs, keep_blank_values=True)
            provided_tokens = params.get("token")
            if method == "GET" and path in {"/", "/auth"} and provided_tokens:
                provided = provided_tokens[0]
                if hmac.compare_digest(provided, self.config.startup_token):
                    cookie = (
                        f"{SESSION_COOKIE_NAME}={self.config.session_cookie_value}; "
                        "HttpOnly; SameSite=Strict; Path=/"
                    )
                    await _send_response(
                        send,
                        status=303,
                        body=b"",
                        content_type="text/plain; charset=utf-8",
                        extra_headers=(("location", "/"), ("set-cookie", cookie)),
                    )
                    return
                await _send_response(
                    send,
                    status=403,
                    body=_auth_page_html("Invalid or expired startup token."),
                    content_type="text/html; charset=utf-8",
                )
                return

            joined_cookies = "; ".join(headers.getlist("cookie"))
            cookies = _parse_cookie_header(joined_cookies)
            session_val = cookies.get(SESSION_COOKIE_NAME, "")
            if not session_val or not hmac.compare_digest(
                session_val, self.config.session_cookie_value
            ):
                await _send_response(
                    send,
                    status=403,
                    body=_auth_page_html("Local session cookie missing or expired."),
                    content_type="text/html; charset=utf-8",
                )
                return

        # 3. Origin / Referer / Sec-Fetch-Site + CSRF validation on writes.
        replay_receive = receive
        if method not in SAFE_HTTP_METHODS:
            raw_sfs, dup_sfs = _single_header(headers, "sec-fetch-site")
            raw_origin, dup_origin = _single_header(headers, "origin")
            raw_referer, dup_referer = _single_header(headers, "referer")
            raw_ctype, dup_ctype = _single_header(headers, "content-type")
            raw_len, dup_len = _single_header(headers, "content-length")
            raw_csrf_hdr, dup_csrf_hdr = _single_header(headers, CSRF_HEADER_NAME)

            if any(
                (dup_sfs, dup_origin, dup_referer, dup_ctype, dup_len, dup_csrf_hdr)
            ):
                await _send_response(
                    send,
                    status=403,
                    body=b"Forbidden: duplicate security header.",
                    content_type="text/plain; charset=utf-8",
                )
                return

            sec_fetch_site = (raw_sfs or "").strip().lower()
            if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
                await _send_response(
                    send,
                    status=403,
                    body=b"Forbidden: cross-site request blocked.",
                    content_type="text/plain; charset=utf-8",
                )
                return

            origin = (raw_origin or "").strip().lower().rstrip("/")
            referer = (raw_referer or "").strip()
            # Some browsers send Origin: null on same-origin POSTs under strict
            # privacy settings; allow it ONLY when Sec-Fetch-Site proves
            # same-origin (cross-site sandboxed iframes send cross-site and are
            # already blocked above, and cookie + CSRF token are still required).
            if origin == "null" and sec_fetch_site == "same-origin":
                origin = ""
            if origin:
                if origin not in self._allowed_origins:
                    logger.warning(
                        "review_ui_blocked_origin",
                        extra={
                            "path": path,
                            "origin": origin[:120],
                            "sec_fetch_site": sec_fetch_site,
                        },
                    )
                    await _send_response(
                        send,
                        status=403,
                        body=b"Forbidden: invalid Origin header.",
                        content_type="text/plain; charset=utf-8",
                    )
                    return
            elif referer:
                ref_origin = _extract_origin_from_referer(referer)
                if not ref_origin or ref_origin not in self._allowed_origins:
                    logger.warning(
                        "review_ui_blocked_referer",
                        extra={
                            "path": path,
                            "referer_origin": (ref_origin or "")[:120],
                            "sec_fetch_site": sec_fetch_site,
                        },
                    )
                    await _send_response(
                        send,
                        status=403,
                        body=b"Forbidden: invalid Referer header.",
                        content_type="text/plain; charset=utf-8",
                    )
                    return
            elif sec_fetch_site != "same-origin":
                logger.warning(
                    "review_ui_blocked_missing_origin",
                    extra={"path": path, "sec_fetch_site": sec_fetch_site},
                )
                await _send_response(
                    send,
                    status=403,
                    body=b"Forbidden: missing Origin/Referer on write request.",
                    content_type="text/plain; charset=utf-8",
                )
                return

            if raw_len is not None:
                try:
                    declared_len = int(raw_len)
                except ValueError:
                    await _send_response(
                        send,
                        status=400,
                        body=b"Bad Request: invalid Content-Length.",
                        content_type="text/plain; charset=utf-8",
                    )
                    return
                if declared_len < 0 or declared_len > MAX_BODY_BYTES:
                    await _send_response(
                        send,
                        status=413,
                        body=b"Payload Too Large.",
                        content_type="text/plain; charset=utf-8",
                    )
                    return

            # Buffer request body (with hard cap) to inspect _csrf if header absent.
            chunks: list[bytes] = []
            total_bytes = 0
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                chunk = bytes(msg.get("body", b""))
                total_bytes += len(chunk)
                if total_bytes > MAX_BODY_BYTES:
                    await _send_response(
                        send,
                        status=413,
                        body=b"Payload Too Large.",
                        content_type="text/plain; charset=utf-8",
                    )
                    return
                if chunk:
                    chunks.append(chunk)
                if not msg.get("more_body", False):
                    break

            body_bytes = b"".join(chunks)
            provided_csrf = (raw_csrf_hdr or "").strip()
            if not provided_csrf:
                provided_csrf = (
                    _extract_csrf_from_body(raw_ctype or "", body_bytes) or ""
                )
            if not provided_csrf or not hmac.compare_digest(
                provided_csrf, self.config.csrf_token
            ):
                await _send_response(
                    send,
                    status=403,
                    body=b"Forbidden: invalid or missing CSRF token.",
                    content_type="text/plain; charset=utf-8",
                )
                return

            body_sent = False

            async def _replay_receive() -> Message:
                nonlocal body_sent
                if not body_sent:
                    body_sent = True
                    return {
                        "type": "http.request",
                        "body": body_bytes,
                        "more_body": False,
                    }
                return await receive()

            replay_receive = _replay_receive

        # 4. Inject mandatory security headers onto every downstream response,
        #    and catch unhandled exceptions here so Starlette/Uvicorn never log
        #    raw tracebacks or PostgreSQL row details (which could include DOBs).
        response_started = False

        async def _send_with_headers(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                mutable = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS:
                    mutable[name] = value
            await send(message)

        try:
            await self.app(scope, replay_receive, _send_with_headers)
        except Exception as exc:
            logger.error(
                "Review UI request failed (%s %s): %s",
                method,
                path,
                type(exc).__name__,
            )
            if not response_started:
                await _send_response(
                    send,
                    status=500,
                    body=(
                        b"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                        b"<title>PingPongStats Local Review UI - Error</title></head>"
                        b"<body><main><h1>Something went wrong</h1>"
                        b"<p>Check PostgreSQL is running (<code>make db-up</code>) "
                        b"and see <code>logs/tt_stats.log</code> for details.</p>"
                        b"<p><a href='/'>Back to To fix</a></p></main></body></html>"
                    ),
                    content_type="text/html; charset=utf-8",
                )
