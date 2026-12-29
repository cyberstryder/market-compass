# Worklog — Weeklies Reevaluation (2026-12-29)

Run under the frozen PROTOCOL.md in this directory (written before any
results). Every step, command, and deviation is logged here in order.
All premium figures produced by this run are MODELED (Black-Scholes)
unless explicitly labeled "recorded".

## Step 0 — Read the protocol and the inherited record (no computation)

- Read PROTOCOL.md in full.
- Read the inherited harnesses and their outputs:
  - `weeklies-null-placebo-2026-12-28/null_placebo.py`, `summary.json`,
    `RESULT.md` — population assembly (board JSON joined to the touch
    shadow's per-pick.csv on ticker+direction), touch rule (Alpaca SIP
    15-min bars, RTH only, window Monday 10:30 ET → expiry-date 16:00 ET;
    CALL touches if a bar high ≥ target, PUT if a bar low ≤ target),
    ex-ante hourly sigma (same-session consecutive clock-hour closes,
    bars starting 09:00–15:00 ET, 4 weeks before the board Monday,
    ≥10 returns required), and its passed validation (248 picks, 213
    touch-scored, 171 touches / 42 non-touches, cumulative touch net
    −$5,833.16 reproduced to the cent, zero bar-vs-recorded mismatches).
  - `weeklies-touch-shadow/score_week.py` — the recorded Arm B ruler,
    verbatim: entry = the board's recorded Monday ask; fee $1.32 RT; a
    WIN exits at the OPRA cbbo-1m average bid of the recorded touch
    minute (±2 min fallback); a LOSS keeps its Wednesday cohort value
    (wed_net); UNRESOLVED / unpriceable picks are counted in a named
    unscoreable bucket, never estimated. arm_b_net = touch_net for
    WINs, wed_net for LOSSes, absent otherwise.
  - `weeklies-target-replay-2026-12-28/replay.py` — the prior harness's
    target-distance convention is LINEAR price distance
    (dist = |target − entry| in dollars; excursion fractions of dist).
  - `weeklies-pdf/capped_top10.py` + `weeklies-top10-rule-shadow/
    score_top10_rule.py` — the governed walk: `capped_selection` sorts
    by board order (`board_flags._rank_key`, which keys on
    `board_rank`), imports the scorer's `walk` with arm
    `capped_sector2` (sector cap 2); the price skip inside `walk` is
    `entry_ask * 100 > 2000.0` → skip, i.e. the price input is the
    board pick's recorded `ask` field and the skip threshold is
    ask > $20.00 ($2,000 per contract). Picks with no recorded ask
    (ask missing or 0) never enter the walk. (The capped_top10 module
    docstring's "$10.00" phrase is stale text; the code — scorer line
    186 and the scorer's own header — uses $20.00, the 2026-12-28
    $2,000 rule. The code governs.)

## Step 1 — Population and ledger facts established from the records

- Board caches: 62 picks each × 4 boards (2026-11-30, 2026-12-07,
  2026-12-14, 2026-12-21) = 248 picks. Pick fields used: t, dir,
  strike, exp, entry, ask, target, board_rank.
- Per-pick expiries vary inside a board (e.g. the 2026-11-30 board
  carries exp 2026-12-02, 2026-12-04, 2026-12-11).
- Touch shadow per-pick.csv: 62 rows per board, 248 total. 213 rows
  carry arm_b_net (touch-scored); 35 do not. The 35, by the scorer's
  own fields:
  - 19 status=UNRESOLVED, touch_status blank — the underlying outcome
    was never resolved by the shadow scorer;
  - 14 status=WIN, touch_status=unpriceable_no_quote — the underlying
    touched, but no OPRA quote existed at the touch minute to price
    the touch exit, so no touch_net and no arm_b_net;
  - 2 status=WIN, touch_status=unpriceable_no_entry_ask — MAR
    (2026-11-30) and MA (2026-12-14), the two board picks with no
    recorded entry ask; they carry no premium figure of any kind.
  - 33 of the 35 carry a recorded wed_net (the Wednesday-ruler premium
    P&L); all 35 have empty touch_net. Full accounting in
    UNSCORED-35.md.
- Recorded ledger figures to reconcile against (validation targets):
  248 picks; 213 touch-scored; 171 touches; recorded expectancy
  −$27.39 per scored pick (= −$5,833.16 / 213); wins avg +$55.86;
  losses avg −$366.32; cumulative touch net −$5,833.16.

## Step 2 — Interpretation decisions (fixed BEFORE the grid runs)

The protocol leaves four mechanical points to the implementer. They
are fixed here, before any result exists, and are part of the record:

1. **Expiry mapping.** "Same-week expiry" = the pick's own recorded
   board expiry (`exp`); "next-week expiry" = the same weekday the
   following week (recorded exp + 7 calendar days), moved back to the
   preceding XNYS session if that date is not a session (one case:
   exp 2026-12-18 → nominal 2026-12-25, a holiday → expiry session
   Thu 2026-12-24, early close 13:00 ET). This is the only reading
   under which the protocol's baseline cell ("recorded board strike,
   same-week expiry, 1.0× target") IS the current expression.
2. **Target distance scaling is LINEAR price distance** — target_m =
   entry + m × (target − entry), signed (PUT targets sit below entry,
   so the formula mirrors automatically). This is the convention of
   the target-replay harness this grid follows on from. (The placebo
   test's log-distance applied to its null/mirror only.) At m = 1.0
   the level is the recorded target exactly, which validation gate 1
   requires.
3. **Time and volatility basis.** Black-Scholes time is measured in
   TRADING time: t (years) = trading hours / 1638, where trading
   hours are summed over XNYS sessions (exchange_calendars) and
   1638 = 252 × 6.5 trading hours per year. The annualized vol is the
   pick's ex-ante hourly sigma × sqrt(1638) — the same trading-time
   basis the placebo's null used, so vol and time are consistent.
   r = 0, q = 0 per protocol.
4. **Hourly walk bars.** Alpaca SIP 1-hour bars, adjustment=raw (the
   placebo's settings), restricted to XNYS session days and bar
   starts 09:00–15:00 ET — the same bar set the placebo's sigma used.
   The walk evaluates bar CLOSES only (per protocol); the first bar
   evaluated is the one starting Monday 10:00 ET (its close, at
   11:00 ET, is the first hourly close after the Monday 10:30 ET
   model entry). The expiry spot is the close of the last such bar
   of the expiry session.

## Step 3 — Data pull (executed 2026-12-29)

- Wrote `grid.py` (stdlib Black-Scholes; normal CDF via math.erf;
  bisection delta solver; session calendar from exchange_calendars
  XNYS; governed subsets imported from `capped_top10.capped_selection`,
  not re-implemented).
- Command: `~/workspace/.mc-replay-venv/bin/python grid.py`
  (run_out.json / run_err.log kept in this directory).
- Pulled Alpaca SIP 1-hour bars, adjustment=raw, for all 62 tickers,
  requested window 2026-11-01T05:00:00Z → 2027-01-09T21:00:00Z; cached
  as `bars_1h_full.json.gz`. Keys read in-process from
  railway_vars.json (engine block); never printed.
- **The returned bars end on 2026-12-29** (the run date): the
  2026-12-30 and 2026-12-31 sessions had not yet occurred. This is a
  data-availability fact, not a pull error — verified by inspecting
  the cache (every ticker's last bar day is 2026-12-29).
- Governed walks (via the reused module): 10 selected per board, all
  four boards; 1 unpriced pick on 2026-11-30 (MAR) and 1 on
  2026-12-14 (MA), as expected.
- Sigma cross-check: sigmas recomputed from the fresh pull match the
  placebo's stored sigmas for all 213 scored picks to within
  5.0e-06 (max abs diff) — the fresh pull and the placebo's cache
  describe the same tape. The grid uses the stored sigmas for the
  213 (protocol) and identical recomputation for the 35.

## Step 4 — Validation gates (all reported before any cell)

- **Gate 1a PASS.** Independent re-scoring on the placebo's cached
  15-min bars reproduces the recorded ledger exactly: 171 touches /
  213 scored, 185 / 248 overall, zero status mismatches; recorded
  totals recompute to the cent (−$5,833.16; −$27.39/pick; wins avg
  +$55.86; losses avg −$366.32).
- **Gate 1b PASS with 8 named differences.** On the 165 touch-scored
  picks in the grid population, hourly-close touches at 1.0× = 139
  vs 147 recorded. All 8 differences are recorded WINs whose
  underlying poked through the target on 15-min bars but never
  closed an hour beyond it (best hourly-close excursion 0.0–0.86 of
  target distance) — the expected bar-resolution difference between
  the protocol's hourly-close walk and the record's 15-min rule.
  Per-pick evidence in validation.json.
- **Gate 2 REPORTED.** Modeled baseline (184 picks): +$51.38/pick.
  Recorded (213 picks): −$27.39/pick. On the identical 165 picks:
  modeled +$74.88 vs recorded +$6.04 → gap +$68.84/pick, decomposed
  in RESULTS.md §2 (entry side ≈ +$215/contract: mean BS premium
  $4.93 vs mean recorded ask $7.08; exit side ≈ −$146/contract).
- **Gate 3 PASS.** 248 = 184 in-population + 64 named exclusions,
  every one because its same- or next-week expiry session
  (2026-12-30 / 2026-12-31) had not occurred on the run date:
  all 62 picks of the 2026-12-21 board + SMCI PUT and UBER PUT of
  2026-12-14 (recorded exp 2026-12-24, next-week expiry 2026-12-31).

## Step 5 — Grid run

- All 19 cells (baseline + 18) × 2 views computed over the 184-pick
  population; outputs `grid_results.csv` and `per_pick_grid.csv`
  (3,496 pick-cell rows). Headline numbers and the candidate
  determination are in RESULTS.md §§3–4. Summary of the
  determination: **no cell is certified a CANDIDATE** — the
  protocol's "positive on at least 3 of 4 boards" limb cannot be
  evaluated with the 2026-12-21 board (the worst on record) missing;
  12 cells satisfy the two evaluable limbs and are positive on all
  3 available governed boards; strongest is 0.80 delta / next-week /
  1.5× (+$524.92/pick modeled, governed view).
- Part 3 produced as UNSCORED-35.md, generated from the
  `unscored35.json` extract (not hand-transcribed): 19 unresolved,
  14 unpriceable_no_quote, 2 unpriceable_no_entry_ask; 33 carry a
  recorded Wednesday-ruler P&L summing to −$7,281.56.

## Coverage limitation (material; not a protocol deviation)

The protocol anticipated named exclusions; it did not anticipate
that an entire board would be excluded because its expiry sessions
are in the future relative to the run date. The run followed the
protocol's population rule exactly and reported the consequence
rather than working around it (e.g. by truncating the Dec-21 board
at same-week expiries, which the protocol does not authorize). The
completion re-run after the 2026-12-31 close — delete
`bars_1h_full.json.gz`, re-run `grid.py` — applies the frozen
protocol to the full 248-pick population with no code change.

## Deviations from protocol

- None in method. The four mechanical interpretation decisions in
  Step 2 were fixed before the grid ran and are recorded there.
- One environmental note: the parent task brief pointed at the
  railway_vars.json `engine` key block; the placebo harness used the
  `collector` block. The engine block was used here per the brief;
  both blocks carry Alpaca data keys for the same SIP feed, and the
  sigma cross-check in Step 3 confirms the pulled data matches the
  placebo's tape.
