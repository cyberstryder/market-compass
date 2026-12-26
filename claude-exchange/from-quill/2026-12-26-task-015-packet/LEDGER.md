# Chimera Forward Test — LEDGER

Frozen registration: `files/chimera-forward-test-registration-2026-11-15.md`
(registered 2026-11-15, approved by Josh). Measurement only; nothing live.
Configs: **base** (author's unmodified engine), **B1+C** (flipper registration),
**A** (variant-A registration, Medusa 11-state gate, six directional states).
Pricing: real OPRA ask-in / bid-out (cbbo-1m, decision minute, ±2-min fallback,
unpriceables counted). Net = gross − $1.00/contract/side.
Verdict read after 8 scored weeks (data-gap weeks don't count), per the
registration's 5-limb rule. Spend caps: $5/week, $25/calendar month, hard.

## Weekly rows

| Week | Config | Trades | Gross | Net | PF net | Win % | Max net DD | Non-target gross | Call trades |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-11-16 (wk 1) | base | 620 | +41,815 | +40,575 | 1.365 | 61.0 | −12,790 | −104,435 | 88 |
| 2026-11-16 (wk 1) | B1+C | 478 | +55,695 | +54,739 | 1.705 | 66.7 | −8,074 | −70,345 | 12 |
| 2026-11-16 (wk 1) | A | 569 | +59,235 | +58,097 | 1.649 | 64.1 | −8,706 | −83,765 | 0 |
| 2026-11-23 (wk 2) | base | 503 | −44,385 | −45,391 | 0.622 | 43.3 | −52,525 | −114,970 | 267 |
| 2026-11-23 (wk 2) | B1+C | 393 | −41,485 | −42,271 | 0.605 | 45.5 | −49,013 | −101,560 | 193 |
| 2026-11-23 (wk 2) | A | 271 | −47,750 | −48,292 | 0.435 | 38.4 | −48,292 | −84,080 | 9 |
| 2026-11-30 (wk 3) | base | 462 | −7,080 | −8,004 | 0.857 | 39.0 | −11,860 | −54,065 | 304 |
| 2026-11-30 (wk 3) | B1+C | 333 | −3,920 | −4,586 | 0.896 | 41.1 | −10,761 | −42,565 | 220 |
| 2026-11-30 (wk 3) | A | 265 | −14,265 | −14,795 | 0.656 | 34.7 | −19,310 | −39,950 | 34 |
| 2026-12-07 (wk 4) | base | 624 | −11,280 | −12,528 | 0.859 | 38.3 | −15,435 | −85,855 | 261 |
| 2026-12-07 (wk 4) | B1+C | 448 | −6,770 | −7,666 | 0.884 | 37.9 | −16,259 | −63,765 | 158 |
| 2026-12-07 (wk 4) | A | 436 | +14,925 | +14,053 | 1.259 | 45.9 | −6,433 | −51,790 | 0 |
| 2026-12-14 (wk 5) | base | 559 | +11,625 | +10,507 | 1.180 | 46.2 | −5,484 | −53,905 | 241 |
| 2026-12-14 (wk 5) | B1+C | 448 | +18,640 | +17,744 | 1.354 | 53.3 | −5,146 | −45,740 | 184 |
| 2026-12-14 (wk 5) | A | 319 | +3,060 | +2,422 | 1.059 | 49.2 | −12,441 | −37,285 | 19 |
| 2026-12-21 (wk 6) | base | 297 | +3,335 | +2,741 | 1.174 | 38.0 | −3,837 | −13,235 | 175 |
| 2026-12-21 (wk 6) | B1+C | 245 | +6,135 | +5,645 | 1.389 | 42.4 | −2,311 | −12,775 | 142 |
| 2026-12-21 (wk 6) | A | 177 | −85 | −439 | 0.965 | 36.2 | −4,342 | −11,745 | 70 |

Week 1 notes: 5 sessions, 391 RTH bars/day, no shortfall; 1,667 trips all
priced at the exact decision minute, 0 unpriceable. Workpapers:
`weeks/2026-11-16/` (STATUS.md + results/week1_aggregate.json).
Deviations/notes for the week are recorded in that STATUS.md (Fri DBIX
pull-window clamp, access only; daily-context window-seed note vs the
interim Mon/Tue score — harness verbatim, interim does not enter this ledger).

Week 2 notes: 4 sessions (Thu 2026-11-26 Thanksgiving — no session;
Fri 2026-11-27 early close, 232 DBIX bars delivered 09:30–13:38 ET);
Mon–Wed 391 RTH bars/day, no shortfall. 1,167 trips all priced,
0 unpriceable; all entries at the exact decision minute, exits 1,164
at offset 0 and 3 at offset −1 (frozen ±2-min fallback). Every config
lost on every session. Workpapers: `weeks/2026-11-23/` (STATUS.md +
results/week2_aggregate.json). Deviations/notes for the week are
recorded in that STATUS.md (Fri DBIX pull-window clamp, access only;
OPRA pull killed mid-run and resumed with no data loss or double
spend; venv package repair, harness code untouched).

Week 4 notes: 5 sessions, 391 RTH bars/day, no shortfall. 1,508 trips,
all priced, 0 unpriceable; all entries and exits at offset 0 (frozen
±2-min fallback unused). A was the only config positive this week.
**Base cumulative net crossed below −$25,000 this week (−$25,348) —
flagged prominently per the registration; the frozen read still
governs.** Workpapers: `weeks/2026-12-07/` (STATUS.md +
results/week4_aggregate.json). Deviations/notes for the week are
recorded in that STATUS.md (scripts copied from week 3 with only
DAYS / week label / work root changed, plus pull_opra PRIOR_SPEND
set to this week's DBIX total for cap accounting).

Week 3 notes: 5 sessions, 391 RTH bars/day, no shortfall. 1,079 trips,
1,060 priced, 19 unpriceable (base 11, B1+C 3, A 5 — all on Fri
2026-12-04, which Databento flagged as degraded OPRA quality; all
symbols returned rows, unpriceables counted per the registration).
Entries 1,055 at offset 0, 4 at +1, 1 at +2; exits all at offset 0
(frozen ±2-min fallback). All three configs lost the week. Workpapers:
`weeks/2026-11-30/` (STATUS.md + results/week3_aggregate.json).
Deviations/notes for the week are recorded in that STATUS.md
(pull_dbix datetime next-day for the month boundary, no Friday clamp
needed; Dec 4 degraded-data note).

Week 5 notes: 5 sessions, 391 RTH bars/day, no shortfall. 1,326 trips,
all priced, 0 unpriceable; all entries and exits at offset 0 (frozen
±2-min fallback unused). All three configs were net positive — the
first all-positive week of the test. Base cumulative net is back
above −$25,000 (−$14,841) after week 4's crossing. Workpapers:
`weeks/2026-12-14/` (STATUS.md + results/week5_aggregate.json).
Deviations/notes for the week are recorded in that STATUS.md
(scripts copied from week 4 with only DAYS / week label / work root
changed; pull_opra PRIOR_SPEND already equalled this week's DBIX
quoted total, $0.0214, so no change was needed there).

Week 6 notes: 4 sessions (Fri 2026-12-25 Christmas — no session;
Thu 2026-12-24 early close, 231 DBIX bars delivered 09:30–13:20 ET);
Mon–Wed 391 RTH bars/day, no shortfall. 719 trips, all priced,
0 unpriceable; all entries and exits at offset 0 (frozen ±2-min
fallback unused). Base and B1+C were net positive, A was not.
Workpapers: `weeks/2026-12-21/` (STATUS.md +
results/week6_aggregate.json). Deviations/notes for the week are
recorded in that STATUS.md (scripts copied from week 5 with only
DAYS / week label / work root changed, plus pull_opra PRIOR_SPEND
set to this week's DBIX total; Fri DBIX pull-window clamp, access
only).

## Medusa state distribution (evaluations per state, per week)

| Week | BULL_3 | BULL_2 | BULL_1 | NEUTRAL_BULL | NEUTRAL_BULL_CHOPPY | NEUTRAL | NEUTRAL_BEAR_CHOPPY | NEUTRAL_BEAR | BEAR_1 | BEAR_2 | BEAR_3 | UNKNOWN | None | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-11-16 (wk 1) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 42 | 336 | 0 | 15 | 395 |
| 2026-11-23 (wk 2) | 0 | 0 | 2 | 0 | 6 | 9 | 23 | 10 | 35 | 87 | 101 | 0 | 12 | 285 |
| 2026-11-30 (wk 3) | 0 | 0 | 15 | 18 | 28 | 32 | 55 | 34 | 100 | 80 | 18 | 0 | 15 | 395 |
| 2026-12-07 (wk 4) | 0 | 0 | 0 | 0 | 4 | 3 | 0 | 2 | 30 | 205 | 136 | 0 | 15 | 395 |
| 2026-12-14 (wk 5) | 0 | 0 | 6 | 4 | 1 | 16 | 23 | 45 | 84 | 52 | 149 | 0 | 15 | 395 |
| 2026-12-21 (wk 6) | 0 | 10 | 74 | 18 | 6 | 20 | 24 | 12 | 25 | 72 | 11 | 0 | 12 | 284 |

## Dual-regime tally (reporting addition, 2026-11-21)

Added at Josh's direction: every scored week now also reports BOTH
regime definitions side by side — Medusa's own tally and a standard
trend classification — plus each config's P&L split by the Medusa
state in effect at entry. **Reporting only: the frozen registration
and all verdict limbs are unchanged.** Method and worked example:
`weeks/2026-11-16/REGIME_TALLY.md` (scripts/regime_tally.py); the
companion TradingView indicator is `Regime_Dual_View.pine`
(notes: files/regime-dual-view-notes-2026-11-21.md). Engine B
definition: EMA(50) of daily close, 5-bar slope, Wilder ATR(14),
band 0.10 × ATR — BULL if close above EMA + band with EMA rising,
BEAR if below EMA − band with EMA falling, else CHOP.

| Week | Medusa (of classified evals) | Engine B (days) | Reading |
|---|---|---|---|
| 2026-11-16 (wk 1) | BEAR 380/380 (BEAR_3 336 · BEAR_2 42 · BEAR_1 2), 15 unclassified | BEAR 5/5 | Both engines agree: a bear-only week. Pooled scores measure bear-regime performance only. |

Week-1 P&L by Medusa state at entry (net): every classified entry
was BEAR-family — base BEAR_3 +34,827 / BEAR_2 +9,574; B1+C BEAR_3
+48,237 / BEAR_2 +10,710; A BEAR_3 +46,777 / BEAR_2 +10,858 (splits
sum to the ledger nets exactly; small UNCLASSIFIED early-entry
buckets: base −3,802 on 11 trades, B1+C −3,088 on 9, A none).

| Week | Medusa (of classified evals) | Engine B (days) | Reading |
|---|---|---|---|
| 2026-11-23 (wk 2) | BEAR 233/273 (BEAR_3 101 · BEAR_2 87 · BEAR_1 35 · NEUTRAL_BEAR 10), CHOP 38, BULL 2 (BULL_1), 12 unclassified | BEAR 4/4 | Bear-dominant again; BULL_1 appeared for the first time (2 evals, Mon) and A took its first call trades (9, all BULL_1-state entries). |

Week-2 P&L by Medusa state at entry (net): base BEAR −43,171 on 433
trades / CHOP +2,076 on 52 / BULL −178 on 4 / UNCLASSIFIED −4,118 on
14; B1+C BEAR −38,008 on 339 / CHOP +1,319 on 38 / BULL −248 on 4 /
UNCLASSIFIED −5,334 on 12; A BEAR −45,874 on 262 / BULL −2,418 on 9
(splits sum to the ledger nets exactly). Detail:
`weeks/2026-11-23/results/regime_tally_week2.json`.

| Week | Medusa (of classified evals) | Engine B (days) | Reading |
|---|---|---|---|
| 2026-11-30 (wk 3) | BEAR 232/380 (BEAR_1 100 · BEAR_2 80 · BEAR_3 18 · NEUTRAL_BEAR 34), CHOP 115, BULL 33 (NEUTRAL_BULL 18 · BULL_1 15), 15 unclassified | BEAR 5/5 | Bear-dominant but the first week with material BULL-family representation (33 evals vs 2 in wk 2, 0 in wk 1); Engine B bear all 5 days. |

Week-3 P&L by Medusa state at entry (net): base BEAR −5,315 on 310
trades / BULL −4,731 on 43 / CHOP −2,858 on 94 / UNCLASSIFIED +4,900
on 15; B1+C BEAR +916 on 217 / BULL −3,609 on 27 / CHOP −4,445 on 80 /
UNCLASSIFIED +2,552 on 9; A BEAR −10,602 on 231 / BULL −4,193 on 34
(splits sum to the ledger nets exactly). Detail:
`weeks/2026-11-30/results/regime_tally_week3.json`.

Week-4 P&L by Medusa state at entry (net): base BEAR −10,154 on 592
trades / CHOP −1,044 on 17 / UNCLASSIFIED −1,330 on 15; B1+C BEAR
−6,100 on 430 / CHOP +342 on 9 / UNCLASSIFIED −1,908 on 9; A BEAR
+14,053 on 436 (splits sum to the ledger nets exactly). Detail:
`weeks/2026-12-07/results/regime_tally_week4.json`.

| Week | Medusa (of classified evals) | Engine B (days) | Reading |
|---|---|---|---|
| 2026-12-07 (wk 4) | BEAR 373/380 (BEAR_2 205 · BEAR_3 136 · BEAR_1 30 · NEUTRAL_BEAR 2), CHOP 7, BULL 0, 15 unclassified | BEAR 5/5 | Near-pure bear week — BULL-family evaluations 0 for the first time since week 1; both engines agree. |

Week-5 P&L by Medusa state at entry (net): base BEAR +3,159 on 463
trades / BULL +3,788 on 26 / CHOP +2,904 on 53 / UNCLASSIFIED +656 on
17; B1+C BEAR +8,747 on 374 / BULL +4,438 on 26 / CHOP +2,965 on 35 /
UNCLASSIFIED +1,594 on 13; A BEAR −1,780 on 300 / BULL +4,202 on 19
(splits sum to the ledger nets exactly). Detail:
`weeks/2026-12-14/results/regime_tally_week5.json`.

| Week | Medusa (of classified evals) | Engine B (days) | Reading |
|---|---|---|---|
| 2026-12-14 (wk 5) | BEAR 330/380 (BEAR_3 149 · BEAR_1 84 · BEAR_2 52 · NEUTRAL_BEAR 45), CHOP 40, BULL 10 (BULL_1 6 · NEUTRAL_BULL 4), 15 unclassified | BEAR 5/5 | Bear-dominant, but the first material non-bear representation since week 3 (CHOP 40, BULL 10, concentrated Fri); A took its first BULL_1-state entries since week 2. |

Week-6 P&L by Medusa state at entry (net): base BEAR +605 on 160
trades / BULL +1,739 on 68 / CHOP −107 on 56 / UNCLASSIFIED +504 on
13; B1+C BEAR +3,448 on 131 / BULL +2,346 on 62 / CHOP −392 on 41 /
UNCLASSIFIED +243 on 11; A BEAR −2,569 on 107 / BULL +2,130 on 70
(splits sum to the ledger nets exactly). Detail:
`weeks/2026-12-21/results/regime_tally_week6.json`.

| Week | Medusa (of classified evals) | Engine B (days) | Reading |
|---|---|---|---|
| 2026-12-21 (wk 6) | BULL 102/272 (BULL_1 74 · NEUTRAL_BULL 18 · BULL_2 10), BEAR 120 (BEAR_2 72 · BEAR_1 25 · NEUTRAL_BEAR 12 · BEAR_3 11), CHOP 50, 12 unclassified | BEAR 2/4, CHOP 2/4 | First bull-material week of the test — BULL-family evaluations 102 vs 0–33 in weeks 1–5; BULL_2 appeared for the first time (10 evals); A took 70 call trades, its most in any week. |

## Cumulative (after week 6; 6 of 8 scored weeks)

| Config | Trades | Gross | Net | PF net | Non-target gross | Call trades | Weeks net-positive |
|---|---:|---:|---:|---:|---:|---:|---:|
| base | 3,065 | −5,970 | −12,100 | 0.973 | −426,465 | 1,336 | 3/6 |
| B1+C | 2,345 | +28,295 | +23,605 | 1.066 | −336,750 | 909 | 3/6 |
| A | 2,037 | +15,120 | +11,046 | 1.034 | −308,615 | 132 | 3/6 |

No config's cumulative net is below −$25,000. No verdict read
(week 6 of 8); the frozen read still governs.

## Spend

| Period | DBIX | OPRA | Total | Cap |
|---|---:|---:|---:|---:|
| Week 2026-11-16 | $0.0215 | $0.0261 | $0.0476 | $5/wk |
| Week 2026-11-23 | $0.0153 | $0.0164 | $0.0317 | $5/wk |
| November 2026 (month) | — | — | $0.0793 | $25/mo |
| Week 2026-11-30 | $0.0215 | $0.0294 | $0.0509 | $5/wk |
| Week 2026-12-07 | $0.0214 | $0.0203 | $0.0417 | $5/wk |
| Week 2026-12-14 | $0.0214 | $0.0175 | $0.0389 | $5/wk |
| Week 2026-12-21 | $0.0153 | $0.0079 | $0.0232 | $5/wk |
| December 2026 (month) | — | — | $0.1547 | $25/mo |

Week-1 spend includes the 2026-11-18 interim job's $0.0169 (Mon/Tue DBIX +
OPRA), which its STATUS assigned to this test's weekly/monthly caps.
Morning slice: $0 incremental spend every week (arithmetic on the base
trade list); its ledger is MORNING_SLICE_LEDGER.md in this dir.
