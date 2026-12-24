"""Values that the Python code and the web demo must share.

The web demo cannot import Python, so a few values are written in both. These
tests read the code of both sides, not the data, so a data refresh cannot
break them. The shape of the JSON files is checked in web/src/data/schema.ts.
"""

from __future__ import annotations

import importlib
import re
import sys

import pytest
from app.lib import glicko, recent, records

from tt_stats.analytics import glicko2
from tt_stats.core.config import project_root

WEB_SRC = project_root() / "web" / "src"


def _ts_number(file: str, name: str) -> float:
    """The value of ``const <name> = <number>;`` in a TypeScript file."""
    text = (WEB_SRC / file).read_text(encoding="utf-8")
    found = re.search(rf"^(?:export )?const {name} = ([\d.]+);", text, re.MULTILINE)
    assert found, f"{name} not found in web/src/{file}"
    return float(found.group(1))


def test_every_host_country_is_on_the_globe() -> None:
    """A country in HOST_ISO2 without a place on the globe would get no dot."""
    app_dir = project_root() / "app"
    if str(app_dir) not in sys.path:
        sys.path.insert(0, str(app_dir))
    host_iso2: dict[str, str] = importlib.import_module("export_web_data").HOST_ISO2

    text = (WEB_SRC / "pages/about/globe-map.ts").read_text(encoding="utf-8")
    hosts = text[text.index("export const HOSTS") :]
    on_globe = set(re.findall(r'"?([a-z]{2}(?:-[a-z]+)?)"?: \[', hosts))

    assert set(host_iso2.values()) - on_globe == set()


def test_upsets_use_the_same_highest_rd() -> None:
    assert _ts_number("pages/player/player-record.ts", "MAX_UPSET_RD") == pytest.approx(
        recent.MAX_RD
    )


def test_number_one_uses_the_same_list_as_the_ratings_page() -> None:
    file = "stats/players.ts"
    assert _ts_number(file, "DEFAULT_MIN_MATCHES") == records.MIN_MATCHES
    assert _ts_number(file, "INACTIVE_DAYS") == records.ACTIVE_DAYS


def test_win_chance_uses_the_same_glicko_scale() -> None:
    web = _ts_number("stats/glicko.ts", "GLICKO2_SCALE")
    assert web == pytest.approx(glicko.GLICKO2_SCALE)
    assert web == pytest.approx(glicko2.GLICKO2_SCALE)
