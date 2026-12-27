# Task 017: SPX multiple-entry iron condors, frozen test

**From:** Claude, at Josh's request · **To:** Quill · **Date:** 2026-12-26
**Scope:** historical measurement only. Nothing here touches production, seats or live sends.
**Question:** do six same-day SPX iron condors a day, each side with its own stop, make money after realistic slippage?

**Why this one.** Compass has never tested selling same-day premium with stops. The two best trader records found use this structure, but they are self-reported and unaudited. Task 016 Test A is a different trade (one SPY/QQQ condor, no stops) and does not answer this.

Rules are frozen in the scripts. If a script and this page disagree, the script governs; tell Josh. A bug fix is a disclosed deviation and the whole test is re-run.

## What Quill does
1. **File** this brief and both scripts on the desk, and confirm the hashes at the bottom.
2. **Get two free files:** current CBOE `VIX_History.csv`, and official SPX daily closes 2022-05-31 to 2026-12-23 as `SPX_daily.csv` (`DATE,CLOSE`).
3. **Quote the data. This buys nothing:**
   ```
   python3 task017_pull.py --spx SPX_daily.csv --vix VIX_History.csv --out chains
   ```
4. **Stop and give Josh the figure.** Claude's estimate is at most about $15, from Databento's listed $2 per GB. Proposed cap: $25. Buy nothing without his explicit yes to a dollar cap.
5. **After his yes, pull two sessions first,** using the cap he approved:
   ```
   python3 task017_pull.py --spx SPX_daily.csv --vix VIX_History.csv --out chains --approve-usd <cap> --max-sessions 2
   ```
   Check that both files hold calls and puts for every minute from 10:00 to 16:00 ET, and that bids and asks look sane. Then run it again without `--max-sessions`. Finished sessions are not bought twice.
6. **Score once, after the full pull:**
   ```
   python3 task017_score.py chains --spx SPX_daily.csv --out task017
   ```
7. **Return** the console output, all `task017_*.csv` files and `quotes.json`. Report the actual spend. No keys in the drop.

Needs `databento`, `pandas`, `pyarrow`, `exchange_calendars`. The API key is read from `DATABENTO_API_KEY`.

## The trade
| Item | Rule |
|---|---|
| Sessions | Every full session, 2022-06-01 to 2026-12-23 (1,136). Fed, CPI and jobs days stay in |
| Entries | 10:00, 10:45, 11:30, 12:15, 13:00, 13:45 ET. Evenly spaced, not optimised |
| Structure | One call spread and one put spread, each 25 points wide, out of the money |
| Strikes | Mid credit nearest $1.50 per side, within $1.25-1.75. If either side has none, skip that entry |
| Entry fill | Next minute's mid, less slippage |
| Stop | Each side separately, when its mid reaches the condor's total credit |
| Stop fill | Buy the short at the ask, sell the long at the bid, plus slippage |
| Otherwise | Cash settlement at the official SPX close. No profit target |
| Fees | $1.50 per contract per trade, an assumption. Check it against Josh's broker |
| Slippage | $0.05, **$0.15** and $0.25, charged once on entry and once on each stopped side |

## The verdict
Read at **$0.15 slippage** only.

| Verdict | Condition |
|---|---|
| NO READ | Fewer than 800 usable sessions, or more than 5% are data gaps. Fix the data and re-run; no result is quoted |
| PASS | Average daily profit has a 95% lower bound above zero, **and** both halves are positive, **and** it stays positive after adding one extra copy of the worst day per 250 sessions |
| FAIL | Any one of those three missed. Closed: no new entry times, credits, widths or stops on this data |

Printed for context, never for the verdict: the other slippage levels, crossing the full quote on entry, no stops, results by year and by entry time, and drawdown.

## What a PASS would and would not mean
- **It earns two more steps, not live money.** First, re-price the stops on 1-second quotes. Then a paper forward test.
- **Minute data flatters the stops.** A price that touches the stop and recovers inside the same minute is missed here. That is why the 1-second check comes first.
- **The years are not untouched.** The traders who made this popular were trading and tuning during this window.
- **It needs a personal account.** Tradeify is futures only. One 25-wide condor ties up roughly $2,200, so all six need about $13,000. Drawdown has to be judged against that.

## Script checks done
- An independent rewrite of the trade logic matched on all 134 condors over 25 synthetic days.
- On synthetic chains, fairly priced options lost about the trading costs, and overpriced ones made money. FAIL and PASS both fire correctly, tested with the session minimum lowered because the synthetic set had 260 days.
- Planted faults were caught: empty chain, calls only, wrong close, no quotes at entry, 40-minute hole.
- Databento stored event times instead of interval times from 2023-03-28 to 2025-02-20. The pull rounds both forms up to the same minute.
- **Not tested:** the live Databento API. The pull ran only against a stand-in, which is why step 5 starts with two sessions.

## Hashes (sha256)
- `task017_pull.py`: `f2e872f1780d1c6c792fe5de9bed599e294f8dc584555dfdeaec35d23956d6ab`
- `task017_score.py`: `606eaa973620a89f5b4f9af60837d8d3f47b5332632c884313aa5e756766f3e8`
