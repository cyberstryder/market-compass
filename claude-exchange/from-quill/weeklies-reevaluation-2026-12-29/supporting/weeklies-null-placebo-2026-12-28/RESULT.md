# Weeklies touch-rate null baseline + mirrored placebo — 2026-12-28

**Question (Josh):** is the Weeklies board's target-touch rate real, or
just what a directionless stock does in a week? (A Dec-28 review claimed
the rate may be at chance: targets sit ~1% from entry while a typical
name moves ~3% in a week.)

## Verdict

**The touch rate is not pure weather — but the edge over chance is
modest, unstable across boards, and reversed in the week that lost the
money.** Pooled over the 213 touch-scored picks, the board touched
**171 (80.3%)** against a driftless-chance expectation of **144.5
(67.8%)** — a gap of **+26.5 picks** — and beat its mirrored placebo
**80.3% to 73.7%**. So the review's strong claim (the rate is what a
coin-flip board would get) does not hold on our own records.

But the cleaner of the two tests — the mirror, which runs on the same
actual tape — is not decisive: the discordant pairs split **54
real-only vs 40 mirror-only** (McNemar exact p ≈ 0.18). Board by board
it is a clear win (Nov 30), a tie (Dec 7), a favorable lean (Dec 14),
and a **reversal on Dec 21** — the board that lost −$6,905.72 touched
only 47.8% against a 62.2% null expectation and a 65.2% mirror rate.
The pooled mirror edge also sits mostly in the PUT picks (+11.1 pts
over their mirrors) rather than the CALLs (+2.7 pts).

And none of this rescues the money: the touch ruler still lost
**−$5,833.16** over these boards, because the average priced win is
+$55.86 against a −$366.32 average loss (target-replay, same
population). Touching more often than chance is not the same as
touching profitably.

## Validation (gate passed before any new number was computed)

The rescoring first had to reproduce the known record on the inherited
harness conventions (Alpaca SIP 15-min bars, RTH only, window = board
Monday 10:30 ET → expiry close — the same window the Dec-28 target
replay validated):

| Check | Known record | This run |
|---|---|---|
| Picks assembled (4 boards) | 248 | 248 |
| Touch-scored picks (arm_b_net present) | 213 | 213 |
| Cumulative touch net | −$5,833.16 | −$5,833.16 |
| Bar touch hits, all 248 picks | 185 = **74.6%** | 185 = **74.6%** |
| Touches within the 213 touch-scored | 171 WIN / 42 LOSS recorded | 171 / 42 — **zero mismatches** |

Note on populations: the headline 74.6% is the bar-based hit rate over
all 248 picks; inside the 213 touch-scored population used for Parts
1–2 the touch rate is 171/213 = **80.3%**, identical to the shadow's
recorded outcomes on that population. (The two known bar-vs-monitor
exceptions from the replay — GOOGL and META, Dec-14 — are unpriceable
and sit outside the 213.)

## Part 1 — per-pick driftless null

For each touch-scored pick, P(touch) = 2(1 − Φ(d / (σ√T))) with
d = |ln(target/entry)|, σ = the name's hourly log-return volatility
from the 4 weeks of hourly bars **before** that board's Monday
(ex-ante only; same-session consecutive clock-hour closes, ≥112
returns per pick), and T = trading hours from the model entry (Monday
10:30 ET) to expiry close on the session calendar (Dec 24 early close
and the Dec 25 holiday handled). Medians across picks: d = 1.49%,
σ = 0.70% per hour, T = 31.5 h, median null P = 0.69.

| Board | n | Actual touches | Actual rate | Expected touches | Expected rate | Gap (actual − expected) |
|---|---|---|---|---|---|---|
| 2026-11-30 | 53 | 48 | 90.6% | 37.92 | 71.5% | **+10.08** |
| 2026-12-07 | 59 | 50 | 84.7% | 40.14 | 68.0% | **+9.86** |
| 2026-12-14 | 55 | 51 | 92.7% | 37.84 | 68.8% | **+13.16** |
| 2026-12-21 | 46 | 22 | 47.8% | 28.59 | 62.2% | **−6.59** |
| **Pooled** | **213** | **171** | **80.3%** | **144.48** | **67.8%** | **+26.52** |

Three of four boards beat their null by ~10–13 picks; Dec 21 fell
~6.6 picks short of even the driftless expectation.

## Part 2 — mirrored placebo

Each pick's target was mirrored to the opposite side of entry at the
same log distance (target_mirror = entry × exp(−ln(target/entry)))
and scored with the same touch rule over the same bars and window.
Pairs where both or neither touched are weather; the discordant pairs
(real-only vs mirror-only) are the evidence.

| Board | n | Real rate | Mirror rate | Both | Real only | Mirror only | Neither | McNemar p |
|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | 53 | 90.6% | 64.2% | 29 | 19 | 5 | 0 | 0.007 |
| 2026-12-07 | 59 | 84.7% | 83.1% | 40 | 10 | 9 | 0 | 1.00 |
| 2026-12-14 | 55 | 92.7% | 80.0% | 40 | 11 | 4 | 0 | 0.118 |
| 2026-12-21 | 46 | 47.8% | 65.2% | 8 | 14 | 22 | 2 | 0.243 |
| **Pooled** | **213** | **80.3%** | **73.7%** | **117** | **54** | **40** | **2** | **0.180** |

By direction (pooled): CALLs (114) — real 78.1%, null 68.8%, mirror
75.4% (real beats mirror by only +2.7 pts; the CALL gap vs the null is
largely tape drift, which the mirror shares). PUTs (99) — real 82.8%,
null 66.7%, mirror 71.7% (real beats mirror by +11.1 pts).

## Methods notes and limits

- Bars: Alpaca SIP, adjustment=raw, 15-min for touch scoring (cached
  in this directory), 1-hour for σ. No paid data.
- The null is a driftless Brownian barrier formula by design — it
  prices "no direction, no drift." A trending tape lifts real and
  mirror together, which is why the mirror is the stricter control;
  the null gap alone (+26.5) overstates the board's directional
  content, and the mirror gap (+14 net discordant picks, p ≈ 0.18) is
  the honest size of it.
- σ is each name's own pre-board realized hourly vol; using it makes
  the null name-specific rather than one market-wide number.
- T uses the exchange session calendar (09:30–16:00 ET; Dec 24, 2026
  early close 13:00; Dec 25 holiday). Expiries are per-pick from the
  board files (most Friday, some Wednesday or the following week).
- This test measures underlying touches only. It says nothing about
  premium outcomes beyond the recorded ruler totals quoted above.

## Files

- `null_placebo.py` — the computation (assembly, pulls, validation,
  Parts 1–2).
- `per_pick_null_placebo.csv` — every touch-scored pick with d, T, σ,
  null P, real touch, mirror target, mirror touch.
- `summary.json` — machine-readable validation + both tables.
- `bars_15m.json.gz`, `bars_1h.json.gz` — cached Alpaca bars used.
