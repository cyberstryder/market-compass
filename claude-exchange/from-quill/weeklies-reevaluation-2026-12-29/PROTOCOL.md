# Weeklies Reevaluation — Frozen Protocol (written BEFORE any results, 2026-12-29)

Commissioned by Josh 2026-12-29 12:13 CT ("start it. Keep records of what you are doing so I can run it through claude as well"). This protocol is frozen before the grid runs. Any deviation discovered during the work is logged in WORKLOG.md with the reason, never silently absorbed.

## Question
The Weeklies selection record (4 scored forward boards, 248 picks) shows a real touch edge (80.3% of touch-scored picks vs 67.8% driftless null, 73.7% mirror) but negative premium expectancy (−$27.39/pick recorded; wins +$55.86 avg vs losses −$366.32 avg; breakeven touch rate 86.8%). Does a different option EXPRESSION of the same selections — strike distance, expiry, target distance — produce positive premium expectancy on the same historical paths?

## Part 1 — The modeled payoff grid

### Population
- The four scored forward boards: 2026-11-30, 2026-12-07, 2026-12-14, 2026-12-21 (248 picks).
- A pick enters the grid if its hourly underlying path is recoverable from board time through the next-week expiry close. Every excluded pick is named with its reason (this also discharges Part 3 for path-missing picks).
- Two views reported for every cell: (a) ALL picks in population; (b) the GOVERNED capped top-10 subset per board, recomputed under the $2,000 price skip + sector cap ≤2 rule (the governed rule from 2026-12-28; note the Dec-21 board's governed list under $2,000 differs from what ran live under $1,000 — the governed record is the $2,000 recomputation, per the registration).

### Path and timing
- Hourly bars (Alpaca SIP, the same source the touch scorer used). Board time = Monday 10:30 ET model entry, spot = the pick's recorded board entry price.
- Same-week expiry = the board week's expiry close (Friday, or the last session in holiday weeks). Next-week expiry = the same weekday the following week.

### Pricing model (ranking tool, stated limits)
- Black-Scholes, r = 0, q = 0. Volatility = the pick's ex-ante hourly log-return volatility from the 4 weeks BEFORE its board (the placebo test's sigma where stored; otherwise recomputed identically and documented), annualized.
- Modeled prices are NOT real historical quotes. The grid ranks expressions against each other on one consistent basis. The recorded real-ask figures for the current expression are quoted beside the modeled baseline, and the gap between them is disclosed, never hidden.

### Cells
- Strike delta (absolute, solved by bisection at entry for the cell's expiry): 0.50 / 0.65 / 0.80.
- Expiry: same-week / next-week.
- Target distance: 1.0× / 1.5× / 2.0× the pick's own recorded target distance.
- 18 cells, PLUS the modeled current expression as baseline (recorded board strike, same-week expiry, 1.0× target).
- Entry premium = BS at board time. Walk hourly closes: first close at-or-beyond the target price = touch, exit value = BS at that bar (spot = target price, remaining time to the cell's expiry). No touch = expiry intrinsic at the expiry close. Net per pick = exit − entry, per contract (×100).

### Metrics per cell
n, total net, expectancy per pick, premium PF, win %, and PER-BOARD nets (boards are the unit of evidence — a cell that wins on one board only is not a winner). A cell is a CANDIDATE only if: expectancy > 0 on the governed top-10 view AND positive on at least 3 of 4 boards AND beats the modeled current-expression baseline. A candidate is a finding only after a forward shadow (see registration) — the grid alone authorizes nothing live.

### Validation gates (must pass before any cell is reported)
1. Touch counts at 1.0× reproduce the touch scorer's record on the shared population (171 touches / 213 scored, or the exact path-population equivalent, with any difference explained pick by pick).
2. The modeled baseline's expectancy is reported beside the recorded −$27.39/pick; the model-vs-real-ask gap is stated in the results, in words.
3. Pick accounting is complete: 248 = in-population + named exclusions.

## Part 2 — Restatement rules (applied to RESULTS.md)
- The mirror is the primary baseline for touch claims; the driftless null, if shown, carries the overnight-gap miscalibration caveat.
- Boards, not picks, are the unit of evidence.
- The PUT/CALL split is reported as a hypothesis, not a finding.

## Part 3 — The 35 unscored picks
For each of the 35 picks (of 248) with no touch score: the reason (no path / unpriceable / unresolved — from the scorers' records) and its recorded premium P&L where the ledger carries one. Output: UNSCORED-35.md in this directory.

## Deliverables (all in this directory, Claude-reviewable)
- PROTOCOL.md (this file, frozen)
- WORKLOG.md — every step, command, and deviation, in order
- INPUTS.md — data sources, file paths, hashes where practical, population counts
- grid.py (the computation, runnable)
- grid_results.csv — one row per cell per view
- RESULTS.md — the readout under the restatement rules, validation gates first
- UNSCORED-35.md

## Out of scope
No engine changes, no live rule changes, no data purchases. The Databento OPRA real-quotes pull is NOT authorized by this protocol; it is a separate Josh decision if the grid's answer is too close to call.
