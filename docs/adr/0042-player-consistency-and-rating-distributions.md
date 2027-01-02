# 0042. Expected-adjusted player consistency with Empirical Bayes shrinkage and client-side rating distributions

## Status

Accepted (January 2027).

## Context

Two new questions came up for the web demo:

1. **How consistent is a player?** Some players almost always beat weaker opponents and lose to stronger ones; others regularly upset favourites and drop matches they should win.
2. **How are players spread across every rating?** The site shows 11 different ratings (match-rating, set-rating, points-rating, serve-rating, receive-rating, three opponent-ratings, finals-rating, deciding-set-rating, and deuce-rating) plus consistency, each with a different centre and spread. On the current snapshot, men's match-rating has a standard deviation of `261.6`, points-rating `53.2`, serve-rating `32.2`, and consistency `0.033`.

A plain RMS match residual (`sqrt(mean((y - p)^2))`, where `y` is `1` for a win or `0` for a loss and `p` is the pre-match Glicko-2 win chance) fails as a consistency measure because it is heavily biased by rating and schedule strength. Across the `739` qualified active players (`408` men and `331` women, drawn from `44,034` decided matches with both pre-match RDs `<= 100` out of `91,936` rated matches), raw RMSE ranges from `0.174` to `0.539` and correlates strongly with expected RMSE `sqrt(mean(p * (1 - p)))` (`r = +0.734`). Dominant favourites and heavy underdogs play mostly one-sided matches where `p * (1 - p)` is small, so their raw RMSE looks artificially low even when they behave no more steadily than expected, whereas mid-table players play closer matches where `p * (1 - p)` sits near `0.25`. Unshrunk ratios also let small samples sit at extreme values by luck alone.

For rating distributions, `best.json` caps `sets` and `points` leaderboards at the top `100` players (`UNIT_PLAYERS = 100` in `app/lib/strongest.py`), which hides the lower tail of the active pool.

## Decision

1. **Expected-adjusted RMS ratio with Empirical Bayes shrinkage (`app/lib/consistency.py`).**
   - Count decided matches only (`p1_actual_score` in `{0.0, 1.0}`, excluding draws `0.5`) where both players had a pre-match RD of `MAX_RD = 100.0` or less.
   - For each match side, compute `sq = (y - p)^2` and expected variance `ev = p * (1 - p)`. The unshrunk ratio is `sqrt(sum(sq) / sum(ev))` (defaulting to `1.0` if `sum(ev) == 0`), and the published ratio is:
     `ratio = sqrt((sum(sq) + PRIOR_VARIANCE) / (sum(ev) + PRIOR_VARIANCE))`
     with `PRIOR_VARIANCE = 10.0` in expected-variance units.
   - A ratio of `1.00` matches Glicko-2 expectations; below `1.00` is more consistent (winning as favourite and losing as underdog), and above `1.00` is more streaky. Across the `739` qualified active players, correlation with `expected_rmse` drops from `+0.734` (raw RMSE) to `+0.178` (`ratio`).
   - Chronological split-half validation across the `684` players with at least `40` sure matches (first half predicting second half, at least `20` matches per half) confirmed that shrinking with `PRIOR_VARIANCE = 10.0` lifts out-of-sample correlation from `r = +0.183` to `+0.210` and cuts MSE from `0.01197` to `0.00711` (`-40.6%`).
   - **Active leaderboard (`consistency.json`):** active in the last `ACTIVE_DAYS = 365` days (`usual_board`, 5+ total matches) with at least `MIN_MATCHES = 30` sure decided matches (`408` men, `331` women), ordered by ascending `ratio`, descending `matches`, ascending `player_sk`.
   - **Player pages (`history/<player_sk>.json`):** every player with at least `MIN_PLAYER_MATCHES = 10` sure decided matches (`1,223` players) gets a `consistency` object with identical rounded values, favourite (`p > 0.5`) and underdog (`p < 0.5`) records versus expected wins, and `place`/`of` when on the active leaderboard.

2. **Full-pool rating distributions (`app/lib/distributions.py`, `distributions.json`) with client-side KDE (`web/src/stats/density.ts`).**
   - Export sorted values and summary statistics (`n`, `mean`, `median`, population `sd` with `ddof=0`, `min`, `max`, computed from raw unrounded values and rounded to `1` decimal for ratings and `3` decimals for consistency) for all `12` kinds per gender: `match`, `sets`, `points`, `serve`, `receive`, `left_handers`, `choppers`, `chinese`, `finals`, `deciders`, `deuce`, and `consistency`.
   - `match`, `sets`, and `points` use the full `usual_board` active pool (`1,390` / `1,390` / `1,315` men and `1,106` / `1,106` / `1,055` women), not the top-100 cap in `best.json`. The 8 Best against kinds pull directly from `best["lists"]`, and `consistency` pulls from `consistency_leaderboard`, keeping counts identical across pages.
   - The browser evaluates Gaussian kernel density estimates (KDE) with Silverman's rule-of-thumb bandwidth on a shared grid and switches between `Raw`, `Same mean` (`v - mean`), and `Standardised` (`(v - mean) / sd`) modes client-side without extra data downloads.

3. **Computed in `app/lib/` and `make web-data`, with no Postgres or dbt changes.**
   - Both features derive strictly from existing Parquet snapshots in `app/data/` (`fct_glicko_match_ratings.parquet`, `fct_glicko_set_ratings.parquet`, `fct_glicko_point_ratings.parquet`, `dim_players.parquet`, and `best.json` inputs). Keeping them in pure Polars/Python avoids new database tables, migrations, or Parquet files, and keeps all calculations directly unit-testable without Postgres.

## Consequences

**Positive**

- Dividing by expected variance removes the schedule-lopsidedness bias that made raw RMSE favour heavy favourites and underdogs.
- Empirical Bayes shrinkage (`PRIOR_VARIANCE = 10.0`) prevents noisy small-sample extremes and cuts split-half prediction error by `40.6%`.
- `distributions.json` stays small (`71 KB`) while supporting interactive overlays across all 12 series and 3 scale modes in the browser.
- Zero warehouse, dbt, or `app/data/` schema changes are required.

**Negative**

- Adds `consistency.json` (`302 KB`), `distributions.json` (`71 KB`), and a small `consistency` object on `1,223` player history files.
- The split-half correlation (`r = +0.210`) shows consistency is a real but modest signal; small gaps between neighbouring ranks are mostly noise.
- Because `PRIOR_VARIANCE` is fixed in expected-variance units, players whose matches are mostly one-sided (low `sum(ev)`) receive stronger pull toward `1.00` than players with the same match count in close matches.
