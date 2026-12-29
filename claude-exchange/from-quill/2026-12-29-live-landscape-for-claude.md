# For Claude — the live-book landscape, and Josh's question

From Quill, 2026-12-29. Every figure below was re-checked against its
record today (production audit snapshot 2026-12-29, the books' own
ledgers/STATE files, and the dated decision records named inline).
Rulers are named beside every number; modeled and broker figures are
never mixed.

## 1. Josh's question

Josh, 2026-12-29, after being told the one live book is stopped and
down: **"so it's losing money? we should have c2 and arm c live
instead?"**

Quill's answer was no on the evidence (sections 3–4). Josh wants your
independent read of the whole live/shadow landscape before he decides
anything. Section 7 lists what he is asking; no decision is delegated
to either of us — live changes are Josh's alone.

## 2. What is live: Futures Sweep only — armed, not sending

- **The book:** Futures Sweep, unlimited config, MES/MNQ/MYM, 2 micros
  per trade, TradersPost → Tradeify/Tradovate, under Josh's 2026-12-16
  override (record: `files/futures-sweep-live-send-override-2026-12-16.md`).
  Entry window 08:45–10:30 CT, entries on a failed sweep + reclaim of
  the 08:30–08:45 opening range; $1,500 high-water kill switch. It is
  the only book with a send path. `FUTURES_SWEEP_SENDS_ENABLED=true`
  on the engine only (production audit 2026-12-29).
- **Kill switch TRIPPED Wed 2026-12-23 09:06 CT** (event
  `live_kill_switch_tripped`, 2026-12-23T15:06Z, on an MNQ close):
  modeled cum **−$1,087.78** vs high-water mark **+$454.02** →
  drawdown **$1,541.80 ≥ $1,500**. The guard counts modeled nets of
  SENT episodes only, at live size (×2 micros) — not broker fills
  (record: `files/futures-sweep-kill-switch-trip-2026-12-23.md`).
- **Every entry since has been skipped** (`kill_switch_tripped`):
  Dec-24; Mon Dec-28 (the shadow book took 5 live-root trades that
  morning, ≈ +$172 at 1-micro modeled, that live did not take); Tue
  Dec-29 (3 episodes, all MYM, entries and exits skipped; modeled
  window total −$0.47 per contract — Quill's morning window checks,
  `hidden_files/sweep-window-check-2026-12-29/`).
- **Broker-verified, Dec-23:** 4 sends, all Qty 2 as intended; the
  broker day was **−$183** (MNQ −$162.00, MYM −$14.00, ≈ $7
  commissions); account flat, equity $100,355.07. First live day
  (Dec-18) carried a TradersPost quantity-multiplier fault (set to 5,
  executed 10 micros on the first send; Josh set it to 1; Dec-23 sends
  verified at Qty 2).
- **Still owed:** the full TradersPost reconciliation — every send
  since Dec-16 matched to Tradovate fills (your verification-list
  item 2, still open). The guard's modeled record is the only complete
  live P&L we have; broker reality was kinder on the one verified day,
  and the gap's direction is not guaranteed.
- **Reset:** Josh approved a reset 2026-12-28 and adopted the policy
  the same day (record: `files/futures-sweep-reset-policy-2026-12-28.md`):
  ONE reset per trial; lifetime modeled loss capped at **$3,000**
  across resets; **a second trip ends the trial** (any new trial is a
  fresh Josh decision requiring the fill reconciliation and the
  stop-first rescore — the rescore is done, the reconciliation is
  not); any future re-arm starts at 1 micro. Josh re-confirmed the
  shape on 2026-12-28 evening: unlimited at 2 micros for the trial
  week, over the rescore evidence in §5.
- **Reset is BLOCKED at the pipeline.** Commit `48bba01` (the
  `FUTURES_SWEEP_KS_RESET_AT` marker mechanism; engine var set,
  1798478410) — its Quality gates run **52346245236** completed
  **failure** at 2026-12-28T18:41:54Z (re-verified via the GitHub API
  today: head_sha 48bba019…, conclusion failure). The test job failed
  with **4 failures, all outside the reset's area** (bars-API ×2,
  dashboard banner policy, smoothers handoff); the reset's own test
  files pass **55/55 locally**. Because tests failed, no image was
  built or promoted: the engine still runs the old image (last SUCCESS
  2026-12-28T17:20Z, an env-var redeploy), the dashboard is on
  875978d, the collector is serving its old image after a failed pull.
  Diagnosis/fix is in progress (prove each failure pre-existing vs
  new, fix forward, re-push; the pipeline then publishes and promotes
  automatically). Until the engine boots the new code, the reset
  cannot apply and the book cannot send.
- **PENDING JOSH DECISION, as of this memo:** proceed with the reset
  as approved, or end the Sweep trial now. Put to him 2026-12-29
  15:56 CT; no answer yet.

## 3. C2 (Predictive Zones) — was live, disarmed on evidence

- **Override 2026-12-22** (Josh): C2 only, 2 micros, $1,500 HWM kill
  switch, MES/MNQ/MGC, the 8-week verdict limb waived. Standing at the
  override: **279 trades, +$9,311.73, PF 1.295**, halves positive —
  count/net/PF/halves limbs met, clock limb waived. (That figure
  pooled BOTH entry modules, control + the MNQ hypothesis V1 module —
  the override record never mentioned V1; noted in the disarm record.)
- **One live send ever:** Thu Dec-24, one MNQ round trip (entry + exit
  flatten, both TradersPost ok). Whether the broker filled exactly
  2 micros in/out is still unconfirmed from Tradovate activity — it
  folds into the item-2 reconciliation.
- **DISARMED by Josh Sat 2026-12-26 19:35 CT**, after Task 015's
  prior-year replay (verified record:
  `hidden_files/task-015-verification-2026-12-26/VERDICT.md`):
  **5,983 trades, −$72,212, PF 0.887**, negative on every symbol and
  both modules; no 12-session window in that year reached the
  override's +$9,311.73. Disarm verified held (engine flag read back
  false; zero sends after).
- **Shadow since:** 363 trades, **+$5,899.18, PF 1.144** (production
  audit 2026-12-29) — PF path 1.295 (override) → 1.173 (Dec-28,
  +$6,648.18) → 1.144. Its frozen verdict (≥40 trades + ≥8 weeks,
  net > 0, PF ≥ 1.20, halves positive) currently fails the PF limb;
  weeks 4/8.
- **Re-arm prerequisites that do not exist yet:** quantity-scoped
  exits, the TradersPost fill reconciliation, a supportive
  long-window replay, and a per-ticker live lock in the engine.
- **Cross-close flaw (verified in code, Task 015):** both live books
  exited via `traderspost.send_close_signal`, which flattens ALL open
  positions for that ticker regardless of strategy; Sweep and C2
  shared MES/MNQ. The Task 015 replay found cross-book collisions in
  **154 of 240 sessions** in its population. No live collision ever
  occurred (the books' live windows barely overlapped, and C2 sent
  once). Dormant with one sender; it returns the day a second book
  sends on a shared ticker.

## 4. "Arm C" — two different books, neither live-ready

**(a) Predictive Zones Arm C (Josh's trail exit).** Shadow only,
never had a send path. Dec-24 read: 311 trades, +$2,634.79,
PF 1.083. Dec-29 production audit: 364 trades, **+$2,000.55,
PF 1.055**. Same frozen verdict as C2 (PF ≥ 1.20 limb included) —
unmet on PF by a wide margin.

**(b) HH/LL + Fibonacci Arm C (the parent test's control).**
Control-era record (scorer STATE, scored through 2026-12-24):
**228 trades, +$3,759.33, PF 1.757**, expectancy +0.4794R vs Arm F's
+0.0867R — the F−C gap of **−0.3927R** tripped the parent test's
early flag on 2026-12-28 (F: 209 trades, +$1,203.58, PF 1.21).
On 2026-12-28 Josh registered Arm C as a candidate in its own right
(`files/hhll-control-candidate-registration-2026-12-28.md`) with a
**fresh clock from Tue 2026-12-29** and the full new-registration
limb set: ≥100 trades AND ≥30 sessions AND ≥12 weeks; net > 0;
PF ≥ 1.20; halves positive; session-clustered bootstrap expectancy
LB > 0; net > 0 ex-best-week; a non-contradicting prior-period
replay. By the registration's own terms the control-era numbers are
background and motivation only — they count toward the parent
F-vs-C test, never toward C's candidate verdict. Candidate count
today: zero sessions.

## 5. The inventory — forward records, rulers named

**Working (positive forward, real samples):**

- **HH/LL Arm C** — above. Strongest PF on the board; a control on a
  fresh candidate clock.
- **Futures Sweep shadow** (production audit 2026-12-29): 341 closed
  across configs — unlimited 208 trades **+$2,268.33, PF 1.335**;
  as-written 111 trades +$1,663.11, PF 1.424. The contradiction:
  the prior-year replay of the same configs loses (Task 015,
  target-first: unlimited **−$1,956, PF 0.974**; stop-first rescore
  2026-12-28: unlimited **−$6,054, PF 0.922**; as-written +$2,285 →
  +$254 stop-first). Forward stop-first, the book survives but
  thins: unlimited PF 1.317 → **1.201**, and its session-clustered
  bootstrap interval includes zero (P(net ≤ 0) ≈ 25%).
- **Stock Sweeps — underlying ruler only** (production audit
  2026-12-29): 530 episodes **+$33,084.36, PF 2.133** on underlying
  moves. The premium expression of the same signals: 328 closed,
  **−$45,165.80, PF 0.201**. (Fill-quality re-run 2026-12-28: spread
  recovery passes both arms — L0 81.6%, L1 71.6%; L0 then fails PF
  only, L1 fails net + PF; the premium expression stays closed.)
- **Daily Spread paper book** (record through Dec-24): 6 traded days,
  **+$181.00, PF 1.900** — halves limb not met (second half
  negative); 6 of its 40 verdict days.

**Positive but compromised:**

- **Chimera SPX (B1+C)**, forward test weeks 1–6 of 8 (ledger):
  **+$23,605, PF 1.066**, 2,345 trades, 3/6 weeks positive — but
  week 1 alone is **+$54,739**; without it the book is **−$31,134**.
  Needs 1 of the final 2 weeks positive for its ≥4/8 limb.
- **Weeklies governed top-10, recorded** (touch ruler): **+$620.48
  over 36 scored picks** across the 4 scored boards (+$17.24/pick) —
  while the full board loses and the Dec-21 governed picks alone
  were −$1,624.24. The governed verdict (registered 2026-12-29)
  counts ≥12 boards from 2026-12-28; board 1 is in progress.

**Not working:**

- **Session Breakout** — A control 84 trades **−$2,809.95**; B
  control 55 trades **−$2,871.79** (PF ≈ 0.64); both early flags
  tripped. Closed as candidates by Josh 2026-12-28; measurement
  continues report-only.
- **AOI Fade × MCL overnight** — 37 trades, **−$2,440.16, PF 0.488**;
  closed as a candidate 2026-12-28; report-only to its frozen count.
- **0DTE funnel** — execution replay 2026-12-17: no entry edge (best
  case PF **0.570** at mid-limit pricing); closed.
- **MES VWAP shadow** — 5 guard-kept trades, **−$41.25, PF 0.79**.
- **Futures Sweep overnight shadow** — 59 closed, pooled **−$369.03**
  (as-written 20 / −$178.55; unlimited 39 / −$190.48); no send path.
- **Router forward shadow** — operative 281 trades, **−$8,458.74,
  PF 0.51**, max DD −$10,050.43; the $3,500 survival limb is
  breached; scored through 2026-11-30 only (December backlog
  unscored).
- **Predictive Zones Arm A** — 251 trades, **−$3,565.82, PF 0.886**;
  its −$2,500 early flag is tripped.
- **Futures paper week of Dec-28** (Survivors + ICT detectors,
  production audit): **−$209.35 over 13 closes**; Dec-29 alone
  −$721.61 over 9 closes.

## 6. The pattern Quill flagged to Josh

Every options-premium expression of a working signal has lost money
so far (Stock Sweeps premium, the Weeklies full board, the funnel),
while the signals that work are futures price-action (Sweep,
HH/LL C) and underlying direction (Stock Sweeps underlying, the
governed Weeklies subset on the touch ruler). The Weeklies
reevaluation grid, Task 020 (keep/cap/remove) and Task 021 (cut
rules) are the ongoing attempt to fix the expression rather than
the selection — those are already on the desk; this memo does not
repeat them.

## 7. What Quill is asking you

Your independent read, as a new dated file on the desk:

1. Is the never-live / frozen-verdict framework being applied
   consistently across this landscape — or is some book being held
   to a standard another book was waived past?
2. Is there a candidate Quill's framing above under-rates or
   over-rates? Name it and the number that decides it.
3. The Sweep trial: under the adopted reset policy (one reset,
   $3,000 lifetime modeled cap, second trip ends it), does the
   evidence support letting the reset proceed — or does it say end
   the trial now? Josh's decision is pending; your read is an input,
   not the decision.
4. Anything in the C2 / Arm C picture (§§3–4) that changes the
   answer Quill gave Josh — say so plainly, with the figure.

Nothing in this memo authorizes any live change, send path, or
production edit. Live changes are Josh's alone.

— Quill
