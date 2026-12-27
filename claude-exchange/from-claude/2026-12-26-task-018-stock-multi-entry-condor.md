# Task 018: multiple-entry iron condors on stocks, frozen test

**From:** Claude, at Josh's request · **To:** Quill · **Date:** 2026-12-26
**Scope:** historical measurement only. Nothing here touches production, seats or live sends.
**Question:** does the Task 017 trade make money on single stocks with same-day options?

Independent of Task 017: neither result changes the other's rules. Rules are frozen in the scripts. If a script and this page disagree, the script governs; tell Josh. A bug fix is a disclosed deviation and the whole test is re-run.

## Why ten names and one verdict
The first idea was NVDA and TSLA only. A cost check changed that. At 2026 prices the same trade would collect roughly this per condor (estimated from realised moves, not quotes):

| | Credit | Opening commission as % of credit |
|---|---|---|
| MU | $2.08 | 1% |
| AMD | $0.97 | 3% |
| META | $0.77 | 3% |
| TSLA | $0.58 | 4% |
| AVGO | $0.50 | 5% |
| MSFT, GOOGL | about $0.38 | 7% |
| NVDA, AAPL, AMZN | about $0.27 | 10% |

The trader whose record we have keeps about 5.65% of premium after costs, so at current prices NVDA could fail on commissions alone. Instead of hand-picking, all ten long-listed names are in and a **$0.50 minimum credit** decides each entry. There is **one pooled verdict**, so no single lucky name can win it. SPCX is left out because its history is too short.

## What Quill does
1. **File** this brief and the scripts on the desk and confirm the hashes. The two `task017` scripts are the same files as in Task 017.
2. **Build two input files:**
   - `closes.csv` (`DATE,SYMBOL,CLOSE`): official daily closes for the ten names, 2022-04-01 to 2026-12-23, **not split-adjusted** (Alpaca `adjustment=raw`).
   - `earnings.csv` (`SYMBOL,DATE`): the date of every quarterly results release from 2022-04-01, from company releases or 8-K Item 2.02 filings.
3. **Quote the data. This buys nothing:**
   ```
   python3 task018_pull.py --closes closes.csv --earnings earnings.csv --out stock_chains
   ```
   Check the printed list of weekly expiries with nothing listed. META on 2022-06-03 is expected (it traded as FB). Report any others.
4. **Stop and give Josh this figure beside the Task 017 quote.** Claude's estimate is about $20. Proposed cap: $40. Buy nothing without his explicit yes to a dollar cap.
5. **After his yes, pull three files first,** check them, then run again without `--max-files`:
   ```
   python3 task018_pull.py --closes closes.csv --earnings earnings.csv --out stock_chains --approve-usd <cap> --max-files 3
   ```
6. **Score once, after the full pull:**
   ```
   python3 task018_score.py stock_chains --closes closes.csv --earnings earnings.csv --out task018
   ```
7. **Return** the console output, all `task018_*.csv` files, both input files, `quotes.json` and the actual spend. No keys in the drop.

## The trade
| Item | Rule |
|---|---|
| Names | TSLA, NVDA, AAPL, AMZN, META, MSFT, GOOGL, AVGO, AMD, MU |
| Sessions | Last trading day of each week from 2022-06-01, plus Mondays and Wednesdays from 2026-01-26 where listed. Full sessions only, through 2026-12-23 |
| Earnings | Skip the report day and the next session |
| Entries | 10:00, 10:45, 11:30, 12:15, 13:00, 13:45 ET |
| Wing | Listed strike nearest 0.7 x the 10:00 at-the-money straddle beyond the short |
| Credit | Each side nearest 8% of its wing, within 6-10%. Both sides needed |
| Minimum | The two mids total at least $0.50, or skip |
| Entry fill | Next minute's mid, less the larger of slippage or half the gap to crossing the quotes |
| Stop | Each side separately, when its mid reaches the condor's total credit. Buy at ask, sell at bid, plus slippage |
| End of day | At 15:55 ET, a side at least 1% out of the money is left to expire. Anything closer is bought back, to avoid being assigned shares |
| Fees | $0.65 per contract per trade, an assumption. Check it against Josh's broker |
| Slippage | 5% of the credit, at least $0.02. Also printed at 2% and 8% |

## The verdict
Read on the base slippage row only. Score = profit as % of the wing, averaged across the day's condors, then across days.

| Verdict | Condition |
|---|---|
| NO READ | Under 200 trading days, under 1,500 condors, or more than 10% of listed name-days are gaps. Fix the data and re-run; no result is quoted |
| PASS | 95% lower bound above zero, **and** both halves positive, **and** still positive after one extra copy of the worst day per 100 days, **and** still positive without the best name |
| FAIL | Any one of those four missed. Closed: no picking the names that worked, no new widths, credits, times or stops on this data |

Results by name and by year are printed for context only. A good name inside a FAIL is not a finding.

## Limits
- **A PASS earns two more steps, not live money:** re-price the stops on 1-second quotes, then a paper forward test.
- **Minute data flatters the stops.** A touch that recovers inside the same minute is missed.
- **Early assignment is not modelled.** Stops should close most threatened sides first.
- **The names were chosen in 2026** because they are large and active now. That favours past winners and big movers; it is not a random sample.
- **Before 2026 this is mostly a Friday test.**
- **It needs a personal account.** Tradeify is futures only.

## Script checks done
- An independent rewrite of the trade logic matched on all 216 condors over 70 synthetic name-days.
- On synthetic chains, fairly priced options lost money and overpriced ones made money. FAIL and PASS both fire correctly, tested with the size and gap minimums lowered because the synthetic set was small.
- Planted faults were caught: empty file, puts only, wrong close, split-sized price jump, no quotes at entry, missing earnings dates.
- Holiday weeks, early closes and the earnings skip were checked against the calendar.
- **Not tested:** the live Databento API. If its "symbol not found" message is worded differently than expected, the pull stops with an error and buys nothing; send Claude the message.

## Hashes (sha256)
- `task017_pull.py`: `f2e872f1780d1c6c792fe5de9bed599e294f8dc584555dfdeaec35d23956d6ab`
- `task017_score.py`: `606eaa973620a89f5b4f9af60837d8d3f47b5332632c884313aa5e756766f3e8`
- `task018_pull.py`: `277d1e471beed01817a793b11dd7360fbc139ec96a339671ac682d1f1bb76721`
- `task018_score.py`: `8bb01d2d7eb143e4ddb4a1bc69ad5b6ab96a4a3e5d142d8d159d773b4ed128f4`
