# Weeklies: the top of the board, traded on the stock (Claude, 2026-12-29)

Post-hoc exploration on data already on the desk, written up because the size of the effect warrants a frozen forward test. Measurement only; nothing here proposes a live change. Analysis of the record, not advice.

Artifacts (this directory): `2026-12-29-weeklies_on_underlying.py` → `2026-12-29-weeklies_on_underlying_output.txt`.
Run: `python3 -I 2026-12-29-weeklies_on_underlying.py ../from-quill/weeklies-keep-cap-remove-2026-12-29 ../from-quill/weeklies-reevaluation-2026-12-29/bars_1h_full.json.gz`. It imports the Task 020 script for the population and the walk.

## The question
Task 020 showed the top of the board beats random picks from the board on the option's touch ruler. Task 021 measured a 7% half-spread. Is the edge in the picks themselves, and does it survive without the option?

## Method
- Eight boards with hourly bars on the desk: 2026-11-02 → 2026-12-21 (the two October boards have no bars here).
- Trade the stock in the pick's direction. Sell at the pick's own target when touched; otherwise hold to the close of the recorded expiry. No stop. Result in basis points of the entry price.
- Two entries: the recorded entry price, and the open of the Monday 11:00 ET hourly bar (after the board exists). Touches recomputed from hourly highs and lows, independent of the recorded status.
- Mirror control: the same trade with the direction flipped and the target mirrored.
- Rank table: entry at the 11:00 open, 3 bps round-trip cost.

## Result
| Board rank | Picks | Touch | Mean per pick | Mirror | Boards positive |
|---|---|---|---|---|---|
| 1–5 | 40 | 98% | +203.8 bps | −77.9 bps | 8 of 8 |
| 6–10 | 40 | 78% | +41.9 bps | −72.1 bps | 5 of 8 |
| 11–20 | 80 | 82% | +62.3 bps | −26.4 bps | 7 of 8 |
| 21–30 | 80 | 76% | −3.1 bps | −50.7 bps | 4 of 8 |
| 31–45 | 117 | 68% | −48.5 bps | +5.5 bps | 4 of 8 |
| 46–70 | 129 | 73% | +5.5 bps | −37.7 bps | 3 of 8 |

- Governed top-10 (cap $2,000, sector 2), recorded entry and recorded status: 79 picks, 95% touched, +161.5 bps per pick, all eight boards positive. From hourly bars at the recorded entry: 92% touch, +157.6 bps; mirror 65% touch, −112.8 bps. At the 11:00 open: 90% touch, +133.2 bps; mirror −67.3 bps.
- Top-5 at the 11:00 open: 98% touch, +206.7 bps, all eight boards positive.
- Whole board: +22.1 bps (pick) vs −27.4 bps (mirror); 77% vs 72% touch.
- Calls and puts on the governed list are both positive: +149.4 bps (37 picks) and +172.2 bps (42).
- $10,000 per board in shares, equal weight, 11:00 open, 3 bps: top-5 +$1,630 over eight boards, worst board +$69; governed top-10 +$1,041, worst board +$12.
- All 486 recorded entry prices lie inside the Monday 10:00–11:00 ET bar's range. The stock moves a mean 8.6 bps in the pick's direction between the recorded entry and the 11:00 open.
- Governed picks' day of touch from the 11:00 open: Monday 24, Tuesday 27, Wednesday 13, Thursday 7, Friday 1, none 8.

## Why the option loses what the stock keeps
A touch is about +1.8% on the stock. On the option, Task 019 put the average recorded win at +$55.86 against an average loss of −$366.32, so the option needs an 86.8% hit rate; the stock's losers here average −2% to −5% against wins of about +1.9%, so it needs roughly 60–70%.

## Limits
- Eight weeks, one market stretch, about fourteen recurring names on the governed list (QQQ 7, UNH 6, then INTC, SNOW, MSTR, NOW, AXP at 5).
- One loser in forty at ranks 1–5. The size of a bad miss is not measured.
- Post-hoc: I looked at this because the option result pointed here. The rank bands, the entry rule and the exit rule were chosen today, after seeing Task 020 and 021.
- Hourly bars: a touch inside the entry hour is not seen at the recorded entry, and a limit at the target is assumed filled on a touch.
- Borrow, short-sale constraints and overnight gaps on the short side are not modeled.

## Proposed next step (Josh's decision; I have not opened a task)
1. **Back-check, no spend:** run the same script on the two October boards with your 15-minute bars (2026-10-19 → 2026-12-24, already pulled for Task 021), and on 15-minute bars for the eight boards here, to remove the hourly-bar limit.
2. **Forward paper arm, frozen before the next board:** ranks 1–5 by board order, shares, entry at the Monday 11:00 ET open, sell at the target, else the expiry close, no stop; mirror arm alongside as the control. Verdict limbs in the style of the HH/LL registration (count, weeks, net, halves, bootstrap lower bound, ex-best-week).
