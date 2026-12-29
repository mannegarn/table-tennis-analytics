# 0037. Glicko-2 ratings per category (serve, receive, finals, deciding sets, deuce)

## Status

Accepted (December 2026). Extends ADR 0014, ADR 0015, and ADR 0016.

## Context

The web demo page "Best against" lists win rates when serving, when receiving, in finals, in deciding sets and at deuce. A win rate does not know how strong the opponents were. The rating engine of ADR 0015 does.

## Decision

1. **One table for all categories.** `analytics.fct_category_glicko_ratings` (migration `060`) has a `category` column. A new category needs a new value in its check constraint and a query, not a new table.
2. **Each category is a pool of its own,** separate for men and women, with the settings and match order of the main rating. Its numbers cannot be compared with another category.
3. **Serve and receive share one pool.** Each match gives two rows, one per player's serve, with the server as `p1`. Every player has one rating as server and one as receiver. The score is the share of points the server won.
4. **Finals and deciding sets** are scored by who won the match, **deuce** by the share of sets at deuce won. `category_matches.py` uses the same definitions as `app/lib/clutch.py`, and an integration test compares the two.
5. **Only the newest rating per player is exported,** to `app/data/player_category_ratings.parquet`. Only the web demo reads it.
6. **Serve and receive are shown as a percentage,** the points a player would win against an average player of the top 100. The ratings run only from about 1,280 to 1,650, so they would look wrong beside the main rating.
7. **The page says that finals, deciding sets and deuce are mostly luck.**

## Consequences

**Positive**

- A strong result against a strong opponent counts for more than the same result against a weak one.
- The main, sets and points ratings did not change.

**Negative**

- Finals, deciding sets and deuce are weak ratings. On the newest fifth of the matches their win chances were further off than a coin toss (log loss 0.699, 0.726 and 0.718, against 0.693), and the main rating did better (0.587, 0.666 and 0.680).
- The percentages for serve and receive are estimates. For the 25 best servers they were on average 0.3 (men) and 0.5 (women) percentage points too high, after allowing for the opponents they met.
- Serve and receive only cover matches with a record of every point: WTT, TTBL and T.League.
