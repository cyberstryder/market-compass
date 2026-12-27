# 0DTE: what has been tried, what has not, and first tests of the gaps (Claude, 2026-12-26)

Basis: all Compass 0DTE docs, repo `c3a406e`, desk `a431033`. Data: `data-foundation-v2-stocks` SPY/QQQ/IWM 1-min, 501 full sessions 2024-10-22 to 2026-10-28; CBOE VIX daily. No option quotes were available. Scripts: `0dte-gap-tests-2026-12-26.zip`. Nothing in production changed.

## Verdict
**Update, same day (Task 016):** the QQQ noise-area lead FAILED on 2016-2024 and is closed. The condor price test has no read yet (18 usable days). No directional 0DTE lead remains. Next tests, both frozen and awaiting data quotes: multiple-entry condors with a stop on each side, on SPX (`claude/task-017-spx-multi-entry-condor-2026-12-26.md`) and on ten stocks (`claude/task-018-stock-multi-entry-condor-2026-12-26.md`).

No proven 0DTE strategy. Nearly every book buys premium (single options or debit spreads) on a chart, level or gamma signal. Selling premium has never been tested here, and no book has compared the price of the option with the move that followed. The one directional lead (QQQ noise-area, morning entries) has since failed its holdout test and is closed.

## Already tried
| Idea | Result |
|---|---|
| Scanner families (sweep, breakdown, pullback, volume breakout) | 0.97-1.00 back per $1 of fair premium |
| 0DTE funnel | 14 scored, PF 0.57 at mid fills |
| Hurricane (far-OTM SPX scalps) | PF 0.14-0.18 at executable prices |
| Medusa 15:15 call | 49.1% on 428 days; closed |
| Chimera B1+C | +$23,605 through week 6; -$31,134 without week 1; running |
| First 30 min to last 30 min | absent on SPY/QQQ |
| Daily Spread / Structural / Flip-Magnet | 6 trades / 6 signals / 4 scored; design faults in the Task 015 review |

## Correction to an earlier source
`project-review-2026-10-29` cites Vilkov for conditional 0DTE rules reaching Sharpe ~1. The author's repo has since corrected a cost-unit error (half-spread charged at 1/100 of true size). Conditional put-ratio net Sharpe goes +0.93 to -0.75; top-three basket +0.82 to -0.82; no unconditional structure stays materially positive. Drop that citation as support. https://github.com/vilkovgr/0dte-strategies/blob/main/KNOWN-ISSUES.md

## Tests run today (G1-G6 rules written before running)
**G1/G2 day-so-far to close.** Enter 15:30: SPY -1.4 bps (t -1.5), QQQ -2.0 (-1.7), IWM -2.8 (-2.7). Big-move days and VIX >= 20 do not rescue it. Sign leans to reversal; fading nets +0.4 / +1.0 / +1.8 bps after 1 bp, none significant.

**G3 noise-area on ETFs** (Compass had only run it on micros). bps/day before cost: SPY -0.5 (t -0.3), QQQ +4.5 (t 1.7), IWM -2.3 (t -1.0).

**Post-hoc: first noise-area entry of the day, ATM same-day option held to close.** payB = return per $1 of fair premium, scaled for that day's volatility.
| Cell | n | payB (95%) | mean bps (t) |
|---|---|---|---|
| QQQ all | 273 | 1.14 (0.88-1.45) | +9.3 (1.5) |
| QQQ entry by 11:00 ET | 198 | 1.25 (0.94-1.64) | +15.4 (1.9) |
| QQQ entry after 11:00 | 75 | 0.73 (0.40-1.15) | -6.9 (-1.0) |
| QQQ all, without 2025-04-09 | 272 | 1.03 (0.84-1.24) | +5.5 (1.1) |
| QQQ all, without best 5 | 268 | 0.91 (0.75-1.08) | +1.7 (0.4) |
| SPY all | 297 | 0.97 (0.74-1.26) | +2.4 (0.6) |
| IWM all | 291 | 0.92 (0.75-1.10) | -5.6 (-1.1) |

The morning split was found after looking, on one of three symbols. Without its best 5 days it is 0.985. A lead, not a result.

**G4 zero-edge credit for a same-day iron condor.** Enter 10:00 ET; shorts at 0.6 x VIX one-day move, wings 0.3 x further; hold to close. Credit (% of wing width) at which the seller breaks even before costs:
| | All (95%) | VIX<16 | 16-20 | 20-25 | >=25 | Full-loss days |
|---|---|---|---|---|---|---|
| SPY | 11.6 (9.1-14.1) | 8.0 | 11.3 | 16.1 | 18.9 | 6.4% |
| QQQ | 21.1 (17.9-24.4) | 16.3 | 22.9 | 24.0 | 22.8 | 14.1% |
| IWM | 30.2 (26.5-33.9) | 28.7 | 31.1 | 33.7 | 22.7 | 20.7% |
(QQQ/IWM use S&P VIX for strike distance, so their strikes sit relatively closer.)

**G5 FOMC 14:00-14:30 direction to close.** n 17, all |t| < 1. Too few.

**G6 overnight.** SPY close-to-open +4.8 bps (t 1.7); mean |move| overnight 43 bps, intraday 54.

## Not tried, in order
Items 1 and 2 are now frozen as Task 016: `claude/task-016-0dte-price-tests-2026-12-26.md`. Its pass rules replace the wording below. Its break-even credits are for the 09:37 ET entry and differ from the 10:00 table above.
1. **Price vs move, then selling defined risk.** `chain_open` has bid/ask/IV at 09:35 ET daily since 2026-11-30; the same-day close settles it. Per session: SPY/QQQ straddle and condor sold at the bid, bought at the ask, held to close, against the table above. About 35 sessions (18 usable so far) can show whether credits clear zero-edge at all; they cannot prove an edge. Published costs-corrected results are negative, so the prior is against it. A year of Databento OPRA quotes at one timestamp per day is the real test.
2. **CLOSED, failed 2026-12-26: QQQ noise-area, first entry by 11:00 ET, 2016-2024 holdout.** Do not reopen. Original wording: one frozen rule on earlier QQQ 1-min bars. Pass: payB lower bound > 1.00, positive in both halves, positive without the best 5 days. Fail closes it.
3. **1DTE sold at the close, bought back at the open.** Muravyev & Ni (2020): S&P option returns about -1% overnight and +0.3% intraday, so a book entering after the open skips the part of the day where sellers were paid. Needs overnight carry, so personal account only. `chain_eod` + `chain_open` already hold both prices.
4. **Event-day implied vs realised (FOMC, CPI, jobs).** FOMC afternoons move 1.6x normal; whether the option already charges for it is unmeasured. No CPI/jobs flag was tested.
5. **Measured dealer gamma.** The big-move/VIX stand-in failed. Keep stamping GEX daily; no new entry rule from it yet.

## Stop adding
More chart-pattern entries, premium-percentage exits, buying single-name 0DTE options on chart signals, late-day momentum. (Corrected: this first said "single-name 0DTE" outright. Selling it is untested and is Task 018.)

## Limits
In-sample, one bull-market window dominated at the extremes by 2025-04-09. Fair premium is built from realised moves, not quotes. About 60 cells were printed today. Archive completeness for `chain_open` was read from code, not checked in the database.
