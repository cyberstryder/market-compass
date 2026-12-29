# Weeklies Reevaluation — Results (2026-12-29)

**STATUS: PARTIAL RUN — 3 of 4 boards.** Every premium figure in the
grid below is **MODELED** (Black-Scholes at each pick's ex-ante
realized volatility; see PROTOCOL.md). Modeled figures are not
recorded results and are never labeled as such. Recorded figures are
the touch shadow's Arm B ledger and are labeled "recorded".

## Why this run covers 3 boards, not 4

The protocol's population rule admits a pick only if its hourly
underlying path is recoverable from board time **through the
next-week expiry close**. The run executed on Tuesday 2026-12-29.
The 2026-12-21 board's expiry sessions run to Wed 2026-12-30 and Thu
2026-12-31 — sessions that had not yet occurred when the data was
pulled (Alpaca bars end 2026-12-29). All 62 picks of the 2026-12-21
board, plus 2 picks of the 2026-12-14 board whose next-week expiry
is 2026-12-31 (SMCI PUT, UBER PUT), are therefore excluded, each
named in the accounting (validation.json, gate 3). The grid below
covers **184 picks over the boards of 2026-11-30, 2026-12-07,
2026-12-14**.

This is not a neutral omission: **the missing board is the worst on
record.** The recorded ledger over the 165 touch-scored picks inside
this run's population is **+$996.20**; over the 48 touch-scored picks
excluded it is **−$6,829.36** (the Dec-21 board alone carried 24 of
the ledger's 42 losses). Interim rankings below are computed on the
three kindest boards and may not survive the fourth.

**Completion path:** re-run `grid.py` after the 2026-12-31 close
(delete `bars_1h_full.json.gz` first so the bar pull refreshes). The
excluded 64 picks then enter mechanically, and the candidate test
applies exactly as frozen. Nothing in this interim report certifies
a candidate (see §4).

## 1. Validation gates (protocol Part 1 — reported before any cell)

**Gate 1a — the inherited record reproduces. PASS.**
Re-scoring every pick on the placebo's cached 15-min bars under the
touch scorer's rule (RTH bars, Monday 10:30 ET → expiry close)
reproduces the ledger exactly: 171 touches / 213 touch-scored picks,
185 touches over all 248 picks, **zero mismatches** against recorded
statuses; recorded totals recompute to the cent (cumulative
−$5,833.16; expectancy −$27.39/pick; wins 171 avg +$55.86; losses 42
avg −$366.32).

**Gate 1b — hourly-close touches at 1.0× vs the record. PASS, with 8
named differences, each mechanically explained.** The grid walks
hourly closes (protocol); the record was scored on 15-min bar
highs/lows. On the 165 touch-scored picks in the grid population,
hourly closes touch 139 times vs 147 recorded. All 8 differences are
the same kind: a recorded WIN whose underlying poked through the
target inside an hour but closed that hour back inside (best
hourly-close excursion 0.0–0.86 of the target distance). They are:
CRM CALL and NFLX CALL and ORCL CALL and UBER CALL (2026-11-30);
ABBV PUT, ASML CALL, PFE CALL (2026-12-07); BKNG CALL (2026-12-14 —
a gap through the target at the Dec-15 open that faded before the
first hourly close). Full evidence per pick is in validation.json.

**Gate 2 — modeled baseline vs recorded. REPORTED, and the gap is
large (see §2).** The modeled current expression (recorded strike,
recorded expiry, 1.0× target, BS prices) on this run's 184-pick
population: expectancy **+$51.38/pick** (total +$9,453.80, PF 1.64,
win 75.0%). The recorded ruler on its 213 picks: **−$27.39/pick**.
On identical picks the gap is +$68.84/pick (§2).

**Gate 3 — pick accounting. PASS.** 248 = 184 in-population + 64
named exclusions, every exclusion for one reason: the pick's
(same- or next-week) expiry session — 2026-12-30 or 2026-12-31 —
had not occurred on the run date.

## 2. The modeled-vs-recorded gap, in words (gate 2 expanded)

On the 165 picks that are both touch-scored and in the grid
population, the recorded ruler nets **+$6.04/pick** and the modeled
baseline nets **+$74.88/pick** — the model flatters the current
expression by **+$68.84 per pick**. The decomposition, on those same
picks:

- **Entry side (the dominant term):** the model's Black-Scholes
  entry premium averages **$4.93** where the recorded ask actually
  paid averages **$7.08**. The market charged implied volatility and
  a spread that a realized-vol BS price does not — about $215 per
  contract of the gap.
- **Exit side (partly offsetting, −$146/pick):** modeled exits are
  worse than recorded ones. Recorded WINs average +$46.08 where the
  model gives +$131.03 (the model's touch exit is valued at the
  target price with time value remaining; recorded exits were real
  bids at the touch minute, and 8 recorded touches never register
  on hourly closes at all). Recorded LOSSes average −$320.99 where
  the model gives −$383.65 (the recorded ruler carries Wednesday
  values for losses; the model holds to expiry intrinsic).
- The recorded ruler also carries a $1.32 round-turn fee; the model
  carries none (immaterial against the terms above).

**Consequence, stated plainly:** every expectancy in the grid
inherits this flattery. The grid is a ranking tool on one consistent
basis — it is not a forecast of live premium P&L, and no cell's
modeled expectancy should be quoted as an expected live figure. One
further caution on the ranking itself: the entry-side flattery comes
from charging no spread and no IV markup, and those real costs grow
with contract price — the higher-delta cells carry the largest
premiums, so the model's preference for higher deltas (§3) is the
part of the ranking least protected by the "same basis" argument.
Only real quotes (the Databento pull, a separate Josh decision) or
a forward shadow can settle that.

For reference, the governed subset's recorded record: over all four
boards, the 36 governed picks that carry a touch score net
**+$620.48 (+$17.24/pick)**; on this run's three boards, the 29
scored governed picks net **+$2,244.72 (+$77.40/pick)** recorded vs
+$174.04/pick for the modeled baseline on the same picks. The
governed list's recorded record is positive but board-dependent:
its 7 scored picks on the missing Dec-21 board net −$1,624.24.

## 3. The grid (MODELED, interim — 3 boards, 184 picks)

Full table: `grid_results.csv` (one row per cell per view).
Governed top-10 view (n = 30; the Dec-21 governed 10 are excluded
with the rest of their board), expectancy per pick, modeled:

| Cell (delta / expiry / target) | Expectancy | PF | Boards +/− (of 3) |
|---|---|---|---|
| 0.80 / next-week / 1.5× | **+$524.92** | 15.39 | 3/3 (+5,915 / +5,293 / +4,539) |
| 0.80 / same-week / 1.5× | +$432.95 | 4.88 | 3/3 |
| 0.65 / next-week / 1.5× | +$389.70 | 8.87 | 3/3 |
| 0.80 / next-week / 1.0× | +$380.12 | — (no losing picks) | 3/3 |
| 0.80 / same-week / 1.0× | +$347.70 | 19.69 | 3/3 |
| 0.65 / same-week / 1.5× | +$325.69 | 4.19 | 3/3 |
| 0.65 / next-week / 1.0× | +$286.11 | — (no losing picks) | 3/3 |
| 0.50 / next-week / 1.5× | +$268.22 | 6.03 | 3/3 |
| 0.65 / same-week / 1.0× | +$238.95 | 9.69 | 3/3 |
| 0.50 / same-week / 1.5× | +$227.34 | 4.02 | 3/3 |
| 0.50 / next-week / 1.0× | +$198.70 | — (no losing picks) | 3/3 |
| 0.50 / same-week / 1.0× | +$142.97 | 6.19 | 3/3 |
| **baseline (current expression)** | **+$141.96** | 6.08 | 3/3 |
| 0.80 / same-week / 2.0× | +$346.27 | 2.42 | 2/3 |
| 0.65 / same-week / 2.0× | +$261.33 | 2.23 | 2/3 |
| 0.50 / same-week / 2.0× | +$185.66 | 2.09 | 2/3 |
| 0.80 / next-week / 2.0× | +$170.75 | 1.40 | 2/3 |
| 0.65 / next-week / 2.0× | +$149.87 | 1.46 | 2/3 |
| 0.50 / next-week / 2.0× | +$121.71 | 1.51 | 2/3 |

Patterns (all within the model, all interim):

- **Expectancy rises with strike delta in every row** of the grid,
  on both views: 0.80 > 0.65 > 0.50 at each expiry × target
  combination. Paying up for a strike closer to the money is, in the
  model, worth more than it costs.
- **1.5× targets beat 1.0×, and 2.0× is worst** at 0.65 and 0.80
  delta — and every 2.0× cell has a negative board on the governed
  view. (Mechanics note: within a delta × expiry row the entry
  premium is identical across target multipliers — the multiplier
  only moves the exit trigger — so this comparison is purely
  exit-rule against exit-rule on the same paths: rarer touches,
  larger touch exits, the same expiry fallback.)
- **Next-week expiry ≥ same-week** in most comparisons at 1.0× and
  1.5×, on both views.
- The all-picks view (n = 184) ranks the same cell first
  (0.80 / next-week / 1.5×, +$229.71/pick) but is less tidy: that
  cell's Dec-07 board is negative on the all view (−$614.93) even
  though it is positive on the governed view.

## 4. Candidate determination (protocol definition)

A cell is a CANDIDATE only if: governed expectancy > 0 **AND**
positive on at least 3 of 4 boards **AND** beats the modeled
baseline. **No cell is certified a candidate by this run**: the
second limb cannot be evaluated while the 2026-12-21 board — the
worst on record — has no recoverable paths.

What can be said, labeled interim: 12 of the 18 cells satisfy the
two evaluable limbs and are positive on all 3 available governed
boards (the 1.0× and 1.5× cells at every delta, both expiries —
listed in §3's 3/3 rows that beat +$141.96). The strongest is
**0.80 delta / next-week expiry / 1.5× target** (+$524.92/pick
modeled governed; +$229.71 all-view). The 2.0× cells fail the
available-boards test already (each has a negative governed board),
and 0.50 / next-week / 2.0× also fails to beat the modeled baseline.

Even once the fourth board lands and a cell meets all three limbs,
the protocol's own terms apply: a candidate is a finding only after
a forward shadow. The grid alone authorizes nothing live — and §2's
calibration gap is the reason that discipline matters here.

## 5. Restatement rules applied (protocol Part 2)

- **Touch claims use the mirror as the primary baseline.** From the
  2026-12-28 placebo (recorded): the board touched 80.3% of
  touch-scored picks vs 73.7% for the mirrored placebo (discordant
  pairs 54 real-only vs 40 mirror-only, McNemar p ≈ 0.18 — favorable,
  not decisive). The driftless null (67.8%) is shown only with its
  caveat: it prices overnight gaps at zero, which miscalibrates it —
  roughly half the apparent excess over the null is that
  miscalibration. The mirror verdict stands as previously restated:
  some signal, indecisive, reversed on the Dec-21 board.
- **Boards are the unit of evidence.** Every figure above is
  reported per board or with its board split; pooled pick counts
  (184 / 213 / 248) are population descriptions, not sample sizes
  for confidence.
- **PUT/CALL split: hypothesis, not finding.** The placebo's split
  (PUT picks beat their mirrors by +11.1 pts; CALLs by +2.7 pts) is
  a post-hoc subgroup observation. The grid does not split by
  direction (the protocol did not ask it to); `per_pick_grid.csv`
  carries direction per pick so the split can be tested, not
  assumed, at the eventual verdict.

## 6. The 35 unscored picks

Full accounting in **UNSCORED-35.md**: 19 unresolved (the scorer
never resolved the underlying outcome), 14 touched-but-unpriceable
(no OPRA quote at the touch minute), 2 touched-but-unpriceable (no
recorded entry ask — MAR 2026-11-30, MA 2026-12-14, which carry no
premium figure of any kind). 33 of the 35 carry a recorded
Wednesday-ruler P&L summing to −$7,281.56. 19 of the 35 are inside
this run's grid population (the grid needs only path + sigma); the
16 from the Dec-21 board join them when that board's paths exist.

## Files

- `PROTOCOL.md` — the frozen protocol this run follows.
- `WORKLOG.md` — every step, command, and interpretation decision.
- `INPUTS.md` — sources, paths, hashes.
- `grid.py` — the computation, runnable end to end.
- `grid_results.csv` — one row per cell per view, per-board nets.
- `per_pick_grid.csv` — every pick × cell modeled result.
- `validation.json` — gate evidence, incl. all 8 gate-1b differences
  and all 64 named exclusions.
- `unscored35.json` / `UNSCORED-35.md` — Part 3 accounting.
- `bars_1h_full.json.gz` — the hourly bars as pulled (through
  2026-12-29; delete before the completion re-run).
