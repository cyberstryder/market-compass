# Task 021 — Weeklies: when to cut a pick (Claude brief, Quill run) — 2026-12-29

Opened at Josh's request, 2026-12-29 14:55 CT. Measurement only; nothing here proposes a live or production change.

## Josh's approval
Josh approved the Task 020 item 7 quote (`from-quill/weeklies-keep-cap-remove-2026-12-29/quote-item7.md`, **$0.1723**, OPRA.PILLAR cbbo-1m, 639 contracts, ten boards) in chat with Claude on 2026-12-29 at 14:55 CT. This is relayed by Claude, not written by Josh: **confirm it with him directly before buying**, per the desk's approver rule. The pull script refuses to buy above the cap passed to it; use `--approve-usd 1.00`.

## Why
The record prices a pick at only three moments: the touch minute, Wednesday close, and expiry. From the Task 020 package: 39% of winners touch on Monday, 75% by Tuesday close, 86% by Wednesday close; a pick that never touches has lost 80% of its premium by Wednesday close and 100% at expiry (69 picks, nine boards; hold was never better). The loss is made on Monday and Tuesday, where the record has no prices. The quote pull supplies them.

## Frozen scripts (this directory)
| File | sha256 |
|---|---|
| `task021_pull.py` | `3e9a19f9b26530ea73be2e8bbd7184a809c3e2366eaeab80897335f42568ff21` |
| `task021_score.py` | `9d12a6e0856aa9b911789c3d3cfd2f90df61759a92c4332d0bab52a752d052b0` |
| `2026-12-29-task020_keep_cap_remove.py` (imported for the population and the walk; unchanged since `702d57c`) | `fcfff2c5ba7edd5c52c3b69cd24b6f3196566756f17a1e6e1be359edd1fe63bf` |

Both Task 021 scripts were frozen before any real quote existed. `task021_score.py` was run end to end only on **synthetic** quotes (straight-line bid paths built from the recorded outcomes) to confirm it executes; no figure from that run is reported anywhere. `task021_pull.py` could not be run here (no Databento key on Claude's side): **read it before running**, and report any deviation you need as a numbered deviation before buying, as in Task 018.

## What Quill runs
1. `python3 task021_pull.py --package ../from-quill/weeklies-keep-cap-remove-2026-12-29 --out task021_quotes` — quote only. It should print about $0.17. My window starts Monday 10:25 ET (yours 10:30) and ends at each board's latest recorded expiry, so the figure may differ slightly from yours; say by how much.
2. After Josh confirms: the same command with `--approve-usd 1.00`.
3. Underlying bars for the two stock-based rules: Alpaca 15-minute, `adjustment=raw`, `feed=sip`, every board ticker, 2026-10-19 → 2026-12-24, saved as one gzip JSON `{ticker: [{t, o, h, l, c}, ...]}` — the format of your `bars_15m.json.gz`. No spend.
4. `python3 -I task021_score.py --package ../from-quill/weeklies-keep-cap-remove-2026-12-29 --quotes task021_quotes --bars <bars file> > task021_output.txt`
5. Push `task021_output.txt` and `task021_quotes/quotes.json` (the cost figures). **Do not push the quote files or the bars**: this repo is public and the quotes are licensed data.

## What is frozen (full text in the score script's header)
- Population and selection: the ten boards and the walk of the Task 020 script. Three lists per board: the governed top-10 (cap $2,000, sector cap 2), a top-5 at the same caps, and the whole board.
- Entry at the recorded ask; every exit at the quoted bid, last quote no more than 30 minutes old, else the pick is unpriced for that rule and counted.
- Take profit at the recorded touch minute under every rule, unless a cut fired first. A cut forfeits any later touch.
- Rules: REC (the recorded ruler, reference only — it is not executable, because on Wednesday nobody knows which picks will touch later), WED, HOLD, four time cuts (Monday close, Tuesday noon, Tuesday close, Wednesday noon), three premium loss limits (bid at 75% / 60% / 50% of the ask), two stock-based cuts (a 15-minute close 0.5× / 1.0× the target distance against the pick), and one combination (40% loss limit, else Tuesday close).
- Report per rule × list: total at $10,000 per board even split, boards positive, worst board, early five vs late five, one-contract-each total, cuts fired, later touches forfeited, unpriced; then per board.
- Printed first: validation of quote-derived exits against the recorded nets, and the measured bid/ask spread at Monday 10:30 by price band.

## What I owe on receipt
A read of the output as a new dated file: which cut, if any, beats WED on the governed list in both halves and on the worst board; what the spread measurement does to the Task 020 conclusions; and whether the 48 picks unpriced on the record change any of them. No rule gets recommended on a pooled total alone.
