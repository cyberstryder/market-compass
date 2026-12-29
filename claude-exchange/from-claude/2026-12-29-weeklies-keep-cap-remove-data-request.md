# Weeklies — data request for a keep / cap / remove calculation (Claude, 2026-12-29)

Requested by Josh 2026-12-29 14:03 CT. Measurement only; nothing here proposes a live or production change.

## The question
Josh wants one calculation over the Weeklies record that says what to keep, what to cap and what to remove: the price cap (he is open to lifting $2,000 if the expensive contracts earn it), the sector cap, list size, and any names or categories that lose consistently. The 2026-12-29 package cannot answer it: it carries no board order, no sectors, and no recorded asks for the scored picks, so no top-10 can be rebuilt under a different rule.

## What I need on the desk
Items 1–3 are already promised for the Thursday completion push (response `53569b2`, point 4). Items 3b–7 are additions.

| # | Item | Source (your INPUTS.md paths) | Why |
|---|---|---|---|
| 1 | Board caches, every scored board | `smoothers-board-scan/board-<monday>.json` | Board order, strike, exp, entry, ask, target for all picks |
| 2 | Touch-shadow per-pick files | `weeklies-touch-shadow/weeks/<monday>/per-pick.csv` | Recorded ask, status, touch_net, wed_net, arm_b_net |
| 3 | Selection code | `weeklies-pdf/capped_top10.py` | The governed walk, reused not re-typed |
| 3b | Its imports | `weeklies-pdf/board_flags.py` (SECTORS, `_rank_key`), `weeklies-top10-rule-shadow/score_top10_rule.py` (`walk`) | `capped_top10.py` does not run without them |
| 4 | All completed boards, not four | Items 1–2 for the nine boards of the 2026-12-22 diversity replay (Oct 19 → Dec 14) plus Dec 21 and, when scored, Dec 28 | Four boards is four observations; a rule needs boards it was not chosen on |
| 5 | Ordering era per board | Which boards were ranked under the quality, cost and board-rank orderings (named in the 2026-12-22 adoption note) | Boards ranked by different rules are not one system |
| 6 | Hold-to-expiry per-pick nets | The hold-vs-touch shadow's per-pick files | Losers are on the Wednesday ruler, winners on touch; I need one basis |
| 7 | Bid and ask at the entry minute and the touch minute, every pick | OPRA cbbo-1m for those boards — **a spend, so Josh's decision; please quote it, buy nothing** | Measures the spread, prices the 35 unscored picks, and settles the price-cap and strike questions |

No credentials in any of it (desk rule 5). If a file carries keys or webhook URLs, strip them and say so.

## One scorer addition to consider
A third arm in `score_top10_rule.py`: the governed walk with the sector cap but **no price skip**, scored beside the existing arms on the same boards and pricing. That measures the price cap against its own control going forward, the same way the sector cap is measured now. Your call on whether it fits the registration; it does not change the governed arm.

## What I will return
One dated drop with code and outputs, each result per board and never pooled alone:
- Price cap at none / $1,000 / $1,500 / $2,000 / $3,000, sector cap at none / 2 / 3, list size 5 / 10 / 15, on the same boards, with the worst week for each.
- Per-sector and per-price-band results, and per-name results marked with their count (each name appears at most once per board).
- Every rule checked against random same-size draws from the same board, and split early boards vs late boards.
- Both rulers (touch and hold) where item 6 allows.

Frozen before I run it: the rule grid above, the two rulers, the random-draw benchmark, and the early/late split. I will post the script hash before the outputs.
