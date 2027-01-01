# Real-quotes reprice — all 4 boards (completion, 2026-12-31)

This file SUPERSEDES REPRICE-3BOARDS.md as the reprice readout. The
3-board figures remain visible below (§1, carried over verbatim in
substance) and the 3-board file itself is unchanged. The Dec-21 leg
was run 2026-12-31 under the IDENTICAL conventions frozen in
REPRICE-3BOARDS.md on 2026-12-29 (governed top-10; candidate cell
`d0.80_next_1.5x` — 0.80Δ next-week, 1.5× target, the interim
candidate — identified from the Monday definition snapshot, nearest
listed strike, ties to the lower strike; entry = first cbbo-1m ask
≥ Mon 10:30 ET; exit = first bid ≥ the grid's hourly-close touch
moment, else last bid ≤ expiry close; intrinsic fallback flagged;
no fee). Josh approved this leg's spend 2026-12-29; HARD CAP for
this leg $1.00.

All REAL figures come from pulled OPRA cbbo-1m bid/ask. All MODELED
figures are labeled modeled.

## Dec-21 leg — spend

**$0.0690 total quoted cost over 30 requests** (10 definitions +
10 candidate cbbo-1m + 10 baseline cbbo-1m; definitions were the
bulk, ≈$0.062 of it), each `metadata.get_cost` taken immediately
before its `get_range`; the $1.00 leg cap was never approached.
Cumulative reprice spend across both legs: **$0.3023** ($0.2332
3-board + $0.0690 Dec-21). Per-request log: `pull_log_dec21.json`.
Raw data: `databento-pull-dec21/` (30 .dbn files). Identification:
**10 of 10 candidate contracts identified**
(`candidate_contracts_dec21.csv`) and **10 of 10 picks priced on
both legs — zero unpriceable.** Candidate exits: 5 touch / 5
expiry; baseline exits: 5 touch / 5 expiry. Flags: 5 candidate
expiry exits carry `stale_exit_bid` (AMD, AXP, META, QQQ, UNH —
non-touch candidate contracts whose last valid bid in the window
precedes the Dec-31 expiry session's open, so those exit bids may
understate a Dec-31 market); no baseline flags, no intrinsic
fallbacks. Per-pick detail: `reprice_dec21.csv`.

## §1. The 3 complete boards (2026-12-29 leg, as reported then)

Candidate (0.80Δ / next-week / 1.5×) at REAL quotes, governed,
ask-in / bid-out, no fee: pooled **+$8,259.00 (+$275.30/pick,
PF 3.503, win 80%)**, positive on all 3 boards (+$347.50 /
+$235.00 / +$243.40 per pick). Daily-vol MODELED on the same 30
picks +$457.64/pick; haircut (daily-vol modeled − real)
+$182.34/pick (entry side −$1,153.50 — real asks BELOW the
daily-vol model's premiums; exit side +$1,335.85 — real touch-exit
bids far below BS-at-target). Baseline at real quotes (same 30):
+$6,049.00 (+$201.63/pick). Recorded Arm B ledger on the 29 scored
of those picks: +$2,244.72. Spend $0.2332. Full detail:
REPRICE-3BOARDS.md.

## §2. The Dec-21 board at REAL quotes (2026-12-31 leg)

Candidate (0.80Δ / next-week / 1.5×), governed 10, ask-in /
bid-out, no fee:

| Board | n | Total | Expectancy/pick | PF | Win% |
|---|---|---|---|---|---|
| 2026-12-21 | 10 | **−$8,048.00** | **−$804.80** | 0.173 | 40.0 |

Per pick (candidate net real): AMD CALL −$3,860 (expiry, stale
bid), META CALL −$3,300 (expiry, stale bid), QQQ CALL −$1,268
(expiry, stale bid), UNH PUT −$970 (expiry, stale bid), AXP PUT
−$295 (expiry, stale bid), NOW PUT −$35 (touch), CAT CALL +$120
(touch), INTC CALL +$140 (touch), MSTR CALL +$265 (touch), SNOW
CALL +$1,155 (touch). Every expiry-held candidate pick lost; the
board's damage is concentrated in the expensive next-week contracts
that never touched (AMD and META alone are −$7,160 of the −$8,048).

Beside the modeled figures (same 10 picks): daily-vol companion
MODELED −$837.80/pick; grid.py intraday-vol MODELED −$711.89/pick.
Haircut (daily-vol modeled − real) is **−$33.00/pick** on this
board — real quotes were slightly KINDER than the daily-vol model
here (entry side −$694.87/pick: real asks below the model's
premiums; exit side +$661.88/pick: real exit bids below modeled
exit values). On the bad board the model and the market agree:
both are deeply negative.

Baseline at REAL quotes (recorded contracts, same conventions):
**−$2,855.00 over the 10 picks (−$285.50/pick, PF 0.124, win
40%)** — the candidate lost roughly 2.8× the baseline on this
board at real quotes.

Baseline check vs the recorded ledger: over the 7 scored governed
picks (unscored: META CALL, QQQ CALL, SNOW CALL — META/QQQ carry a
WIN status but no arm_b_net; SNOW is UNRESOLVED), real-quotes
baseline −$1,842.00 vs recorded −$1,624.24, difference **−$217.76**,
decomposed exactly: entry +$42.00 (first cbbo asks averaged below
the recorded asks), fee +$9.24 (7 × $1.32 the reprice does not
carry), exit side −$269.00 (the 3 recorded LOSS picks are held to
expiry intrinsic/bid under the reprice instead of the ledger's
Wednesday values, plus WIN exit timing at the hourly close rather
than the 15-min touch minute). Unlike the 3-board leg — where the
conventions flattered the baseline by +$4,838 — on this board the
conventions cost the baseline $217.76, because the Wednesday-value
convention it replaces was the kinder ruler for losers.

## §3. All 4 boards at REAL quotes (pooled)

| Leg | n | Total | Expectancy/pick | PF | Win% |
|---|---|---|---|---|---|
| Candidate (0.80Δ/next/1.5×) | 40 | **+$211.00** | **+$5.28** | 1.016 | 70.0 |
| Baseline (recorded contracts) | 40 | **+$3,194.00** | **+$79.85** | 1.650 | 77.5 |

Per board, candidate real: +$3,475.00 / +$2,350.00 / +$2,434.00 /
**−$8,048.00**. Per board, baseline real: +$3,738.00 / +$926.00 /
+$1,385.00 / **−$2,855.00**.

**Bottom line of the reprice:** at real bid/ask, the candidate
expression's entire 3-board profit is erased by the fourth board.
Pooled over the governed 40 it nets +$5.28/pick — statistically
nothing — and it finishes BELOW the recorded-contract baseline
priced under identical conventions (+$79.85/pick). The candidate
won boards 2 and 3, lost board 1 narrowly, and lost board 4
catastrophically. Whatever the modeled grid says (RESULTS.md
completion section), the real-quotes ruler does not show the
0.80Δ/next-week/1.5× expression beating the current expression —
it shows a higher-variance version of it whose bad board costs
more than its good boards gain.
