"""Step 6 score, format, event sponsor, WTT alias, and undo/redo operations.

``tt_stats.review_ui.match_sponsor_actions`` re-exports the symbols from this
subpackage as a stable facade for ``app.py`` routes and test monkeypatches.

Internal dependency layers (strictly acyclic):
1. ``common``: constants, batch row types, facade lookup helper, input parsers,
   and shared read-only PostgreSQL existence checks.
2. ``score_rules``: table-tennis game score math, decider-set validators, score
   string normalization, and dynamic ``stg_<league>__rubbers`` lookup.
3. ``sponsors``: WTT ``corrections.event_sponsor`` save and edit actions.
4. ``wtt_aliases``: WTT ``corrections.wtt_player_alias`` validation, duplicate
   pair dismissals, and atomic batch saves.
5. ``league_scores``: single-rubber ``corrections.league_match_score`` override
   validation, save, and edit actions.
6. ``score_batch``: score-warning ``corrections.dismissal`` saves and atomic
   ``Scores`` tab batch triage across defaults and dismissals.
7. ``wtt_matches``: WTT match score and format overrides plus player-slot and
   deduced-match revalidation helpers.
8. ``undo_redo``: unified undo and revalidated redo dispatcher across all 10
   editable ``corrections.*`` tables.
"""
