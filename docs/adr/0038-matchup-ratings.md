# 0038. Ratings against one kind of opponent (left-handers, penholders, defenders, Chinese players)

## Status

Superseded by ADR 0040 (December 2026). ADR 0039 still uses the method for serving and receiving.

## Context

The web demo page "Best against" lists win rates against left-handers, penholders, defenders and Chinese players. A win rate does not know how strong those opponents were.

ADR 0037 gives finals and deciding sets a Glicko-2 pool of their own. For these four kinds there are too few matches per player for that. The normal rating already knows how strong both players are. It only misses that some players do better or worse against one kind.

## Decision

1. **The rating is the normal rating plus a change.** The change starts at 0 for every player and kind. After each match it moves by the Glicko-2 update for one match, with both normal ratings taken as they were before that match.
2. **Few matches move it little.** Each kind has a spread: how far apart players are against it. It is 35 points for left-handers, 50 for penholders and Chinese players, and 100 for defenders. The spreads were chosen on the older 80% of the matches.
3. **It is worked out in the export of the web demo** (`app/lib/matchup_ratings.py`), from `app/data/`. There is no table and no migration, because everything it needs is already in the Parquet files.
4. **The page shows the rating, the change and how unsure the change is,** and says for each kind how far to trust it.

## Consequences

**Positive**

- The numbers are on the scale of the normal rating, so the two can be compared.
- On the newest 20% of the matches it predicted better than the normal rating against defenders. A pool of its own predicted worse for every kind.

| Opponents | Log loss, normal rating | Own pool | Better by, normal rating plus change |
|---|---|---|---|
| Left-handers | 0.534 | 0.566 | 0.0005 ± 0.0004 |
| Penholders | 0.522 | 0.605 | 0.0007 ± 0.0010 |
| Defenders | 0.509 | 0.573 | 0.0087 ± 0.0033 |
| Chinese players | 0.523 | 0.555 | 0.0010 ± 0.0009 |

Lower log loss is better. The ± is one standard error, counted per player.

**Negative**

- For left-handers, penholders and Chinese players the gain is small enough to be chance.
- The normal rating also counts these matches, so a win against a defender moves both numbers.
- Only opponents with a known hand, grip or style count.
