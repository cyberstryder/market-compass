# Scanner winners vs losers — the cause study

**Mon 2026-12-14 · Read-only measurement. No changes made or recommended.**

Josh's question: before deciding anything about narrowing the scanner, determine the *reason* winners won and losers lost. This study takes every scored stock setup the intraday scanner produced over the last seven trading sessions (Dec 4–14) and separates what was knowable at the moment of entry from what only showed up afterward.

## The plain-English answer

**Most losers lost because the move never started.** Two of every three losing setups (64.5%) never traded even a quarter of the way toward their target before hitting the stop — the median loser never went in its favour *at all*. The pick failed, not the exit. One in four losers (25.6%) did run halfway or more toward the target and then reversed into the stop; that is the only group where exit handling is even part of the story.

**Most winners won because the market drifted their way after entry — and because they survived long enough to collect it.** Winners typically went *underwater first*: 57% of them dipped at least half their risk before paying, and the typical winner lived about 16 minutes against a loser's 5. The single strongest separator in the whole study is the market tide — which way SPY drifted while the trade was open. It is also the one thing nobody can know at entry.

**Nothing the scanner itself looked at separated winners from losers.** Relative volume, which side of VWAP price was on, whether the 15-minute bias agreed, how many rules matched, what kind of level triggered it, how wide the stop was — over seven days, winners and losers are statistically indistinguishable on every one of the scanner's own entry readings. The two effects that looked strong on Dec 14 alone (repeat fires, against-bias fires) shrank to noise across the full week.

And the sobering frame around all of it: **every bucket measured — including the best one — averaged zero or worse.** The average winner made +0.92 points and the average loser lost −0.54, so at that payoff shape the scanner needed roughly a 37% win rate to break even. It got 22.1%.

## Population

| Session | Stock triggers | Scored setups | Win/Loss analysed | Win rate | Total (pts) |
|---|---|---|---|---|---|
| Thu 2026-12-04 | 1,483 | 584 | 583 | 22.0% | −105.23 |
| Mon 2026-12-07 | 1,146 | 537 | 533 | 23.6% | −91.27 |
| Tue 2026-12-08 | 2,037 | 1,424 | 1,421 | 19.5% | −327.95 |
| Wed 2026-12-09 | 1,718 | 998 | 997 | 22.5% | −238.19 |
| Thu 2026-12-10 | 1,882 | 942 | 940 | 24.9% | −232.52 |
| Fri 2026-12-11 | 229 | 62 | 62 | 14.5% | −19.28 |
| Mon 2026-12-14 | 907 | 324 | 322 | 23.0% | −50.10 |
| **Total** | **9,402** | **4,871** | **4,858** | **22.1%** | **−1,064.54** |

Plus 13 breakeven outcomes, excluded from the win/loss analysis. Notes on coverage:

- **Scored = the setup received a recorded outcome.** Only about half of all triggers (52%) did; the rest were invalidated or expired without one. Everything below describes scored setups. If unscored setups behave differently, they are not in this picture.
- **Fri Dec 11 was a thin day** — the scanner itself fired only 229 stock triggers (vs 900–2,000 on the other days). It is included and flagged, not dropped.
- P&L is underlying points on the book's recorded outcome basis (sampled quotes, one adverse tick, 2R target / 1R stop geometry) — a measurement ruler, not account P&L.

## 1. Path decomposition — did the pick fail, or the exit?

| Class | n | Share | Mean pnl (pts) | Share of all loss points |
|---|---|---|---|---|
| Losers that **never moved** (best excursion < +0.25R) | 2,443 | 64.5% of losses | −0.487 | 58.1% |
| Losers that **ran then reversed** (excursion ≥ +0.5R, still lost) | 969 | 25.6% of losses | −0.644 | 30.4% |
| Other losers (excursion +0.25R to +0.5R) | 374 | 9.9% of losses | −0.629 | 11.5% |
| Winners, **clean** (worst dip > −0.5R) | 462 | 43.1% of wins | +1.073 | — |
| Winners, **deep-dip** (worst dip ≤ −0.5R first) | 610 | 56.9% of wins | +0.803 | — |

Supporting facts:

- Median loser MFE: **0.00R** — half of all losers never traded in favour by any amount.
- Median winner MAE: **−0.56R** — the typical winner was first more than halfway to its stop.
- 96.8% of losers exited at the stop; 93.2% of winners exited at the target. The bracket did what it says; outcomes were decided by which barrier price reached first.
- Median time alive: losers **296 s**, winners **976 s**.

**Reading:** roughly three-quarters of the loss points come from setups that never gave the exit anything to work with (never-moved plus the in-between group). The ran-then-reversed quarter is real money (30.4% of loss points, and the worst average loss), but even a perfect exit on every one of them could not have touched the never-moved majority.

## 2. The tide — how much of the outcome was the market?

Tide = SPY's % move from the setup's signal to its exit, signed so positive means SPY moved *in the setup's direction*. Computable for 100% of the 4,858 win/loss setups (all seven days had a usable SPY series).

| Tide over the trade's life | n | Win rate | Mean pnl (pts) |
|---|---|---|---|
| Adverse (SPY moved against, > 0.05%) | 678 | 15.5% | −0.380 |
| Flat (within ±0.05%) | 2,745 | 12.8% | −0.294 |
| Favourable (SPY moved with it, > 0.05%) | 1,435 | 43.0% | −0.001 |

- 57.6% of winners had a favourable tide; only 21.6% of losers did. Mean aligned tide: winners +0.146%, losers +0.017%.
- **Flat is the worst place to be, not adverse.** In a flat tape only 12.8% won — with a 2R target and a 1R stop, a trade that goes nowhere bleeds to the stop. Adverse-tide trades won slightly more often but lost bigger when they lost.
- **Duration check (is this just "winners live longer, so they accumulate more drift"?).** No — the separation survives on a fixed window. Using only SPY's move in the *first 10 minutes after the signal* for every setup, regardless of when it exited: adverse 12.6% win rate / −0.382 mean, flat 18.7% / −0.208, favourable 31.3% / −0.141. Among trades that lived under 10 minutes, the life-tide split is even starker (6.1% / 8.5% / 27.4%).
- **How much does the tide explain?** It is the strongest sorter in the study — win rate roughly triples from the flat/adverse buckets to the favourable one. But it does not create profit: even with the tide behind them, trades averaged −0.001 points, and 818 setups *lost* with a favourable tide, losing more per trade (−0.796) than losers in any other bucket. The tide decided who won far more than it decided whether the day made money.

## 3. Entry features — what was knowable at the moment of firing

Every bucket: n, win rate, mean pnl (points). Overall baseline: 22.1% / −0.219.

| Feature | Buckets (win rate / mean pnl) |
|---|---|
| Rule | trend_pullback n=2,714: 21.9% / −0.208 · level_breakdown n=822: 21.5% / −0.211 · session_sweep_reclaim n=707: 22.2% / −0.263 · volume_breakout n=593: 23.3% / −0.231 · exposure_level_break n=22: 27.3% / −0.132 |
| Side | **Long n=1,957: 18.8% / −0.255** · Short n=2,901: 24.3% / −0.195 |
| Hour (CT) | 08:30–09:59 n=865: 24.4% / −0.210 · 10:00–11:59 n=1,320: 23.3% / **−0.157** · 12:00–12:59 n=736: 20.4% / −0.184 · 13:00–close n=1,937: 20.8% / **−0.279** |
| Fire index (per day, name+rule) | 1st n=1,302: 22.6% / −0.196 · 2nd n=1,075: 23.5% / −0.213 · 3rd+ n=2,481: 21.2% / −0.234 |
| 15-min bias vs side | With bias n=3,698: 22.0% / −0.220 · Against bias n=1,160: 22.3% / −0.216 (bias was never flat or missing in this population) |
| Price vs VWAP | Right side n=4,360: 22.0% / −0.216 · Wrong side n=498: 22.9% / −0.242 |
| Relative volume (terciles, cuts 0.93 / 1.57) | Low: 22.3% / −0.211 · Mid: 21.1% / −0.243 · High: 22.8% / −0.203 (medians identical: winners 1.256, losers 1.256) |
| Stop distance (% of price) | <0.10% n=815: 21.6% / −0.112 · 0.10–0.20%: 22.3% / −0.232 · 0.20–0.35%: 22.7% / −0.290 · >0.35%: 21.5% / −0.207 (medians identical: 0.199% both) |
| Matched rules | 1 rule n=3,845: 22.0% / −0.218 · 2+ rules n=1,013: 22.2% / −0.223 |
| Evidence level type | Overnight/prior level n=707: 22.2% / −0.263 · Intraday swing only n=1,726: 21.8% / −0.214 · Other/none n=2,425: 22.2% / −0.210 — **see note below** |
| Move from session open, in trade direction | <−0.5%: 21.6% / −0.219 · −0.5–0%: 24.4% / −0.163 · 0 to +0.5%: 24.2% / −0.162 · +0.5–+1%: 20.4% / −0.243 · **>+1% n=1,780: 20.7% / −0.265** (proxy — see method notes) |
| Signal price within prior day's range | Below range n=1,704: 23.5% / −0.250 · 0–0.25: 23.4% / −0.155 · 0.25–0.50: 21.9% / **−0.136** · 0.50–0.75: 21.7% / −0.203 · 0.75–1.0: 21.6% / −0.236 · **Above range n=667: 17.5% / −0.298** |
| Opening range complete at fire | Complete n=4,672: 22.0% / −0.210 · Not complete n=186: 24.2% / −0.450 (small n, mixed) |

Notes:

- **Level type carries no information of its own.** It is the rule wearing another name: every session_sweep_reclaim setup (707/707) referenced an overnight or prior-day level, and every level_breakdown setup referenced intraday swings only. Its bucket numbers are the rules' numbers restated.
- **The Dec 14 single-day reads did not hold.** On Dec 14, first fires looked far better than re-fires (30% vs 19% win rate) and against-bias fires far worse (16% vs 24%). Across seven days: fire index runs 22.6% / 23.5% / 21.2% with a mild mean-pnl gradient (−0.196 → −0.234), and against-bias fires are indistinguishable from with-bias fires (22.3% vs 22.0%). Both were one-day patterns.
- **What did separate, weakly but consistently:** side (shorts beat longs by 5.5 points of win rate, and longs were worse in four of five rules); entries *not yet extended* (inside the prior day's range and less than +0.5% already moved in the trade's direction from the open did least badly; entries above the prior range or already >+1% extended did worst); and time of day (the 13:00–close bucket has the worst mean pnl and the largest total, −540.42 points on 1,937 setups).

## 4. Interactions (cells with n ≥ 30)

| Cell | n | Win rate | Mean pnl |
|---|---|---|---|
| trend_pullback × short | 1,778 | 24.4% | −0.189 |
| trend_pullback × long | 936 | **17.2%** | −0.246 |
| volume_breakout × short | 386 | 25.1% | −0.182 |
| volume_breakout × long | 207 | 19.8% | **−0.323** |
| level_breakdown × short | 445 | 22.5% | −0.184 |
| level_breakdown × long | 377 | 20.4% | −0.243 |
| session_sweep_reclaim × short | 281 | 25.6% | −0.275 |
| session_sweep_reclaim × long | 426 | 20.0% | −0.254 |

Fire index × bias agreement: all six cells sit between 20.7% and 24.2% win rate and −0.190 / −0.235 mean pnl — no compounding of the two Dec-14 effects, because neither effect survives on its own across the week.

## 5. Synthesis — the reasons, ranked

**Why winners won**

1. **The market moved their way after entry** — ONLY-AFTER. 57.6% of winners had SPY drifting in their direction over the trade's life (vs 21.6% of losers); the drift in just the first 10 minutes after the signal already sorts win rate 12.6% → 31.3%.
2. **They outlived the early dip** — ONLY-AFTER. 56.9% of winners first went at least 0.5R underwater; the typical winner was alive ~16 minutes vs a loser's ~5. Winning looked less like a good entry and more like a position that hadn't been stopped yet when the drift arrived.
3. **They were a bit more often the "unextended short" shape** — KNOWABLE-AT-ENTRY (weak). Shorts over longs, mid-morning over late-day, entries inside the prior range and not already >+0.5% run in the trade's direction. Each tilt is worth a few points of win rate, none is decisive.

**Why losers lost**

1. **The move never started** — ONLY-AFTER (path). 64.5% of losers never reached +0.25R in favour; the median loser never went in favour at all; 58.1% of all loss points sit here. The entry simply did not precede a move.
2. **No drift to ride** — ONLY-AFTER. In a flat SPY tape the win rate was 12.8%: with a 2R target and a 1R stop, a setup in a motionless market is a coin weighted toward the stop.
3. **A quarter of them had it and gave it back** — ONLY-AFTER (path). 25.6% of losers ran ≥ +0.5R and still lost, the worst average loss (−0.644) and 30.4% of loss points. This is the only loss class where the exit side of the bracket is implicated at all — and the target sat at 2R, four times further than the +0.5R they reached.
4. **The extended-long shape** — KNOWABLE-AT-ENTRY (weak). Longs overall (18.8% wins), trend_pullback longs in particular (17.2%, n=936), entries above the prior day's range (17.5%), and entries already >+1% extended in the trade's direction (20.7%, worst mean pnl of the location buckets).
5. **Not the scanner's evidence** — KNOWABLE-AT-ENTRY (a negative finding). Relative volume, VWAP side, 15-minute bias agreement, matched-rule count, and stop width did not separate winners from losers over seven days (winner/loser medians for rvol and stop width are identical to three decimals). Whatever made one setup different from another at entry, it was not in the readings the scanner recorded.

## Candidate levers the evidence supports

*Observations only, stated neutrally. Nothing here is a recommendation; any change is Josh's call.*

- The strongest sorter (market drift after entry) is not knowable at entry. Its fixed-window form — SPY's move in the first ~10 minutes after a signal — is knowable shortly *after* entry, which is a different decision point than the entry gate the narrowing discussion has been about.
- The side asymmetry persisted across all seven sessions and inside most rules: shorts 24.3% / −0.195 vs longs 18.8% / −0.255. trend_pullback × long is the largest single losing cell (n=936, −230.18 points total).
- The worst entry *locations* are known exactly at entry: above the prior day's range (17.5% wins) and already extended >+1% in the trade's direction from the open (20.7%, −0.265 mean). The least-bad locations (mid prior-range, <+0.5% extended) were still negative.
- Two levers discussed from the Dec 14 data alone — blocking repeat fires and vetoing against-bias fires — rest on effects that did not replicate across the week (fire index: −0.196 → −0.234 mean pnl from 1st to 3rd+ fires; bias agreement: no separation). The evidence for them is now one day against six.
- 74% of loss points (never-moved + in-between) come from setups whose price path gave the exit nothing to manage; 26% (ran-then-reversed) is the only share where target/stop geometry is even implicated.
- No measured subset — no rule, side, hour, location, or tide bucket — averaged above zero points. The best bucket in the study (favourable life tide) averaged −0.001.

## Method notes

- **Join.** Triggers: events with source=scanner, status=setup_triggered, plain stock tickers only (futures and dated contracts excluded). Results: status=setup_result, joined by result.source_id = trigger.id (the prototype's method, verified on Dec 14). 3,083 result rows in the window belonged to triggers outside the stock population (futures setups, or triggers before Dec 4) and were not used.
- **Tide.** SPY spot from the tmgex feed: 95–104 prints per day, median spacing 600 s (10 minutes — coarser than intraday bars). Tide uses the last print at or before the signal and exit times; a print more than 20 minutes stale would mark the setup unknown — in the event, tide was computable for all 4,858. All seven days passed the coverage gate (≥20 prints, median gap ≤ 15 min).
- **Move-from-open proxy.** The exact session open (the 08:30 bar's open in a trigger's context) was available for only 4% of setups. For the rest, the proxy is the open of the earliest bar observed in any trigger context for that name that day. It understates the true move for names whose first trigger came late; treat that one feature's buckets as indicative. Its direction agrees with the prior-range-position feature, which is computed from exact context fields.
- **Fire index** counts a name+rule pair's fires within the day in signal-time order, scored setups only in the denominator of the buckets above (unscored re-fires exist but have no outcome to count).
- **Analysis population** is win/loss outcomes (4,858); 13 breakevens excluded. Buckets report n, win rate, and mean pnl in underlying points throughout.

*Working papers (joined dataset, build/analysis/verification scripts, raw outputs): `hidden_files/scanner-winners-losers-2026-12-14/`.*
