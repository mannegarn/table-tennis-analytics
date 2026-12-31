# 0040. Ratings against one kind of opponent and in finals count only those matches

## Status

Accepted (December 2026). Replaces ADR 0038, and ADR 0037 for finals. ADR 0039 still uses the method of ADR 0038 for serving and receiving.

## Context

ADR 0038 rated a player against left-handers, penholders, defenders and Chinese players as the normal rating of today plus a change. The change is slow to move, so the list stayed close to the Ratings page. FAN Zhendong won 58 of 71 matches against Chinese players and WANG Chuqin 77 of 105, yet FAN was third and WANG first, because WANG's normal rating is about 100 points higher today.

The list should answer: who has done best against them?

## Decision

1. **The rating is a performance rating:** the one at which the win chances in exactly these matches add up to the matches won (`app/lib/matchup_ratings.py`). The win chance is that of Glicko-2, with the rating and RD the opponent had before the match.
2. **One win and one loss against an average opponent are added.** Without them a player who won every match would have no highest rating that fits.
3. **The ± comes from the same matches.** Few matches, or very one-sided ones, make it larger.
4. **It counts the same matches as the win rate beside it.** Leaving out opponents with an RD above 150 (13 to 16% of the matches) moved a few neighbours on the lists, and the first two stayed the same.
5. **Penholders have no list any more.** There are 41 men and 22 women with that grip to play against, and half the players on those lists had 11 matches or fewer (men) and 9 or fewer (women). The Streamlit page still has them, and the grip is still a filter.
6. **Finals get the same rating.** Before, finals were a Glicko-2 pool of their own, where a player in a first final counted as a new player with 1,500 points, however strong. `player_category_ratings.parquet` still has that rating, but nothing shows it.
7. **Deciding sets and deuce keep their pool (ADR 0037).** A match only gets that far when it is close, so strong players win fewer of those than the win chances say. This method would make them look weak.

## Consequences

**Positive**

- The order follows the results against these opponents and how strong they were. It is easy to explain.
- Deciding sets and deuce also have a rating from only those matches, so all these lists read the same way.

**Negative**

- It looks back. All matches count the same, old or new, so it is no forecast. In the test of ADR 0038 a Glicko-2 pool of only these matches predicted later matches worse than the normal rating. This version was only tested for finals: on the newest 155 its log loss was 0.684, against 0.591 for the normal rating and 0.693 for a coin toss. So the page still says that finals are mostly luck.
- The ± is large against defenders: the median is 120 points for men and 114 for women.
