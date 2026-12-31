# Evaluation tuning

The engine has two evaluation profiles (`backend/app/services/analysis_engine.py`):

| Profile | Used by | Piece values |
|---|---|---|
| `play` | Bots choosing moves | Standard `MATERIAL` for every country |
| `judge` | Game Review, Position Studio, the evaluation bar | `JUDGE_VALUES` and `JUDGE_BONUS`, fitted per country |

Each profile has its own transposition table, and the analysis cache key includes the
profile name, so scores from the two never mix.

## Why two profiles

The standard values misjudge most matchups. Across all 210 country pairings, the
starting evaluation correlated **−0.50** with who actually wins (the UK, which wins 79%
of its games, started at about −7.7 pawns). With the fitted values the correlation is
**+0.62**.

Better judgement did not mean better play: in 420 games against the standard engine
(every matchup, colours swapped, both sides as the Medium bot) the fitted values scored
50.8% ± 2.4%. So bots keep the standard values, and the fitted ones are used only where
the engine tells a player how a position stands.

## How the values were fitted

1. 2,100 Medium-vs-Medium games, 10 per ordered pairing. Every third half-move after
   move 3 was sampled (about 70,000 positions) and labelled with the game's result;
   games still going at move 100 count as draws.
2. For each country: one value per piece type and one constant for the whole army,
   fitted by logistic regression of the result on the evaluation (Texel tuning).
   Normal is pinned at the standard values as the anchor; kings stay at 0 except
   Ndongo's. An L2 penalty (λ = 5) pulls values toward the standard ones.
3. 20% of games were held out. Held-out log-loss fell from 0.625 (standard values)
   to 0.514.
4. Values for pieces seen in fewer than 1,000 positions, or within 10 centipawns of
   standard, are left at standard.

The army constant mostly measures royal pieces that move unusually: the UK king that
slides like a queen (+5.5 pawns), Napoleon (+5), the Pope (+4).

## Things that were tried and rejected

- **A bolder fit** (λ = 1): slightly better predictions, 49.2% in play.
- **Threat terms**: how close exploding pieces (German knights, Saudi and Japanese
  bishops, Jeff's queen) stand to the enemy royal piece, and how many squares the UK,
  French and Vatican royal pieces can reach. Fitted on 1,500 further games, they
  improved predictions, but they lost in play: 41.8% alone and 44.2% together with
  refitted values. Rewarding royal-piece mobility seems to draw royal pieces into danger.

## Refit after the Jeff and Ndongo setup change (variant-eval-v4)

Jeff now keeps its rooks and Ndongo its knights. Their 540 tuning games (every pairing
with either of them, 10 games each) were replayed under the new setups and replaced in
the data set, and the same fit was run again. Only Jeff's and Ndongo's values were taken
from the refit; every other country keeps its v3 values.

| | Pawn | Knight | Bishop | Rook | Queen | King | Army |
|---|---|---|---|---|---|---|---|
| Jeff | 110 | — | 260 | 495 | — | — | −48 |
| Ndongo | 49 | 346 | — | 479 | 897 | −17 | −42 |

A dash keeps the standard value. Both armies' constants moved toward zero, as the
setup changes made them less weak.

## Refit on the current setups (variant-eval-v5)

Every country was refitted on 4,200 new Medium-vs-Medium games: every ordered pairing,
20 games each, all on the current setups (Jeff's rooks, Ndongo's knights, the opening
book off). Same method as above: about 140,000 positions, λ = 5, 20% of games held out.

| | Pawn | Knight | Bishop | Rook | Queen | King | Army |
|---|---|---|---|---|---|---|---|
| USA | 223 | — | 348 | 666 | 911 | — | −10 |
| UK | 196 | 289 | 367 | 782 | — | — | +912 |
| France | 121 | 149 | 246 | 636 | 665 | — | +614 |
| Germany | — | 338 | 299 | 544 | 917 | — | −33 |
| Russia | — | 358 | 355 | 303 | 1133 | — | −211 |
| India | 118 | 451 | — | 443 | 942 | — | −177 |
| Vatican City | 221 | — | 165 | 623 | 947 | — | +463 |
| Saudi Arabia | 74 | 358 | 459 | — | 995 | — | −139 |
| Jeff | — | 371 | 304 | — | 969 | — | −208 |
| Japan | 160 | — | 321 | — | 967 | — | −249 |
| Ndongo | 130 | — | 276 | 370 | 831 | −199 | −246 |
| Australia | — | 273 | 360 | 543 | 1009 | — | −18 |
| Mexico | 34 | 357 | 406 | 607 | 1126 | — | −178 |
| Colombia | 129 | 252 | 238 | 383 | 963 | — | −110 |

Held-out log-loss: 0.645 with standard values, 0.516 with the v4 values, 0.509 refitted.

### Winning chance

The same games fixed the curve that turns an evaluation into a winning chance. The old
curve, `.5 + .5·tanh(score/600)`, was far too sure of itself: positions it called 0–5%
were still won about 25% of the time, and 10% ones about 36%. The fitted curve is
`.5 + .5·tanh(score/1250)` (`WIN_SCALE_CP`, 1,350 since v7), and it is what players see: the
evaluation bar in Position Studio, the chances in Game Review, and the Learn page.

Predicting each pairing's result from the starting position, the average error was
24 points with the v4 values and the old curve, 17 with the new curve alone, and 16 with
both.

Move grades (Best to Blunder, Brilliant, Great) still measure regret on the old, steeper
curve (`GRADE_SCALE_CP` = 600). On the flatter curve every drop is about half as large, so
a lost rook would no longer count as a blunder; the grading thresholds were tuned on the
steeper scale and stay with it.

## Germany, Japan and Russia refitted (variant-eval-v6)

Their 3,120 games (every pairing with any of the three, 40 games each, under the current
rules) replaced their old ones, and the fit was run again on 6,760 games. Only these three
countries' values were taken from it.

| | Pawn | Knight | Bishop | Rook | Queen | King | Army |
|---|---|---|---|---|---|---|---|
| Germany | 140 | — | 286 | 488 | 992 | — | −137 |
| Russia | 116 | 343 | 246 | 378 | 1302 | — | −291 |
| Japan | 157 | — | 414 | — | 975 | — | −433 |

Predicting each pairing's result from the starting position, the average error fell from
16.3 to 14.4 points. Japan's results now beat the prediction by 9 points (21 before) and
Russia's are on target (−3), but Germany is still underrated by 33 (37 before).

## Judge-only threat terms (variant-eval-v7)

The threat terms rejected above lost games when bots used them, but the judge never
plays. They were refitted on 6,300 new Medium-vs-Medium games under the current rules
(every ordered pairing, 30 games each, about 213,000 positions, 20% of games held out),
on top of the v6 judge evaluation with its values unchanged, λ = 5.

| Term | Weight |
|---|---|
| Squares the UK, French or Vatican king can move to | 22 per square (v8: scaled by the stage of the game, 27 in full) |
| Exploding captures whose blast would take the enemy king | 122 each |
| Best exploding capture's gain (German knights, Saudi and Japanese bishops, Jeff's queen) | 30 per 100 |
| The same, again, for the side to move | 40 per 100 |

Each was kept only if held-out log-loss improved; king shelter and a side-to-move
version of the king term were tried and dropped (gains under 0.0001). Ndongo's queens do
not count as a king: losing one only makes the other the king.

Held-out log-loss: 0.5344 with v6, 0.5303 with v7. Per country (positions from games
with that country): Germany 0.436 → 0.417, France 0.595 → 0.579, Japan 0.534 → 0.525,
Saudi Arabia 0.523 → 0.516, UK 0.526 → 0.521, Vatican 0.517 → 0.513, Jeff 0.546 → 0.546.

Searches with the judge are about 10% slower (5% per position, 4% more positions).
The bots' `play` profile has no terms and is unchanged.

The same games put the winning-chance curve at 1,350 (1,320 with v6), so `WIN_SCALE_CP`
is now 1,350: a position scored +5 pawns shows 68% instead of 69%. Held-out log-loss at
1,250 was 0.5323; at 1,350 it is 0.5303. The grade bands were matched again, as before,
so 520 graded moves from 21 live games keep the grade mix they had on the 600 curve:
Best up to 1.31% of winning chance given up, Excellent 2.54%, Good 4.89%, Inaccuracy
7.71%, Mistake 12.88%, Blunder beyond.

## The king term counts only once pieces are traded (variant-eval-v8)

The v7 king term gave 22 centipawns for every square the UK, French or Vatican king could
reach, whatever the stage of the game. In the opening that made Game Review recommend
walking the king out: from the start position Napoléon's knight jump Ke1-d3 gained about
1.5 pawns over 1.e4 from this term alone, and was the top move for most of France's
opening moves, though the bots' own search ranks it third and level with Nf3.

Refitted on the same 6,300 games, the term now grows with the material traded off: none
while the non-pawn material is at its starting 6,000 or more, all of it at 1,300 or less
(the endgame), in proportion between. Fitted with the other v7 terms unchanged:

| King term | Held-out log-loss | France's games |
|---|---|---|
| None | 0.5338 | 0.5950 |
| Flat, 22 per square (v7) | 0.5303 | 0.5789 |
| Scaled by the stage of the game, 27 per square in full | **0.5295** | **0.5749** |

Fitting separate opening and endgame weights gave about 6 per square in the opening and
26 in the endgame and predicted no better, so the opening weight was left at none.

## Known limits

- Germany is still underrated (from the start, its results beat the prediction by about
  33 points on average) and Japan by 9. The v7 threat terms only see explosions
  available now, not ones a move or two away.
- Some values partly stand in for a country's overall strength; the UK's army constant
  (+9 pawns) and USA and Vatican pawns at over 2 pawns each are the clearest cases.
- Everything was fitted on the engine's own Medium-level play. Human games, once there
  are enough of them, would be a better target.

## Changing the values

Bump `EVALUATION_VERSION` and `REVIEW_VERSION` (and the frontend review cache key in
`AnalysisLab.tsx`) so cached analyses are recomputed.
