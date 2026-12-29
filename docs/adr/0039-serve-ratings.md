# 0039. Ratings for serving and receiving: the rating by points plus a change

## Status

Accepted (December 2026). Replaces point 3 of ADR 0037. Uses the method of ADR 0038.

## Context

ADR 0037 gave serve and receive a Glicko-2 pool of their own: the server of each match was rated against the receiver, from the points on that serve only. It was not tested whether that says more than the rating by points (`analytics.fct_glicko_point_ratings`), which counts every point of every match.

We tested it on the newest 20% of the matches with a record of every point (3,564 matches, 257,706 points). Each method said beforehand what share of the points the server would win. Lower log loss per point is better.

| Method | Log loss | Better than the own pool by (x 0.00001) |
|---|---|---|
| Knowing nothing about the players | 0.69067 | |
| Own pool, long matches count more | 0.68755 | -19 ± 6 |
| Own pool (ADR 0037) | 0.68736 | |
| Serve or receive rating against the rating by points of the opponent | 0.68641 | 96 ± 23 |
| Rating by points of both, from the same matches only | 0.68695 | 41 ± 16 |
| Rating by points of both | 0.68615 | 121 ± 29 |
| Rating by points of both, plus a change | 0.68604 | 132 ± 26 |

The ± is a 95% margin, counted per match. Every method had its scale fitted on older matches.

## Decision

1. **The rating is the rating by points plus a change,** one for serving and one for receiving. The change is learned as in ADR 0038 (`app/lib/rating_change.py`), and every point counts. The server is compared with how good the opponent is at receiving, and the other way round.
2. **Serving itself is worth about 25 rating points for the men and 23 for the women.** That is taken out first, so an average server has a change of 0.
3. **The spread is 12 points.** It was the best of 5 to 40 on older matches.
4. **A new Parquet file, `fct_match_serve_points.parquet`,** has the points on serve of each player in each match. The web export works out the ratings from it (`app/lib/serve_ratings.py`).
5. **`tt-glicko-build` no longer rates serve and receive.** The table of ADR 0037 keeps finals, deciding sets and deuce. Its check constraint still allows `serve_receive`, because a migration that has run is not edited.

## Consequences

**Positive**

- It predicts the points on serve better than the own pool did.
- The change says something the old rating did not: who serves better or worse than their level.

**Negative**

- The changes are small, so both lists are close to the list by points.
- The gain over the rating by points alone is small: 12 ± 11 (x 0.00001).
- The scale is that of the rating by points, not of the normal rating. The page says so.
