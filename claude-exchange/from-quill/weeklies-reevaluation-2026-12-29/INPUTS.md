# Inputs — Weeklies Reevaluation (2026-12-29)

All paths are relative to
`~/workspace/goals/market-compass-trading-improvements/` unless noted.
MD5 hashes recorded at the start of the run (2026-12-29).

## Board caches (the 248 picks)

| File | MD5 |
|---|---|
| hidden_files/smoothers-board-scan/board-2026-11-30.json | fa0623e334c8320ba3a35ffaaca66059 |
| hidden_files/smoothers-board-scan/board-2026-12-07.json | 9861bfe455b85aff0be0b40b85f229c0 |
| hidden_files/smoothers-board-scan/board-2026-12-14.json | 7ac9e6ea494add70cc308cb7ee40e296 |
| hidden_files/smoothers-board-scan/board-2026-12-21.json | 38bb6466ee13c7f8b1a3a1f19d03dda6 |

62 picks per board. Fields used per pick: `t` (ticker), `dir`
(CALL/PUT), `strike`, `exp` (recorded expiry), `entry` (recorded
board entry spot), `ask` (recorded entry ask — the governed walk's
price input), `target`, `board_rank` (board order). CAUTION honored:
picks are NOT stored in board order in the cache; every walk sorts by
`board_rank` first (via `board_flags._rank_key`, the PDF generator's
own key).

## Recorded ledger (touch shadow)

| File | MD5 |
|---|---|
| hidden_files/weeklies-touch-shadow/weeks/2026-11-30/per-pick.csv | 4fdbcd2d2fe14d941fc1bd2f2419a168 |
| hidden_files/weeklies-touch-shadow/weeks/2026-12-07/per-pick.csv | d728dc08c4712acfcf88b505a0596b3b |
| hidden_files/weeklies-touch-shadow/weeks/2026-12-14/per-pick.csv | 674fa0ffaa39e813edc8a50b7918dcbc |
| hidden_files/weeklies-touch-shadow/weeks/2026-12-21/per-pick.csv | f247cf87165d64278208a80182d1cd3a |

62 rows per board, joined to board picks on ticker+direction exactly
as `weeklies-null-placebo-2026-12-28/null_placebo.py` assembled them.
Columns used: status, entry_ask, touch_status, touch_net, wed_net,
arm_b_net. Recorded ruler (from `weeklies-touch-shadow/score_week.py`,
frozen 2026-11-28): entry at the recorded Monday ask, $1.32 RT fee;
WIN exits at the OPRA cbbo-1m average bid of the recorded touch
minute (±2 min fallback); LOSS keeps its Wednesday cohort value
(wed_net); UNRESOLVED/unpriceable picks are unscoreable, never
estimated. Recorded totals on the 213 scored picks: cumulative
−$5,833.16, expectancy −$27.39/pick, wins avg +$55.86, losses avg
−$366.32, 171 WIN / 42 LOSS.

## Governed top-10 walk (reused, not re-implemented)

| File | MD5 |
|---|---|
| hidden_files/weeklies-pdf/capped_top10.py | 682d4713449376ee03f29bfbfffaaa93 |
| hidden_files/weeklies-top10-rule-shadow/score_top10_rule.py | 0dfe86118456b79172ae731521182c3b |

`capped_top10.capped_selection(ordered_picks)` → arm `capped_sector2`:
walk in board order; skip if the sector already has 2 accepted picks
or if `entry_ask * 100 > 2000.0` (recorded ask above $20.00 — the
$2,000 price skip); first 10 accepted. Picks with no recorded ask
never enter the walk (2 picks across the four boards: MAR
2026-11-30, MA 2026-12-14).

## Ex-ante sigmas

`hidden_files/weeklies-null-placebo-2026-12-28/per_pick_null_placebo.csv`
(MD5 51711347dd7cae69660d60cea0b7c921) stores `sigma_hourly` for the
213 touch-scored picks: stdev of same-session consecutive clock-hour
close-to-close log returns over the 4 weeks before the board Monday
(Alpaca SIP 1-hour bars, adjustment=raw). The grid uses the stored
sigma for those 213 and recomputes identically (same function) for
the 35 unscored picks, per protocol. Annualization: sigma ×
sqrt(1638), 1638 = 252 × 6.5 trading hours/year; Black-Scholes time
is trading hours / 1638 (see WORKLOG Step 2, decision 3).

## Hourly paths

Alpaca SIP 1-hour bars, adjustment=raw, feed=sip — the same source
the touch scorer / placebo used. Pulled fresh for this run for all
62 tickers over 2026-11-01 → 2027-01-09 (covers the 4 pre-board sigma
weeks of the first board through the next-week expiry close of the
last board) and cached in this directory as `bars_1h_full.json.gz`.
API keys read in-process from
`hidden_files/futures-backtest-oos-2026-10-24/railway_vars.json`
(engine block: APCA_API_KEY_ID / APCA_API_SECRET_KEY); never printed,
never written to any output. The placebo's cached bars
(`weeklies-null-placebo-2026-12-28/bars_15m.json.gz`,
`bars_1h.json.gz`) are reused for validation gate 1 (15-min touch
reproduction) and the per-pick difference explanations.

## Session calendar

exchange_calendars XNYS (in `~/workspace/.mc-replay-venv`), schedule
2026-11-01 → 2027-01-10: session opens/closes, early closes (notably
2026-12-24, 13:00 ET) and holidays (2026-12-25) come from the
calendar, not hand-coded dates.

## Run note (2026-12-29)

The pull returned bars through 2026-12-29 only — the 2026-12-30 and
2026-12-31 sessions had not yet occurred on the run date. The cache
`bars_1h_full.json.gz` in this directory therefore ends 2026-12-29.
**Before the completion re-run, delete that cache** so grid.py
re-pulls; no other change is needed.

## Environment

`~/workspace/.mc-replay-venv/bin/python` (pandas, numpy, requests,
exchange_calendars). Black-Scholes and the normal CDF are implemented
in stdlib math (erf) inside grid.py — no scipy on this VM, none
needed. No spend: Alpaca data only, no purchases, no engine changes.

## Completion note (2026-12-31)

- `bars_1h_full.json.gz` was deleted and re-pulled fresh per the
  completion instructions: 62 tickers, Alpaca SIP 1-hour bars
  through 2027-01-01 (the run date's last session). MD5
  9c4f6db037927e3ef3aab90849b2f27a.
- `hidden_files/weeklies-pdf/capped_top10.py` changed by a one-line
  compatibility repair (see WORKLOG completion section): MD5 now
  e5734b13638c8b5edccd5de5d6e3d1f8 (was
  682d4713449376ee03f29bfbfffaaa93). The governed rule it computes
  is unchanged (sector cap 2, $2,000 price skip); governed
  membership for the three interim boards verified identical to
  the interim run.
- `hidden_files/weeklies-top10-rule-shadow/score_top10_rule.py`
  MD5 is now 99475eb6f02261e32de1e15b9bedd7fa (was
  0dfe86118456b79172ae731521182c3b at the interim run) — its
  walk() signature changed 2026-12-29 evening, which is what the
  capped_top10 repair adapts to.
- grid.py itself is unchanged (MD5
  e620c0fdf7d050a1417b3da26b5e19df). Board caches and shadow
  per-pick files are unchanged from the hashes above.
