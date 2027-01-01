# Weeklies Reevaluation — Results (COMPLETE RUN, 2026-12-31)

**STATUS: COMPLETE — all 4 boards.** The completion section below
(§§C1–C7) is the final readout under the frozen PROTOCOL.md. The
interim 3-board report follows it, marked superseded, with its
numbers kept visible as history. Every premium figure in the grids
is **MODELED** (Black-Scholes at each pick's ex-ante realized
volatility; see PROTOCOL.md). Modeled figures are not recorded
results and are never labeled as such. Recorded figures are the
touch shadow's Arm B ledger and are labeled "recorded". Real-quotes
figures come only from the Databento reprice (REPRICE-4BOARDS.md)
and are labeled "real".

---

# COMPLETION — the full 4-board run (2026-12-31)

## C1. Validation gates (protocol Part 1 — reported before any cell)

**Gate 1a — the inherited record reproduces. PASS.** Re-scoring on
the placebo's cached 15-min bars reproduces the ledger exactly:
171 touches / 213 touch-scored picks, 185 touches over all 248
picks, **zero mismatches**; recorded totals recompute to the cent
(cumulative −$5,833.16; expectancy −$27.39/pick; wins 171 avg
+$55.86; losses 42 avg −$366.32). Fresh-pull sigmas match the
placebo's stored sigmas to within 5.0e-06 (max abs diff, 213
compared).

**Gate 1b — hourly-close touches at 1.0× vs the record. PASS, with
11 named differences, each mechanically explained.** On the 211
touch-scored picks in the grid population, hourly closes touch 158
times vs 169 recorded. All 11 differences are the interim run's
kind — a recorded WIN whose underlying poked through the target
inside an hour but closed that hour back inside. The 8 interim
differences stand (CRM, NFLX, ORCL, UBER CALLs 2026-11-30; ABBV
PUT, ASML CALL, PFE CALL 2026-12-07; BKNG CALL 2026-12-14); the 3
new ones are all on the Dec-21 board: **COIN PUT** (best hourly
excursion 0.960 of target distance), **GE PUT** (0.062), **TGT
CALL** (0.820). Full evidence per pick is in validation.json.

**Gate 2 — modeled baseline vs recorded. REPORTED, gap stated
plainly (see §C2).** The modeled current expression on the full
246-pick population: expectancy **−$13.83/pick** (total −$3,401.97,
PF 0.888, win 65.9%). The recorded ruler on its 213 picks:
**−$27.39/pick**. On identical picks the model flatters the
current expression by **+$43.75/pick** (§C2).

**Gate 3 — pick accounting. PASS.** **248 = 246 in-population + 2
named exclusions.** The near-zero exclusions the completion
expected: **SMCI CALL and UBER CALL, board 2026-12-21** — their
recorded expiry is 2026-12-31, so their next-week expiry session
is **2027-01-07, which has not occurred** on the run date
(2026-12-31); no hourly bar exists for that session. Every other
pick — including all 62 Dec-21 picks whose paths run through the
Dec-30/Dec-31 sessions, and all 35 previously unscored picks —
is in the population. **Neither exclusion is a governed pick: the
governed view is complete at 40 of 40.**

One deviation, logged in WORKLOG.md with timestamps: the governed
walk's dependency (`score_top10_rule.walk`) changed signature on
2026-12-29 evening (a new shadow arm), which broke
`capped_top10.capped_selection` and crashed the first completion
attempt. A one-line compatibility repair in `capped_top10.py`
(passing the arm's sector_cap / price_cap explicitly — the same
frozen rule: sector cap 2, $2,000 price skip) restored it; the
governed sets for the three interim boards reproduce the interim
run's membership **exactly**, pick for pick, and Dec-21 selects 10
with 0 unpriced. No method changed.

## C2. The modeled-vs-recorded gap, in words (gate 2 expanded)

On the **211 picks that are both touch-scored and in the grid
population**, the recorded ruler nets **−$27.85/pick** and the
modeled baseline nets **+$15.90/pick** — the model flatters the
current expression by **+$43.75 per pick** on the full population
(the interim 3-board measurement was +$68.84/pick on 165 picks;
the gap narrows because the Dec-21 board's modeled baseline is
itself deeply negative there). The entry side remains the dominant
term: the model's Black-Scholes entry premium averages **$4.70**
where the recorded ask actually paid averages **$6.53** — the
market charges implied volatility and a spread that a
realized-vol BS price does not.

**Consequence, stated plainly (unchanged from the interim):**
every expectancy in the grid inherits this flattery. The grid is
a ranking tool on one consistent basis — it is not a forecast of
live premium P&L, and no cell's modeled expectancy should be
quoted as an expected live figure. §C6's real-quotes reprice is
the check on exactly this, and it does not corroborate the grid's
headline (§C6).

For reference, the governed subset's recorded record over all
four boards: the 36 governed picks that carry a touch score net
**+$620.48 (+$17.24/pick)** — positive, and entirely carried by
the first three boards; the Dec-21 governed 7 scored picks net
−$1,624.24.

## C3. The grid (MODELED, complete — 4 boards, 246 picks)

Full table: `grid_results.csv` (one row per cell per view).
Governed top-10 view (n = 40), expectancy per pick, modeled:

| Cell (delta / expiry / target) | Expectancy | PF | Boards +/− (of 4) |
|---|---|---|---|
| 0.80 / same-week / 1.5× | **+$272.77** | 2.52 | 3/4 (+6,002 / +3,301 / +3,686 / −2,078) |
| 0.80 / next-week / 1.5× | +$215.72 | 1.83 | 3/4 (+5,915 / +5,293 / +4,539 / −7,119) |
| 0.80 / same-week / 1.0× | +$199.33 | 2.81 | 3/4 |
| 0.80 / same-week / 2.0× | +$194.78 | 1.69 | 3/4 |
| 0.65 / same-week / 1.5× | +$188.64 | 2.15 | 3/4 |
| 0.65 / next-week / 1.5× | +$155.43 | 1.73 | 3/4 |
| 0.80 / next-week / 1.0× | +$137.73 | 1.70 | 3/4 |
| 0.65 / same-week / 1.0× | +$114.93 | 2.06 | 3/4 |
| 0.50 / next-week / 1.5× | +$108.21 | 1.70 | 3/4 |
| 0.50 / same-week / 1.5× | +$107.59 | 1.77 | 3/4 |
| 0.65 / next-week / 1.0× | +$106.67 | 1.76 | 3/4 |
| 0.50 / next-week / 1.0× | +$73.89 | 1.82 | 3/4 |
| 0.50 / same-week / 2.0× | +$63.50 | 1.29 | 3/4 |
| **baseline (current expression)** | **+$39.00** | 1.39 | 3/4 (+1,999 / +1,049 / +1,211 / −2,699) |
| 0.50 / same-week / 1.0× | +$38.50 | 1.39 | 3/4 |
| 0.65 / same-week / 2.0× | +$126.75 | 1.50 | 2/4 |
| 0.50 / next-week / 2.0× | −$40.83 | 0.87 | 2/4 |
| 0.65 / next-week / 2.0× | −$85.47 | 0.82 | 2/4 |
| 0.80 / next-week / 2.0× | −$113.69 | 0.81 | 2/4 |

Patterns (all within the model):

- **The Dec-21 board is negative for every governed cell and for
  the baseline** — the interim warning was correct: it was the
  worst board on record, and no expression of these selections
  survives it on the governed view. Every cell's 3/4 board record
  is the same shape: positive on Nov-30, Dec-07, Dec-14; negative
  on Dec-21.
- **The top cell changes hands.** The interim leader (0.80 /
  next-week / 1.5×) falls to second: its next-week paths run
  through Dec-31 and it loses −$7,119 on the Dec-21 board. The
  same-week version of the same cell loses only −$2,078 there and
  takes first place. On the bad board, the shorter expression
  bleeds less — the Dec-21 lesson is about time exposure, not
  strike distance.
- **Expectancy still rises with strike delta** in nearly every
  governed row (0.80 > 0.65 > 0.50), and **1.5× targets still beat
  1.0× and 2.0×** at 0.65/0.80 same-week; the next-week 2.0× cells
  are now outright negative.
- The all-picks view (n = 246) is far weaker: baseline −$13.83/
  pick, top cell the same 0.80/same/1.5× at only +$44.11/pick and
  positive on just 2 of 4 boards. The governed subset is doing
  real work in the governed figures — boards, not picks, remain
  the unit of evidence, and there are four of them.

## C4. Candidate determination (protocol definition)

A cell is a CANDIDATE only if: governed expectancy > 0 **AND**
positive on at least 3 of 4 boards **AND** beats the modeled
current-expression baseline (+$39.00/pick governed).

**13 of the 18 cells are certified CANDIDATES under the frozen
definition** — every 1.0× and 1.5× cell at every delta and both
expiries, plus 0.80/same-week/2.0× and 0.50/same-week/2.0×. Each
is positive on exactly the same 3 boards and negative on Dec-21;
the protocol's limb is "at least 3 of 4", and they meet it as
written. The strongest candidate — the one a forward-shadow
registration would name — is **0.80 delta / same-week expiry /
1.5× target: +$272.77/pick modeled (governed), PF 2.52, win
80.0%, per-board nets +$6,002 / +$3,301 / +$3,686 / −$2,078.**

**CORRECTION (labeled, to the interim report):** the interim §3
table and §4 miscounted the 2.0× cells. On the GOVERNED view,
0.50/same-week/2.0× and 0.80/same-week/2.0× were positive on all
3 available boards and beat the baseline, so **14 cells (not 12)**
passed the two evaluable limbs; the interim §3 "2/3" rows for
those cells were wrong (their negative boards were on the
all-picks view). The interim text below is kept as history; this
correction supersedes it. (In the complete run above, both cells
again qualify — as candidates, at +$63.50 and +$194.78.)

What certification does and does not mean, in the protocol's own
terms: a candidate is a finding only after a forward shadow — the
grid alone authorizes nothing live. And the companions below
(§§C5–C6) are the reason that discipline matters here: under
corrected vol the candidate set shrinks to 5 cells, and at real
quotes the interim candidate's pooled edge over the baseline
disappears entirely. **What happens next, per the protocol: the
strongest certified candidate earns a forward-shadow
registration proposal to Josh — nothing live, no rule change.**

## C5. Companion runs (labeled companions — never merged into the frozen figures)

### C5a. Vol-corrected companion (daily close-to-close sigma, 4 boards)

`grid_dailyvol.py` extended to all 4 boards: identical picks,
paths, strikes, targets and walk; the ONLY change is the sigma —
daily close-to-close log-return volatility over the same 4
pre-board weeks. Validation (a): with the original intraday sigma
the companion machinery reproduces the new `grid_results.csv`
EXACTLY (max abs difference 0.0, all 38 rows). Validation (b):
per-pick daily/intraday annualized-sigma ratio over the 246
picks: **median 1.676, IQR [1.458, 1.834], range [1.011, 2.920]**
— against Claude's independently measured median 1.67. All
figures MODELED, still spread-free.

- Corrected baseline: all-picks **−$150.11/pick** (frozen
  −$13.83; recorded −$27.39); governed **−$114.20/pick** (total
  −$4,568.13, PF 0.452), boards +$1,217 / −$552 / +$12 / −$5,245 —
  under corrected vol the current expression is negative even on
  its governed view.
- Governed cells meeting the candidate limbs against the
  corrected baseline: **5** — 0.65/same/1.5× (+$4.59) and the four
  0.80-delta 1.0×/1.5× cells. The strongest is again **0.80 /
  same-week / 1.5×, +$160.88/pick** (boards +$5,346 / +$1,090 /
  +$2,938 / −$2,938), with 0.80/next/1.5× second at +$133.78.
- All-picks view: **no cell** meets the limbs (the top all-picks
  cell, 0.80/same/1.0×, is itself negative at −$74.99/pick).
- Read: the frozen grid's headline direction (higher delta,
  1.5× target) survives the vol correction on the governed view,
  compressed; the all-picks profitability does not. Full table:
  `grid_results_dailyvol.csv`; per-pick:
  `per_pick_grid_dailyvol.csv` (4,674 pick-cells).

### C5b. Early-close (RTH-only) companion (4 boards)

`grid_rth.py`: identical to the frozen grid EXCEPT bars starting
at/after a session's XNYS close are dropped from the walked
series and expiry spots are recomputed from the remaining bars —
Claude's point that grid.py's 13:00–15:00 ET bars on early-close
days are after-hours prints, so a Dec-24 expiry spot in the
frozen run is not the 13:00 close. Dropped: 236 pick-path bars
(Dec-07 board 2, Dec-14 board 63, Dec-21 board 171; Nov-30 board
0 — its paths touch no early-close session). The affected cells
are the same-week cells expiring on Dec-24 and the next-week
cells whose expiry session is Dec-24. All figures MODELED.

- Governed baseline, RTH-only: **+$46.87/pick** (frozen +$39.00);
  its Dec-21 board improves from −$2,699 to −$2,384.
- Candidate determination **unchanged**: the same 13 cells meet
  the limbs; the strongest is again 0.80/same/1.5× at
  **+$290.16/pick** (boards +$6,002 / +$3,301 / +$3,686 /
  **−$1,382** — the RTH fix softens its Dec-21 loss by $696,
  because its Dec-24 expiry spot becomes the 13:00 close instead
  of a later after-hours print).
- 31 of 38 cell-view rows change at all; the largest governed
  change is +$738 total (0.80/same/2.0×). The frozen run stands
  as reported in §C3; this companion says the early-close defect
  is worth roughly +$8 to +$18/pick on the governed same-week
  cells and does not change any conclusion. Full table:
  `grid_results_rth.csv`; per-pick: `per_pick_grid_rth.csv`.

## C6. Real-quotes reprice — 4 boards (Databento, Josh-approved)

Full report: **REPRICE-4BOARDS.md** (supersedes the 3-board
file, whose figures remain visible there). The Dec-21 leg ran
2026-12-31 under the 3-board leg's frozen conventions (candidate
= 0.80Δ / next-week / 1.5×, the interim candidate; recorded
baseline contracts). **Spend for this leg: $0.0690** over 30
requests (cap $1.00, never approached); cumulative reprice spend
$0.3023. 10/10 contracts identified, 10/10 picks priced on both
legs, zero unpriceable; 5 candidate expiry exits flagged
`stale_exit_bid`.

- Candidate REAL, Dec-21 board: **−$8,048.00 (−$804.80/pick,
  PF 0.173, win 40%)**.
- Candidate REAL, all 4 boards pooled: **+$211.00 (+$5.28/pick,
  PF 1.016)** — the fourth board erases the 3-board leg's
  +$8,259.
- Baseline REAL, all 4 boards pooled: **+$3,194.00
  (+$79.85/pick, PF 1.650)** — at real quotes the candidate
  finishes BELOW the current expression priced identically.

**Stated plainly:** the reprice does not corroborate the modeled
grid's candidate ranking. The modeled candidate determination in
§C4 stands as the protocol's frozen output; the real-quotes
ruler — the only one here that charges actual spreads — shows
the interim candidate as a higher-variance expression whose bad
board costs more than its good boards gain. Any forward-shadow
registration proposal (§C4) goes to Josh with both rulers on the
table.

## C7. Restatement rules, unscored picks, files

- Protocol Part 2 restatements from the interim §5 stand
  unchanged (mirror is the primary touch baseline, with the
  driftless-null overnight-gap caveat; boards are the unit of
  evidence; the PUT/CALL split remains a hypothesis, not a
  finding — `per_pick_grid.csv` still carries direction per pick).
- The 35 unscored picks (UNSCORED-35.md): **all 35 are now in the
  grid population** (the grid needs only path + sigma); the
  recorded-ledger accounting of the 35 is unchanged.
- Completion files in this directory: `grid.py` (frozen,
  unchanged), `grid_results.csv`, `per_pick_grid.csv`,
  `validation.json` (all regenerated on the full population);
  `grid_dailyvol.py` / `grid_results_dailyvol.csv` /
  `per_pick_grid_dailyvol.csv` (vol-corrected companion, 4
  boards); `grid_rth.py` / `grid_results_rth.csv` /
  `per_pick_grid_rth.csv` (RTH-only companion);
  `pull_reprice_dec21.py`, `candidate_contracts_dec21.csv`,
  `reprice_dec21.csv`, `pull_log_dec21.json`,
  `databento-pull-dec21/` (Dec-21 reprice leg);
  `REPRICE-4BOARDS.md`; `analyze_completion.py` + `digest.json`
  (the read-only digest every figure in §§C1–C6 was taken from);
  interim outputs preserved as `grid_results_interim3.csv`,
  `per_pick_grid_interim3.csv`, `validation_interim3.json`,
  `grid_results_dailyvol_interim3.csv`,
  `per_pick_grid_dailyvol_interim3.csv`. `bars_1h_full.json.gz`
  is the fresh pull (bars through 2027-01-01, the run date's last
  session; MD5 in INPUTS.md's completion note).

---

# INTERIM REPORT (2026-12-29) — SUPERSEDED by the completion above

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

## Errata + Claude's verification (appended 2026-12-29, after the interim delivery)

Claude's independent verification (claude-exchange commit 9349066)
reproduced the arithmetic exactly — ledger, gates 1a/1b/3, all 3,496
pick-cells (max difference $0.02), the unscored-35 accounting, and
the governed 3-board recorded figure. Two corrections to THIS
report stand:

1. **§3/§4 miscount the 2.0× cells.** On the GOVERNED view,
   0.50/same-week/2.0× (+4,284 / +1,191 / +95) and 0.80/same-week/2.0×
   (+6,736 / +3,292 / +360) are positive on all three available
   boards and beat the modeled baseline — the §3 table's "2/3" for
   those rows is wrong (their negative boards are on the all-picks
   view), and **14 cells, not 12**, pass the two evaluable limbs.
   The completion RESULTS.md restates §3/§4 in full.
2. **The sigma is intraday-only.** It is built from same-session
   hourly returns, so overnight variance is excluded while the paths
   include overnight gaps. Claude measured daily close-to-close vol
   at a median 1.67× the model's vol; at vol ×1.3 the all-picks
   modeled baseline falls to +$2.07/pick, and at daily vol it is
   −$65/pick with only 6 of 18 all-picks cells positive. On the
   governed view, 0.65/0.80 delta at 1.0× and 1.5× stay positive on
   all three boards under corrected vol, and 0.80/next/1.5× stays
   first. §2's caution is also corrected: underpriced vol flatters
   at-the-money cells most — the 0.80-delta ranking survives the vol
   fix best; it remains unprotected against spreads, which nothing
   here models. The completion run reports a daily-vol companion grid
   beside the frozen run.

Claude's Dec-21 preview (outside the protocol, same-week cells, 44
scored picks): every previewed cell is deeply negative on that board
(−$8,857 to −$16,138), and at vol ×1.3 only 0.80/same/1.5× keeps a
positive 4-board per-pick figure (+$5). Also noted: the protocol
freeze is unproven as packaged (protocol, code and results in one
commit; the interim WORKLOG.md carries no step timestamps) — the
completion worklog timestamps every step; the package count in the
cover note was 23 files, not 24.

## Vol-corrected companion grid (interim, 3 boards, appended 2026-12-29)

A companion run (`grid_dailyvol.py`), identical to the frozen grid in
every respect — same 184 picks, same cached hourly paths, same
strikes/targets/walk, grid.py's own machinery imported unchanged —
EXCEPT the sigma: **daily close-to-close log-return volatility over
the same 4 pre-board weeks** per pick, instead of the frozen run's
intraday-only hourly sigma. Annualization is on grid.py's own BS
clock (trading hours / 1638 per year): a daily return spans one
6.5-hour session, so the daily sigma enters as
sigma_daily / √6.5 per-hour-equivalent, i.e. sigma_daily × √252
annualized. All figures below are **MODELED**, on the same 3 boards
as the frozen interim run (2026-11-30, 2026-12-07, 2026-12-14). This
companion does not replace the frozen run; the Dec-21 board is still
missing, so this is still interim, and it is still spread-free —
nothing here models the bid/ask or IV markup of §2.

**Validation.** (a) With the original intraday sigma, the companion
machinery reproduces `grid_results.csv` EXACTLY — max absolute
difference 0.0 across all 38 rows, baseline and top cell included.
(b) The per-pick daily/intraday annualized-sigma ratio across the
184 picks: **median 1.70, IQR [1.51, 1.88], range [1.01, 2.92]** —
against Claude's independently measured median 1.67, IQR
[1.49, 1.85]. The two measurements agree.

**The corrected baseline.** All-picks view: expectancy **−$70.13/
pick** (total −$12,904.00, PF 0.576, win 65.8%) — against +$51.38 in
the frozen run and −$27.39 recorded. Governed view: expectancy
**+$22.56/pick** (total +$676.87, PF 1.229, win 73.3%), boards
+$1,217 / −$552 / +$12 — against +$141.96 frozen, and no longer
positive on all three boards (Dec-07 is negative). Claude's
sensitivity figure for the all-picks baseline at daily vol was
−$65/pick; the full companion run puts it at −$70.13. Same picture.

**Governed top-10 view (n = 30), MODELED, corrected vol** —
expectancy per pick:

| Cell (delta / expiry / target) | Expectancy | PF | Boards +/− (of 3) |
|---|---|---|---|
| 0.80 / next-week / 1.5× | **+$457.64** | 10.51 | 3/3 (+5,449 / +4,412 / +3,868) |
| 0.80 / next-week / 1.0× | +$334.60 | — (no losing picks) | 3/3 |
| 0.80 / same-week / 1.5× | +$312.46 | 2.83 | 3/3 |
| 0.80 / same-week / 1.0× | +$285.75 | 12.57 | 3/3 |
| 0.65 / next-week / 1.5× | +$278.36 | 4.24 | 3/3 |
| 0.65 / next-week / 1.0× | +$222.20 | — (no losing picks) | 3/3 |
| 0.65 / same-week / 1.5× | +$171.20 | 2.09 | 3/3 |
| 0.80 / same-week / 2.0× | +$163.66 | 1.45 | 2/3 |
| 0.65 / same-week / 1.0× | +$139.70 | 4.16 | 3/3 |
| 0.50 / next-week / 1.0× | +$128.29 | 12.73 | 3/3 |
| 0.50 / next-week / 1.5× | +$125.73 | 2.13 | 2/3 |
| 0.50 / same-week / 1.5× | +$48.20 | 1.33 | 1/3 |
| 0.65 / same-week / 2.0× | +$27.82 | 1.08 | 1/3 |
| 0.50 / same-week / 1.0× | +$24.01 | 1.25 | 2/3 |
| **baseline (current expression)** | **+$22.56** | 1.23 | 2/3 |
| 0.50 / same-week / 2.0× | −$71.75 | 0.76 | 1/3 |
| 0.80 / next-week / 2.0× | −$92.91 | 0.85 | 1/3 |
| 0.65 / next-week / 2.0× | −$140.14 | 0.74 | 1/3 |
| 0.50 / next-week / 2.0× | −$150.86 | 0.65 | 1/3 |

Full table: `grid_results_dailyvol.csv`; per-pick:
`per_pick_grid_dailyvol.csv` (3,496 pick-cells, same schemas as the
frozen outputs).

**Cells positive on all 3 governed boards: 9** — 0.50/next/1.0×;
0.65 at 1.0× and 1.5×, both expiries; 0.80 at 1.0× and 1.5×, both
expiries. All 9 also beat the corrected governed baseline (+$22.56).
This matches Claude's sensitivity summary (his 0.65/0.80 eight) and
adds one cell his selected-cell run did not report a board split
for: 0.50/next-week/1.0×.

**All-picks view (n = 184), MODELED, corrected vol:** only **6 of 18
cells** have positive expectancy (0.65/next 1.0× +$34.15,
0.65/next 1.5× +$9.21, 0.80/same 1.0× +$40.66, 0.80/same 1.5×
+$26.71, 0.80/next 1.0× +$88.56, 0.80/next 1.5× +$69.50), and
**none is positive on all three boards** — each has a negative
Dec-07 or Nov-30 board. Same counts as Claude's sensitivities.

**How the ranking changes vs the frozen grid:**
- The top cell is unchanged: **0.80 / next-week / 1.5× stays first**
  on both views (governed +$524.92 → +$457.64; all-picks +$229.71 →
  +$69.50, where it now ranks second behind 0.80/next/1.0× +$88.56).
- The delta ordering survives intact: 0.80 > 0.65 > 0.50 in every
  governed row, exactly as frozen — the vol correction compresses
  the high-delta advantage but does not reverse it.
- The 2.0× column collapses: 4 of 6 governed 2.0× cells now have
  negative expectancy (frozen: all 6 positive), and neither
  same-week 2.0× cell keeps its 3/3 board record.
- The governed 3/3-positive count falls from 14 cells (frozen, per
  the errata above) to 9; the five that fall out are the 0.50-delta
  same-week cells, 0.50/next/1.5×, and the two same-week 2.0× cells.
- The current expression's governed baseline falls from +$141.96
  (3/3 boards) to +$22.56 with a negative board — under corrected
  vol the frozen expression no longer clears even the
  positive-on-all-boards pattern on its own governed view.

**Candidate determination is unchanged in kind:** none can be
certified — the protocol's ≥3-of-4-boards limb still cannot be
evaluated without the Dec-21 board, and the frozen run remains the
protocol's run. What the companion settles is narrower: the frozen
grid's headline direction (higher delta, next-week, 1.5×) is NOT an
artifact of the intraday-only sigma on the governed view, while the
all-picks view's apparent profitability WAS. Thursday's completion
run reports this companion beside the frozen grid on all 4 boards.
