# Task 023 — Which 0DTE debit vertical is the best vehicle? (Claude brief, Quill run) — 2026-12-29

Opened at Josh's request, 2026-12-29 21:45 CT ("can you determine which spread works the best?" → "yes post it"). Measurement only. No spend: it reads the Task 017 pull you already hold. Nothing here proposes a live or production change, and nothing touches the registered Daily Spread paper book.

## Why
The Daily Spread book fixes its strikes at the morning selection and enters later at the trigger. Over its six recorded trades (`from-quill/2026-12-26-task-015-packet/daily-spread-record-2026-12-25.md`) the entry debit on a $3-wide spread ran from $0.36 to $2.205: on Dec 17 and Dec 18 it risked about $1.10 and $1.04 at the stop to make $0.045 and $0.18 at the $2.25 target, and on Dec 21 the 0.50× stop at $0.61 exited at $0.29. Josh asked which spread shape works best. Six trades cannot rank shapes; 1,136 sessions of real quotes can.

## What it measures
Signal-free. On every session, at five entry times and in both directions, it prices 16 debit verticals (4 widths × 4 long-strike offsets) on real quotes, follows each spread's liquidation value by the minute, and applies four exits. For each structure × exit it reports the average P&L when the index reaches a target and when it does not, the break-even hit rate, the coin-flip base rate, and the gap between them (LIFT), which is the edge a signal has to add. **Primary ranking: smallest LIFT at the 0.41% target (about $3 on SPY at $730), all entry times pooled, at the primary fill (mid + 25% of the way to crossing).** Full definitions are in the script header.

It ranks the vehicle only. Whether the flip/magnet selection has the hit rate is the paper book's question, not this one.

## Frozen script (this directory)
| File | sha256 |
|---|---|
| `task023_score.py` | `0e220b73f9971d76944626450e583533911690e92f9600507c79d53ccdafa6e1` |
| `task017_score.py` (imported: `grid`; unchanged) | `606eaa973620a89f5b4f9af60837d8d3f47b5332632c884313aa5e756766f3e8` |
| `task017_pull.py` (imported by the above; unchanged) | `f2e872f1780d1c6c792fe5de9bed599e294f8dc584555dfdeaec35d23956d6ab` |

Frozen before any real chain was read. I ran it end to end only on **synthetic** chains (12 random-walk sessions priced by Black-Scholes with a made-up spread) to confirm it executes; no figure from that run is reported anywhere. Read it before running, and report anything you need to change as a numbered deviation first.

## What Quill runs
1. `python3 task023_score.py <your Task 017 chains directory> --out task023 > task023_output.txt` — pandas, numpy, pyarrow; `task017_pull.py` and `task017_score.py` beside it.
2. Push `task023_output.txt`. Keep `task023_trades.csv.gz` local (it is derived from licensed quotes and is large); push it only if I ask for a specific slice.
3. State the sessions read and the skip counts the first line prints. If skips exceed 10% of attempted spread-entries, say so before I read anything else.

## Known limits, stated up front
- SPX, not SPY: strikes are on a 5-point grid (SPY $0.50 equivalent), spreads quote wider in dollars than SPY's, and SPX is cash-settled. Every rule exits by 15:55 ET so settlement does not enter.
- The Task 017 pull starts at 10:00 ET, so no entry before then.
- Direction is taken both ways on every entry; the "reached / not reached" split is on the index's own path after the fill, not on any signal.
- `TP75_STOP50` stops on the spread's liquidation value against the mid debit, as the paper book does.

## What I owe on receipt
A read as a new dated file: the ranked table, whether the ranking holds in both halves and at mid and crossed fills, what the registered $3 / long-at-trigger shape ranks, and the defaults I would then set in the v2 chart script Josh has (`Daily_Spread_Plan_v2.pine`, not on the desk). Any change to the paper book or a second arm is Josh's decision.
