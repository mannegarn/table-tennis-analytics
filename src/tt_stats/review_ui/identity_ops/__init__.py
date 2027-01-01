"""Identity stewardship workflow and ADR 0019 validation for the Review UI.

Splits ``corrections.player_identity`` and duplicate-pair ``corrections.dismissal``
actions into focused, acyclic modules:
- ``common``: dataclasses, constants, player-ID / pair-key sanitizers, DOB-safe
  default notes, and supplemental live DB queries.
- ``cluster``: transitive multi-league cluster graph (root anchors, inherited
  ITTF IDs, and propagated WTT blocks across 2, 3, or N leagues).
- ``validation``: pre-save and pre-undo checks matching dbt identity assertions
  (gender, same-league ITTF/anchor collisions, secondary WTT agreement).
- ``dismiss_and_history``: intra-league duplicate dismissals, Saved fixes edits,
  and undo/redo handlers.
- ``single_save``: single-row player-link, block, and manual ITTF ID saves.
- ``batch_planning``: in-memory batch row parsing, same-player block/approve
  coalescing, and order-independent intra-batch conflict checks.
- ``batch_save``: live warehouse batch validation, atomic PostgreSQL write, and
  JSON snapshot backup.

``tt_stats.review_ui.identity_actions`` re-exports the public and helper symbols
from these modules as a stable facade for routes, sibling action modules, and
tests.
"""
