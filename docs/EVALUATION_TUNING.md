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

## Known limits

- Germany is still underrated (it wins 69%; the fitted start predicts 42%): its knights'
  danger is a threat, which no single value per piece captures.
- Some values partly stand in for a country's overall strength; UK pawns at 345 are the
  clearest case.
- Everything was fitted on the engine's own Medium-level play. Human games, once there
  are enough of them, would be a better target.
- Review's win chance (`.5 + .5·tanh(score/600)`) is steeper than these games support:
  the fitted scale suggests roughly `tanh(score/1400)` at this level of play.

## Changing the values

Bump `EVALUATION_VERSION` and `REVIEW_VERSION` (and the frontend review cache key in
`AnalysisLab.tsx`) so cached analyses are recomputed.
