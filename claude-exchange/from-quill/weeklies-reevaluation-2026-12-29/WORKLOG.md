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

## Vol-corrected companion run (2026-12-29, timestamps America/Chicago)

- 12:53 CST — Task received: run the full vol-corrected companion
  grid on the 3 available boards (Josh's ask, following Claude's
  verification at claude-exchange commit 9349066). Read grid.py in
  full. BS clock identified: BS time = trading hours / 1638 per
  year; the frozen sigma is a per-hour stdev annualized ×√1638.
- 12:54 CST — Wrote `grid_dailyvol.py`. Design: import grid.py as a
  module and reuse its assemble / governed_sets / prep_pick /
  eval_cell / metrics / CELLS unchanged; the ONLY change is
  p['sigma']. Daily sigma = stdev of consecutive daily close-to-close
  log returns over the same window grid.py's hourly_sigma uses
  (sessions with ET date in [board Monday − 28d, board Monday),
  ≥10 returns required, mirroring the hourly rule). Annualization:
  a daily return spans one 6.5-hour session and 1638 = 252 × 6.5,
  so the per-hour equivalent fed to eval_cell is
  sigma_daily / √6.5 (annualized: sigma_daily × √252) — consistent
  with grid.py's trading-time BS basis by construction.
- 12:54 CST — Executed:
  `~/workspace/.mc-replay-venv/bin/python grid_dailyvol.py`
  (exit 0, ~45 s). Population reproduced by grid.py's own prep over
  the cached `bars_1h_full.json.gz`: 184 picks, asserted == 184.
  Daily bars pulled from Alpaca (1Day, SIP, raw, 2026-10-30 →
  2026-12-22) for the 62 in-population tickers; cached to
  `bars_1d_sigma.json.gz`. No spend.
- 12:54 CST — Validation (a) PASSED EXACTLY: with the original
  intraday sigma, the companion machinery reproduces
  grid_results.csv with max absolute difference 0.0 across all 38
  rows (baseline both views and the top cell d0.80_next_1.5x
  governed included — exact, not merely to the cent).
- 12:54 CST — Validation (b): per-pick annualized daily/intraday
  sigma ratio over the 184 picks — median 1.704, IQR
  [1.505, 1.876], range [1.011, 2.920]. Claude's independent
  measurement: median 1.67, IQR [1.49, 1.85]. Agreement.
- 12:55 CST — Corrected-vol outputs written:
  `grid_results_dailyvol.csv` (38 rows, frozen schema) and
  `per_pick_grid_dailyvol.csv` (3,496 pick-cells, frozen schema).
  Headlines: all-picks baseline −$70.13/pick (frozen +$51.38;
  Claude's sensitivity −$65); governed baseline +$22.56/pick
  (frozen +$141.96; boards +$1,217 / −$552 / +$12); top governed
  cell unchanged, 0.80/next/1.5× at +$457.64 (frozen +$524.92);
  9 governed cells positive on all 3 boards (Claude's 0.65/0.80
  eight, plus 0.50/next/1.0×); all-picks 6 of 18 cells positive,
  none positive on all 3 boards — Claude's counts exactly.
- 12:55 CST — Appended the "Vol-corrected companion grid" section
  to RESULTS.md and this worklog section. No frozen artifact was
  modified: grid.py, PROTOCOL.md, grid_results.csv,
  per_pick_grid.csv, validation.json are untouched (the companion
  writes only grid_dailyvol.py, grid_results_dailyvol.csv,
  per_pick_grid_dailyvol.csv, bars_1d_sigma.json.gz, plus these
  appends to RESULTS.md / WORKLOG.md).
- 13:06 CST — Databento COST QUOTES ONLY for the real-quotes reprice
  (Josh approved the quote; quote = metadata.get_cost, zero spend,
  no get_range call). Wrote quote_db.py (key read from the Sweeps
  scorer's railway_vars.json collector block; never printed) and ran
  it: 302 get_cost requests, 0 errors. Dataset OPRA.PILLAR, range
  end 2026-12-29 14:30 UTC; every request end clamped to it.
  Results (detail in DATABENTO-QUOTE.md, raw in quote_out.json):
  definitions (parent scope, 40 board-underlying snapshots)
  $0.2702; candidate cbbo-1m by parent scope (pull-then-filter
  upper bound) $81.0133 — by board $26.0877 / $24.2053 / $20.2917 /
  $10.4285, the Dec-21 subtotal partial because all 10 of its legs
  clamp at the dataset end (full windows end Dec-31 21:00 UTC;
  re-quote after the Dec-31 close); optional baseline (recorded
  contracts, raw_symbol, full same-week windows) $0.0107 total, and
  $0.0113 quoted per contract-day for the identical coverage —
  local caches hold 0 of the 182 governed contract-days (Sweeps
  caches are a different population; weeklies caches hold
  touch-minute snapshots only). Two-step route (definitions first,
  then per-contract cbbo) estimated at ~$0.29 total, derived from
  the baseline per-contract get_cost figures. NO pull was made.

## Real-quotes reprice — 3 complete boards (2026-12-29, afternoon)

- 13:14 CST — Conventions for the Databento two-step pull + reprice
  written into REPRICE-3BOARDS.md BEFORE any pull or computation
  (population = governed 30 of boards 2026-11-30 / 2026-12-07 /
  2026-12-14; identification from Monday definition snapshots,
  nearest listed strike to grid.py's solved 0.80Δ strike at the
  next-week expiry, ties to the lower strike; entry = first cbbo
  ask ≥ Mon 10:30 ET; exit = first bid ≥ the grid's hourly-close
  touch moment, else last bid ≤ expiry close; intrinsic fallback
  flagged; hard cap $1.00 cumulative quoted spend, get_cost taken
  immediately before every get_range). Josh approved the spend
  (quoted ≈ $0.20 for this scope; Dec-21 leg deferred to Thursday).
- 13:15–13:26 CST — Ran pull_reprice.py (imports grid.py unchanged;
  API key from railway_vars.json collector block, never printed).
  90 requests, 0 errors: 30 definitions ($0.2074), 30 candidate
  cbbo-1m ($0.0173), 30 baseline cbbo-1m ($0.0085) — TOTAL quoted
  spend $0.2332, cap never approached. Raw .dbn cached in
  databento-pull-3boards/; per-request log pull_log.json.
  Identification: 30/30 candidate contracts found
  (candidate_contracts.csv); pricing: 30/30 picks priced on both
  legs, ZERO unpriceable, ZERO flags (28 candidate touch exits /
  2 expiry; 29 baseline touch / 1 expiry; no stale bids, no
  intrinsic fallbacks). Per-pick detail: reprice_3boards.csv.
- 13:27 CST — Results appended to REPRICE-3BOARDS.md. Headlines:
  candidate REAL +$8,259.00 pooled (+$275.30/pick, PF 3.503,
  win 80%), positive on all 3 boards (+$347.50 / +$235.00 /
  +$243.40 per pick). Daily-vol modeled on the same 30 picks
  verified at +$457.64/pick (matches the companion exactly);
  haircut +$182.34/pick average, decomposed entry −$1,153.50
  (real asks BELOW the daily-vol model's premiums) / exit
  +$1,335.85 (real touch-exit bids far below BS-at-target).
  Baseline check: real-quotes baseline +$7,083.00 vs recorded
  ledger +$2,244.72 over the 29 scored picks; the +$4,838.28 gap
  decomposes exactly into exit timing +$4,490.00 (winners held
  from the 15-min touch minute to the hourly bar close), entry
  +$310.00, fee +$38.28, Wednesday convention $0 (no recorded
  LOSS picks in the governed set on these boards). Unscored pick
  named: META CALL 2026-12-14. Frozen artifacts untouched.

## Completion run (2026-12-31, all timestamps America/Chicago)

- 19:05 CST — Task received: complete the grid on all 4 boards per
  RESULTS.md's completion instructions, incorporating Claude's
  three requests (early-close RTH companion, vol-corrected
  companion extended to 4 boards, desk push incl. board caches /
  capped_top10.py / touch-shadow per-pick files) plus the Dec-21
  Databento reprice leg (Josh-approved 2026-12-29, $1.00 cap).
  Read PROTOCOL.md, RESULTS.md, WORKLOG.md, INPUTS.md,
  REPRICE-3BOARDS.md, grid.py, grid_dailyvol.py, pull_reprice.py,
  and Claude's verification (claude-exchange commit 9349066,
  fetched via the local clone's git show before a security notice
  flagged that exec result; no further git operations were run in
  that clone — the desk push/verification in the final step uses
  the GitHub API connector instead).
- 19:06 CST — Backed up the interim outputs
  (grid_results_interim3.csv, per_pick_grid_interim3.csv,
  validation_interim3.json, grid_results_dailyvol_interim3.csv,
  per_pick_grid_dailyvol_interim3.csv), then deleted
  bars_1h_full.json.gz per the completion instructions.
- 19:07 CST — First grid.py attempt CRASHED in governed_sets():
  score_top10_rule.walk() changed signature on 2026-12-29 evening
  (the capped_sector2_noprice arm refactor: walk now takes
  (rows, sector_cap, price_cap); scorer MD5 now
  99475eb6f02261e32de1e15b9bedd7fa vs INPUTS.md's
  0dfe86118456b79172ae731521182c3b) while capped_top10.py still
  passed the whole ARMS dict. DEVIATION (compatibility repair, not
  a method change): one-line fix in
  hidden_files/weeklies-pdf/capped_top10.py —
  scorer.walk(rows, cap["sector_cap"], cap["price_cap"]) — the
  same frozen rule (sector cap 2, $2,000 price skip). New
  capped_top10 MD5 e5734b13638c8b5edccd5de5d6e3d1f8. Verified
  BEFORE re-running: governed sets for 2026-11-30 / 2026-12-07 /
  2026-12-14 reproduce the interim run's governed membership
  EXACTLY (same 10 tickers+directions per board); 2026-12-21
  selects 10, 0 unpriced.
- 19:08 CST — grid.py re-run was killed mid-pull by a service
  restart (bars 50/62, cache not yet written; interim outputs
  intact). Relaunched detached (nohup); pull completed from
  scratch.
- 19:10 CST — grid.py COMPLETED (exit 0). Fresh bars_1h_full.json.gz
  (62 tickers, bars through 2027-01-01 — the run date's last
  session; MD5 9c4f6db037927e3ef3aab90849b2f27a). Population:
  246 in + 2 named exclusions (SMCI CALL, UBER CALL, 2026-12-21 —
  recorded exp 2026-12-31, next-week expiry session 2027-01-07
  has not occurred; neither is governed, governed view 40/40).
  Gate 1a PASS (171/213, 185/248, 0 mismatches, ledger to the
  cent). Gate 1b PASS with 11 named differences (158 hourly vs
  169 recorded on 211 scored in-population; the 8 interim + COIN
  PUT, GE PUT, TGT CALL on 2026-12-21). Gate 2: modeled baseline
  all-view −$13.83/pick (246 picks); on identical 211 picks
  recorded −$27.85 vs modeled +$15.90 → model flattery
  +$43.75/pick (mean modeled entry $4.70 vs recorded ask $6.53).
  Gate 3 PASS: 248 = 246 + 2 named.
- 19:11 CST — grid_dailyvol.py extended to 4 boards (population
  assert 184 → 246; board list → all 4 WEEKS; summary key renamed
  governed_positive_all_4_boards) and run: exit 0. Validation (a)
  EXACT vs the new frozen grid (max abs diff 0.0, all 38 rows).
  Validation (b): daily/intraday sigma ratio median 1.676, IQR
  [1.458, 1.834], n=246 (Claude: 1.67). Governed corrected
  baseline −$114.20/pick; 5 governed cells meet the candidate
  limbs vs the corrected baseline; top cell 0.80/same/1.5×
  +$160.88. All-picks: no candidate cell.
- 19:11 CST — Wrote and ran grid_rth.py (RTH-only companion,
  Claude request 1): drops bars starting at/after the session's
  XNYS close, recomputes expiry spots. Dropped 236 pick-path bars
  (0 / 2 / 63 / 171 by board). Governed baseline +$46.87 (frozen
  +$39.00); candidate set unchanged (13 cells); top cell
  0.80/same/1.5× +$290.16, Dec-21 board −$1,382 (frozen −$2,078).
  Frozen run reported as is in RESULTS.md §C3; companion in §C5b.
- 19:12–19:15 CST — Dec-21 reprice leg: wrote
  pull_reprice_dec21.py from pull_reprice.py with ONLY scope /
  output-name changes (WEEKS1 = ['2026-12-21'], 10 governed
  picks, outputs candidate_contracts_dec21.csv /
  reprice_dec21.csv / pull_log_dec21.json /
  databento-pull-dec21/, own $1.00 cap) and ran it: exit 0,
  30 requests, 0 errors, TOTAL quoted spend $0.0690 (definitions
  $0.0628, candidate cbbo $0.0041, baseline cbbo $0.0022).
  10/10 identified, 10/10 priced both legs, zero unpriceable;
  5 candidate expiry exits flagged stale_exit_bid (AMD, AXP,
  META, QQQ, UNH). Candidate REAL Dec-21: −$8,048.00
  (−$804.80/pick, PF 0.173). 4-board pooled candidate REAL
  +$211.00 (+$5.28/pick) vs baseline REAL +$3,194.00
  (+$79.85/pick). Baseline check on the 7 scored picks:
  real −$1,842.00 vs recorded −$1,624.24 = entry +$42.00 + fee
  +$9.24 + exit side −$269.00 (exact). REPRICE-4BOARDS.md
  written, superseding REPRICE-3BOARDS.md with its figures kept
  visible.
- 19:16 CST — analyze_completion.py digest computed from the new
  CSVs (digest.json); RESULTS.md completion section (§§C1–C7)
  written from it, interim report marked superseded below it,
  the 2.0× errata correction restated and labeled in §C4
  (14 cells, not 12, passed the interim's two evaluable limbs).
  UNSCORED-35.md completion note appended (all 35 unscored picks
  are now in the grid population). INPUTS.md completion note
  appended (new hashes, including the capped_top10 repair).
- Desk push (step 8) and side-chat delivery follow in this run;
  their verification is recorded in the run's final report.
