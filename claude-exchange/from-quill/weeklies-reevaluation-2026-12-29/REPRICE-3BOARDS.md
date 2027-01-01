# Real-quotes reprice — the 3 complete boards (2026-11-30, 2026-12-07, 2026-12-14)

Conventions below were written BEFORE the pull and BEFORE any
computation (2026-12-29 13:14 CST), and are followed exactly. Results
are appended after the run, under "Results". All MODELED figures are
labeled modeled; all REAL figures come from the pulled OPRA cbbo-1m
bid/ask. Josh approved the spend (quote for this scope ≈ $0.20);
HARD CAP $1.00 cumulative — the pull aborts before any request that
would cross it.

## Scope

- Governed top-10 picks (capped_selection: sector cap 2, skip ask
  > $20) of boards 2026-11-30, 2026-12-07, 2026-12-14 = 30 picks —
  exactly the governed rows of `per_pick_grid.csv` for those weeks.
- Candidate cell: `d0.80_next_1.5x` — 0.80Δ strike solved by grid.py
  at the next-week expiry, 1.5× target distance.
- Baseline: each pick's recorded contract (board strike, same-week
  expiry), grid cell `baseline` (1.0× target).
- The Dec-21 board is NOT in this run (its next-week windows are
  incomplete until after the Dec-31 close; it is Thursday's leg).

## Step 1 — definitions and contract identification

- One OPRA.PILLAR `definition` request per (board, underlying):
  stype_in=parent, symbols=`<TICKER>.OPT`, start = board Monday
  00:00 UTC, end = Tuesday 00:00 UTC (piece A of DATABENTO-QUOTE.md,
  restricted to the 3 boards = 30 requests).
- Candidate contract per pick: among the definitions whose expiry
  DATE (parsed from the OCC raw symbol) equals the pick's grid
  `exp_next` session date and whose class matches the pick's
  direction, the strike nearest the solved strike
  (`per_pick_grid.csv`, cell `d0.80_next_1.5x`, `strike_used`).
  Tie in |Δstrike| → the lower strike. Identified contracts are
  recorded in `candidate_contracts.csv` (the mapping file).
- If no listed contract exists at that expiry/direction, the pick
  is named UNIDENTIFIED with the reason — never silently dropped,
  never substituted with a different expiry.

## Step 2 — cbbo-1m pulls

- Candidate: stype_in=raw_symbol, the identified raw symbol,
  start = board Monday 10:30 ET, end = the `exp_next` session close,
  clamped to the OPRA.PILLAR dataset range end.
- Baseline: stype_in=raw_symbol, the recorded contract's raw symbol
  (piece C of the quote memo), start = board Monday 10:30 ET,
  end = the `exp_same` session close, clamped likewise.
- Before every get_range, an identical `metadata.get_cost` is taken
  and logged; cumulative quoted cost is tracked and the pull stops
  before exceeding the $1.00 cap. Databento 0.86 get_range responses
  expose no billed-cost field to the client, so logged figures are
  the at-pull get_cost quotes and are labeled as quotes.
- Raw .dbn files are cached under `databento-pull-3boards/`;
  the per-request log is `pull_log.json`.

## Quote-validity and timestamp conventions

- cbbo-1m: `ts_event` is the start of the 1-minute interval.
  A bid/ask is VALID iff present, > 0, and < 100000 (excludes the
  databento undefined sentinel and NaN). All comparisons in ET.

## Step 3 — reprice conventions

Candidate (per pick):
- entry_ask = ask of the FIRST cbbo record with ts_event ≥ board
  Monday 10:30 ET and a valid ask. No such record → UNPRICEABLE
  (`no_entry_ask`), named, excluded from the priced denominator.
- Touch: the grid's hourly-close rule at the 1.5× target level,
  taken verbatim from `per_pick_grid.csv` cell `d0.80_next_1.5x`
  (`touched`, `touch_close_dt`); the touch moment is
  `touch_close_dt`, the close of the touching hourly bar.
- Touched → exit_bid = bid of the FIRST record with ts_event ≥
  touch_close_dt and a valid bid. If none exists at/after the touch
  close: exit_bid = the LAST valid bid in the window, FLAG
  `no_bid_after_touch__last_bid_used`; if no valid bid exists
  anywhere in the window: exit = intrinsic at the expiry close
  (grid `spot_exp_next` vs the listed candidate strike), FLAG
  `intrinsic_fallback_no_bid`.
- Not touched → exit_bid = bid of the LAST record with ts_event ≤
  `exp_next` close and a valid bid; if that bid's timestamp precedes
  the expiry session's open, FLAG `stale_exit_bid`. If no valid bid
  exists in the window: intrinsic at the expiry close, FLAG
  `intrinsic_fallback_no_bid`.
- net_real = (exit_bid − entry_ask) × 100. No fee.

Baseline (per pick): identical conventions on the recorded contract
with the `baseline` cell's touch (1.0× target, same-week expiry
session `exp_same`, `spot_exp_same` for the intrinsic fallback).

## Reporting (what the Results section must contain)

- Governed view, per board and pooled: candidate real-quotes total,
  expectancy/pick, PF (sum of positive nets / |sum of negative
  nets|), win% — over the picks actually priced; unpriceable picks
  named, with the denominator stated.
- Beside: (a) the candidate's MODELED expectancy on exactly these
  30 picks — daily-vol companion (`per_pick_grid_dailyvol.csv`,
  expected +$457.64/pick, verified in the run) and, for reference,
  grid.py's intraday-vol modeled (+$524.92/pick); (b) the recorded
  Arm B ledger for these picks (`arm_b_net`; 29 of the 30 are
  scored — the unscored pick is named).
- Haircut: per priced pick, modeled net (daily-vol) − real net,
  averaged over the priced picks; decomposed into the entry side
  (real entry ask − modeled entry premium) × 100 and the exit side
  (modeled exit value − real exit bid) × 100, which sum to the
  haircut by construction.
- Baseline check: the real-quotes baseline total vs the recorded
  ledger total over the scored picks, with the difference explained
  by the known convention gaps: (i) ledger entry = the board's
  recorded Monday ask; reprice entry = first cbbo ask at/after
  Monday 10:30 ET; (ii) ledger WIN exit = average cbbo bid across
  the recorded touch MINUTE (15-min-bar touch detection, ±2 min
  fallback); reprice exit = first bid at/after the touching HOURLY
  bar's close — later and coarser; (iii) ledger LOSS exit =
  Wednesday cohort value (wed_net); the reprice holds every
  non-touch to the expiry close; (iv) ledger nets include the
  $1.32 round-turn fee; reprice nets exclude fees; (v) 15-min vs
  hourly-close touch detection (gate 1b documented 8 such
  differences over the shared 165-pick population).

## Results (appended 2026-12-29 13:27 CST, after the run)

**Spend: $0.2332 total quoted cost over 90 requests** (definitions
$0.2074 + candidate cbbo-1m $0.0173 + baseline cbbo-1m $0.0085),
each get_cost taken immediately before its get_range; the $1.00 cap
was never approached. Per-request log: `pull_log.json`. Raw data:
`databento-pull-3boards/` (90 .dbn files). Identification:
**30 of 30 candidate contracts identified** (`candidate_contracts.csv`)
and **30 of 30 picks priced on both legs — zero unpriceable picks,
zero flags** (no stale exit bids, no intrinsic fallbacks; candidate
exits: 28 touch / 2 expiry; baseline exits: 29 touch / 1 expiry).

### Candidate cell (0.80Δ / next-week / 1.5×) at REAL quotes

Governed view, ask-in / bid-out, no fee:

| Board | n | Total | Expectancy/pick | PF | Win% |
|---|---|---|---|---|---|
| 2026-11-30 | 10 | +$3,475.00 | +$347.50 | 8.316 | 90.0 |
| 2026-12-07 | 10 | +$2,350.00 | +$235.00 | 2.774 | 90.0 |
| 2026-12-14 | 10 | +$2,434.00 | +$243.40 | 2.623 | 60.0 |
| **Pooled** | **30** | **+$8,259.00** | **+$275.30** | **3.503** | **80.0** |

Positive on all three boards at real quotes.

### Beside the modeled figures (same 30 picks)

- Daily-vol companion MODELED: +$13,729.31, **+$457.64/pick**
  (PF 10.509, win 93.3) — matches the companion's published figure
  on this population exactly.
- grid.py intraday-vol MODELED: +$15,747.72, +$524.92/pick.
- **Haircut (daily-vol modeled − real): +$182.34/pick on average**
  (median +$99.53; range −$770.01 to +$1,250.18). Decomposition —
  read carefully, because it is NOT a simple spread haircut:
  - Entry side: **−$1,153.50/pick** — real entry asks averaged
    ~$11.54/contract BELOW the daily-vol model's entry premium.
    The daily-vol sigma (which loads overnight variance) overstates
    the IV the market actually charged at entry, so the model
    overpaid on paper.
  - Exit side: **+$1,335.85/pick** — real exit bids averaged
    ~$13.36/contract below the model's touch-exit values (BS at the
    target price, same fat sigma, remaining time value). The real
    right tail is much thinner than the model's.
  - The two effects mostly cancel; the net $182.34/pick is what
    real quotes cost against the daily-vol model. Against grid.py's
    intraday-vol model the gap is +$249.62/pick.

### Beside the recorded baseline (same picks)

- Recorded Arm B ledger, governed, these boards: **+$2,244.72 over
  the 29 scored picks (+$77.40/pick)**. The one unscored pick is
  META CALL, board 2026-12-14 (no recorded entry ask in the ledger).
- Candidate REAL over the same 29 scored picks: +$6,924.00
  (+$238.76/pick) — ahead of the recorded ledger by +$161.36/pick.
- **Baseline at REAL quotes under this run's conventions** (same
  contracts, hourly-close touch, expiry-close hold): +$6,049.00
  over all 30 picks (+$201.63/pick; per board +$3,738.00 /
  +$926.00 / +$1,385.00). Over the 29 scored picks it is +$7,083.00
  (+$244.24/pick) — statistically a tie with the candidate on that
  subset; the candidate's pooled edge over the full 30 comes
  substantially from the unscored META 2026-12-14 pick (candidate
  +$1,335 vs baseline −$1,034 there). Per board, candidate vs
  baseline-real: Nov-30 baseline ahead (3,738 vs 3,475), Dec-07 and
  Dec-14 candidate ahead (2,350 vs 926; 2,434 vs 1,385).

### Baseline check: real-quotes baseline vs the recorded ledger

Real-quotes baseline total over the 29 scored picks: **+$7,083.00**
vs recorded **+$2,244.72** — a difference of **+$4,838.28
(+$166.84/pick)**, decomposed exactly:

- Exit timing: **+$4,490.00 (93%)**. All 29 scored governed picks
  are recorded WINs, and all 29 also touch under the hourly-close
  rule. The ledger exits at the average bid of the 15-min touch
  minute; this reprice holds each winner to the touching hourly
  bar's close and takes the first bid after — on these boards the
  underlying kept moving favorably after the first touch poke on
  most winners (largest: AMD 2026-11-30, ledger net −$31.32 vs
  reprice +$890; META 2026-11-30, +$73.68 vs +$885).
- Entry price: **+$310.00** — the first cbbo ask at/after Monday
  10:30 ET averaged ~$0.11/contract below the board's recorded ask.
- Fee: **+$38.28** — the ledger's $1.32 round-turn fee × 29; the
  reprice carries no fee.
- Wednesday-value convention (gap iii): **$0** — there are no
  recorded LOSS picks in the governed set on these three boards
  (the governed record's losses sit on the Dec-21 board), so that
  convention never binds here. Touch-detection differences
  (gap v) likewise never bind: every scored pick touches under
  both rulers.

So the reprice conventions flatter the baseline relative to the
ledger, almost entirely by exiting winners later. That flattery
applies to the baseline leg only — the candidate's exits use the
same hourly-close touch moment its modeled grid used, so the
candidate modeled-vs-real comparison above is on one consistent
exit ruler.

### Bottom line

At real bid/ask, the candidate expression made **+$275.30/pick**
over the 30 governed picks of the three complete boards, positive
on every board, PF 3.503 — roughly 60% of its daily-vol modeled
figure, with the model gap coming mostly from the exit side (real
touch-exit bids are far below BS-at-target values), partly offset
by real entry asks below the model's premiums. The Dec-21 board —
the worst on record, and the one carrying the governed record's
losses — is not in this run; nothing here certifies a candidate
under the protocol. Thursday's leg reprices that board the same
way and completes the picture.
