"""CLI entry point for ``tt-review-ui`` (``make review-ui``).

Binds strictly to loopback (default ``127.0.0.1:8505``), prints the one-click
tokenized URL to stdout (never logging the token to disk), and starts uvicorn
with access logging disabled so query strings and tokens stay off disk.
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from collections.abc import Sequence

import uvicorn

from tt_stats.core.config import get_settings
from tt_stats.core.logging_config import configure_logging
from tt_stats.review_ui.app import ReviewUIConfig, create_app
from tt_stats.review_ui.security import SecurityConfig, validate_loopback_host


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description=(
            "Start the local-only PingPongStats corrections UI on loopback (127.0.0.1)."
        )
    )
    parser.add_argument(
        "--host",
        type=str,
        default=settings.review_ui_host,
        help=(
            "Loopback bind address (127.0.0.1, ::1, or localhost; "
            f"default: {settings.review_ui_host})."
        ),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=settings.review_ui_port,
        help=f"Local port to listen on (default: {settings.review_ui_port}).",
    )
    parser.add_argument(
        "--open-browser",
        action="store_true",
        help="Attempt to open the tokenized URL in the default browser.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the local-only Review UI server."""
    configure_logging()
    args = _parse_args(argv)
    try:
        safe_host = validate_loopback_host(args.host)
        security = SecurityConfig(host=safe_host, port=args.port)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)  # noqa: T201
        return 2

    app = create_app(ReviewUIConfig(security=security))
    launch_url = security.launch_url

    print(  # noqa: T201
        "\nPingPongStats Local Review UI (local loopback only)\n"
        f"  Open: {launch_url}\n"
        "  Stop: Ctrl+C\n",
        flush=True,
    )
    if args.open_browser:
        webbrowser.open(launch_url)

    uvicorn.run(
        app,
        host=safe_host,
        port=args.port,
        access_log=False,
        log_level="warning",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
