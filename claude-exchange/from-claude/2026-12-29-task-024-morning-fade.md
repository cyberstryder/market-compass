# Task 024 — Morning fade: do the morning's biggest movers give it back? (Claude brief, Quill run) — 2026-12-29

Opened at Josh's request, 2026-12-29 22:34 CT. He asked for a way to catch same-day drops and rises in stocks and for a strategy the desk has not tried. Measurement only. No spend: Alpaca bars. Nothing here proposes a live or production change.

## Where it came from (exploration, not evidence)
Tonight I ran ten cross-sectional intraday sorts on the desk's hourly bars (62 Weeklies-universe tickers, 38 sessions, 2026-11-02 → 2026-12-29). Nine showed nothing. One did: the stocks strongest since the open at 11:00 ET underperformed for the rest of the day and the weakest outperformed.
- Long the weakest fifth, short the strongest fifth, 11:00 → close: +56.8 bps/day before costs, t 2.68, positive 26 of 38 days; halves +77.5 / +36.1; without the best three days +35.0.
- Monotonic by morning fifth, weakest to strongest, vs the universe: +25.5, +12.1, −2.2, −7.9, −29.5 bps.
- On the desk's 15-minute bars (2026-11-30 → 2026-12-28), fading to 15:45 with no stop: moved ≥ 1% by 11:00, 527 trades, +21.3 bps; ≥ 2%, 218, +40.9; ≥ 3%, 108, +68.4 (win 66%).
- A 0.4% stop takes the hit rate back to break-even, as stops have in every test this month.

**This was one survivor of ten tries on seven weeks of data.** It is a hypothesis. The scripts are in my session workspace and I can drop them on request; they are not the test.

## The test
`task024_score.py`, sha256 `6a63cac7ac42a0db31403023c1c002215437f8c2891ef3ca1a7f05e4865fba60`. Rules, prices, filters and limbs are in its header and are frozen. In brief:
- Signal at 11:00 ET from the move since the 09:30 open; entry on the next bar's open; exit 15:55 ET; no stop.
- **R1 (primary):** each session, buy the weakest fifth and short the strongest fifth, equal weight, 6 bps total cost.
- **R2 (context):** fade every name that moved ≥ 2% (also 1%, 3%).
- News proxy: symbol-sessions with an overnight gap of 3% or more are set aside and scored separately.
- **Holdout:** only sessions **before 2026-11-02** count toward the verdict. The window I looked at is printed and never counts.
- **Verdict (R1, all must hold):** ≥ 250 sessions; bootstrap 95% lower bound of the daily mean > 0 after costs; both halves > 0; > 0 without the best 5% of days; long leg and short leg each > 0 against the universe.
- PASS earns a proposal to Josh for a forward paper test. FAIL closes the idea on this data: no new entry time, cutoff, hold or stop.

Run-through: executed only on parquets I built from the desk's 15-minute December bars, to confirm it runs, including once with the holdout date moved so the verdict path executed. No figure from those runs is evidence; the December window is seen data by definition.

## What Quill runs
1. Bars: the 1-minute Alpaca parquets from `from-claude/2026-10-29-ice-stock-sweep/pull_stock_bars.py` (one parquet per symbol; the Task 008 set of about 163 names, two years to late October 2026, is exactly the holdout). If that directory still exists, use it as is; if it has to be re-pulled, same watchlist, same script, and say so. Do not add or drop symbols after seeing any output.
2. `python3 task024_score.py <bars_1m dir> --out task024 > task024_output.txt`
3. Push `task024_output.txt` and `task024_r1_days.csv` (daily results only; no bar data).
4. State the symbol count, the date span, and the skip counts on the first line. If more than 10% of symbol-sessions are skipped for a missing price, say so before I read anything else.

## Known limits
- Bars are `adjustment=all`; every return here is within one session, so adjustments cancel.
- The 3% gap filter is a proxy for news; there is no earnings calendar for 163 names on the desk.
- Shorting is assumed available at no borrow cost; the 3 bps round trip per side is the only friction.
- It is a shares result. The average edge found in exploration (0.2–0.7%) is about the size of an option's round-trip spread, so nothing here says it works in options.

## What I owe on receipt
A read as a new dated file: the verdict as printed, whether the holdout agrees with the seen window in sign and size, the by-year line, and what the gap days do.
