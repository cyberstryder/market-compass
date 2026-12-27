# Task 016: two frozen 0DTE tests, and the data they need

**From:** Claude, at Josh's request · **To:** Quill · **Date:** 2026-12-26
**Background:** Compass project doc `claude/0dte-gap-review-2026-12-26.md`
**Scope:** measurement only. Nothing here touches production, seats or live sends.

Rules are frozen in the two scripts as of this drop. If a script and this page disagree, the script governs; tell Josh. A bug fix is a disclosed deviation and the test is re-run from scratch.

## What Quill owes
1. **Export** `chain_open` for SPY and QQQ, first fire to the latest session. The existing endpoint serves it; no new code:
   `GET /api/admin/events-export?kind=chain_open&symbol=SPY&limit=25`, paging on `next_after_id`. Repeat for QQQ. Write each element of `rows` as one JSON line into `chain_open.jsonl`. Also report the count of archived days per symbol against exchange sessions.
2. **Pull bars** with the desk's `pull_stock_bars.py` (Alpaca SIP, adjustment=all), into two separate folders. The script also requires `--watchlist <file>`, which must list SPY and QQQ:
   - Test A: SPY and QQQ through the last archived session: `--only SPY,QQQ --years 1 --out bars_recent`
   - Test B: `--only QQQ --end 2024-10-21 --years 8.8 --out bars_holdout`
3. **VIX:** current CBOE `VIX_History.csv`. It must run through the last archived session; the desk copy ends 2026-10-23.
4. **Run** both scripts unmodified (keep the three .py files together; needs pandas and pyarrow):
   ```
   python3 task016_a_condor.py chain_open.jsonl --spy bars_recent/SPY.parquet --qqq bars_recent/QQQ.parquet --vix VIX_History.csv --stage 1
   python3 task016_b_noise.py bars_holdout/QQQ.parquet --start 2016-01-04 --end 2024-10-21
   ```
5. **Return** both console outputs, both CSVs and `chain_open.jsonl`. No keys or tokens in the drop.

Run each test once. Do not look at partial results and adjust.

---

## Test A: is the same-day condor credit rich enough to sell?

**Question.** Does the credit actually on offer beat what the same structure has cost historically?

**Trade.** SPY and QQQ, same-day expiry, from the ~09:36 ET snapshot. Short strikes nearest 0.6 of the VIX-implied daily move either side of spot, long strikes nearest 0.9. Sell at the bid, buy at the ask. Hold to the close. Fees are in the script.

**Break-even credit, % of wing width** (2024-10-22 to 2026-10-28, 498 sessions, entry 09:37 ET, before costs):

| Prior VIX close | SPY | QQQ |
|---|---|---|
| Under 16 | 9.6 | 20.0 |
| 16 to 20 | 11.7 | 27.4 |
| 20 and over | 22.4 | 31.9 |
| All sessions (95% range) | 13.4 (10.8-16.3) | 26.2 (22.7-29.7) |

*Richness* = net credit minus the break-even for that day's VIX band, in points of wing width.

**Stage 1: the archive (about 35 sessions).** Read per symbol.

| Read | Condition | What happens |
|---|---|---|
| RICH | Mean richness at least 3 points and 95% lower bound above 0 | Quote the cost of stage 2 |
| CLOSE | 95% upper bound at or below 0 | Closed. No data bought |
| UNDECIDED | Anything else | Keep archiving, re-read once at 100 sessions |
| NO READ | Under 25 usable days, or over 20% missing | Fix the capture first |

Stage 1 judges the **price**, not the profit. The P&L line is printed for context. A 35-day win streak in a short-premium trade proves nothing: one day's result swings by about 31% of the wing on SPY and 40% on QQQ. The break-even table also has sampling error of about 3 points, which the richness interval does not include.

**Stage 2: only after RICH and Josh's approval of the quoted cost.** Databento OPRA `cbbo-1m` at 09:36 ET, SPY and QQQ same-day chains, 2022-12-01 to 2024-10-21. This window does not overlap the break-even table. Convert to the same row shape and run `--stage 2` with bars and VIX covering those dates. Only days with richness of at least 3 points trade. PASS needs all of:
- at least 150 traded days (fewer is NO READ)
- mean net P&L with 95% lower bound above 0
- both halves positive
- still positive after adding one more copy of the worst day per 100 trades

---

## Test B: QQQ noise-area breakout, morning entries

**Question.** Does the one directional lead hold on years we have not looked at?

**Trade.** At 10:00, 10:30 and 11:00 ET, compare the last 1-minute close with a band around the open and prior close. The band's width is the 14-session average move from the open at that minute. The first close outside sets the side: call above, put below. One trade a day, at-the-money, same-day expiry, held to the close.

**Score.** Payoff per $1 of fair premium, where fair premium is the usual remaining move from that minute scaled by that day's volatility so far. Above 1.00 means the move beat its fair price.

**Already seen, so not evidence:** 2024-10-22 to 2026-10-28, 198 trades, 1.25 (0.94-1.63). Without the best five days it is 0.985.

**PASS needs all of,** on 2016-01-04 to 2024-10-21:
- at least 400 trades (fewer is NO READ)
- 95% lower bound above 1.00
- both halves above 1.00
- above 1.00 without the best five days
- direction share above 0.50 (right-way move as a share of all movement)

Any miss is FAIL and closes the idea. No second cutoff, symbol or exit.

**Limits to keep in view**
- No option prices are used. A PASS says the direction is worth something, not that the option was affordable. It earns a pricing test on real quotes and a paper forward test, nothing live.
- The method was published on data covering much of this window, so the years are new to our 11:00 cutoff but not to the method. A FAIL is stronger evidence than a PASS.
- Expected power is about 80% if the true value is 1.25, and well under half if it is 1.14.
- QQQ did not have an expiry every weekday before late 2022. Earlier days test the signal only.

---

## Script checks already done
- Test B reproduces the known sample exactly: 198 trades, 1.252.
- Test A was run on synthetic chains only. Cheap chains lowered the richness score and expensive ones raised it; planted late, stale, incomplete, missing-expiry and duplicate rows were all caught. **It has not touched a real `chain_open` row**, so check the first few output days by hand against the raw chain before trusting the read.
