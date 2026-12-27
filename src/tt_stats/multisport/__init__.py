"""Multi-sport and continental Wikipedia results catalog and wikitext parser."""

from __future__ import annotations

from tt_stats.multisport.catalog import (
    MULTISPORT_PAGE_CATALOG,
    PAGE_SPECS_BY_KEY,
    MultisportPageSpec,
)
from tt_stats.multisport.wikitext import (
    PARSER_VERSION,
    extract_linked_titles,
    parse_page_wikitext,
)

__all__ = [
    "MULTISPORT_PAGE_CATALOG",
    "PAGE_SPECS_BY_KEY",
    "PARSER_VERSION",
    "MultisportPageSpec",
    "extract_linked_titles",
    "parse_page_wikitext",
]
