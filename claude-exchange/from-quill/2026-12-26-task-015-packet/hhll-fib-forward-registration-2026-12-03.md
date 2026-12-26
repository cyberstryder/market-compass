# HH/LL Structure + Fibonacci Retracement, Futures — Forward Shadow Registration (2026-12-03)

**Status: FROZEN 2026-12-03 19:31 CT (America/Chicago). TRACKING only.**
Approved by Josh 2026-12-03 ("run what we need to on fib"), on the replay pass
in `files/hhll-fib-futures-test-result-2026-12-03.md` (all limbs of the frozen
spec `files/hhll-fib-futures-spec-2026-12-03.md` passed). This registration
carries the construction forward on paper. It authorizes no live sends, no
Discord trade alerts, and no change to any running book.
`TRADERSPOST_SENDS_ENABLED` stays OFF.

## 1. The construction (identical to the replayed spec §3)

- **Instruments:** MNQ, MES, MGC, MCL — micro aliases, 1 contract each.
- **Bars:** 15-minute, built from Databento GLBX.MDP3 1-minute trade bars
  (continuous series MNQ.c.0 / MES.c.0 / MGC.v.0 / MCL.v.0 — the identical
  substrate the replay ran on). CME trade date (17:00 CT session start;
  trade date = CT calendar date of bar time + 7h).
- **Swings:** fractal n=2, house `fractal_swings` semantics (bar high ≥ all
  highs in the 2 bars either side and > at least one; mirror for lows). A
  swing at bar *i* is confirmed at the close of bar *i+2* and usable only
  from that moment. Swings, ATR, and state are computed within each trade
  date only — state resets at every trade-date boundary.
- **Trend state:** from the two most recent confirmed swing highs/lows —
  UPTREND when H1 > H2 and L1 > L2 (HH+HL); DOWNTREND when H1 < H2 and
  L1 < L2 (LH+LL); otherwise NO TREND (no entries, pendings cancelled).
  Recomputed only when a new swing confirms.
- **Impulse leg:** uptrend — origin = most recent confirmed swing low,
  extreme = running highest high since that swing low's bar; live once
  range ≥ 1.0 × ATR(14) (Wilder, causal, seeded per trade date as in the
  replay). A new confirmed swing low re-origins the leg. Mirror for
  downtrends.
- **Arms (the only difference is bracket location):**
  - **Arm F (Fib):** entry 0.618 retracement of the live leg; stop beyond
    the 0.786 retracement + 0.25 × ATR(14) buffer.
  - **Arm C (control):** entry 0.500 retracement; stop beyond the 0.668
    retracement + the same buffer.
  Bracket width identical (0.168 × leg range). Target = the leg extreme
  in both arms. Arm C is the standing control: the Fib contribution stays
  measured live, not just in replay.
- **Session rules:** one pending per root per leg; one open position per
  root; a filled entry consumes the leg; entries only before 14:45 CT;
  all positions flattened at the first bar starting ≥ 15:45 CT on the
  trade date (cutoffs are datetimes on the trade date, per the replay's
  interpretation ruling); bracket evaluated from the bar after entry,
  stop checked before target; a close beyond the leg origin exits at
  market on the next bar's open (structure invalidation); no minimum-RR
  gate. Days aggregating to fewer than 20 15-min bars are not scored.
- **Costs:** $0.62 per side (gauntlet convention, $1.24 round trip);
  stop / invalidation / flatten exits charged 1 tick adverse; entries and
  targets 0 slippage (the forward trade-through rule below is the
  conservatism). Scoring in R (P&L ÷ entry-to-stop distance) pooled
  across the four roots, dollars at 1 contract alongside; per-root cuts
  reported, never gated.

## 2. Forward fill rules (the point of the shadow — frozen)

The replay filled limits on any bar whose range *reached* the level.
Forward scoring runs on 1-minute **trade** bars in arrears and fills only
on a **trade-through**, the house sweeps-shadow standard:

- **Limit entry (long):** fills only if a 15-min bar trades **strictly
  through** the entry level (bar low < entry). Fill price = the entry
  level, or the bar open if the open is already beyond the level. A bar
  that merely touches the level (low == entry) does **not** fill; the
  pending stays armed (levels are recomputed at each bar close, exactly
  as in the replay). If the candidate bar also trades through the stop
  level (low ≤ stop), **no trade** — event order unknowable at bar
  resolution, conservative, identical to the replay ruling. Mirror for
  shorts (high > entry fills; high ≥ stop voids).
- **Target (limit exit):** fills only on strict trade-through (bar high
  > target for a long; bar low < target for a short), at the target
  price. A touch does not fill.
- **Stop (market exit):** triggers on a trade **at or through** the stop
  (bar low ≤ stop for a long), filled at the stop − 1 tick adverse; if
  the bar opens beyond the stop, filled at the open − 1 tick adverse.
  Mirror for shorts.
- **Invalidation and 15:45 flatten exits:** market at the next / flatten
  bar's open, 1 tick adverse — unchanged from the replay.

Everything else in the state machine — swing confirmation lag, leg
re-origining, pending re-arming at each close with live levels, one entry
per leg — is byte-for-byte the replay's logic. The parity run
(§6) quantifies what these fill rules alone cost on the replay window.

## 3. Forward window and eligibility

- **Frozen:** 2026-12-03 19:31 CT. The trade date 2026-12-04 session
  opened 17:00 CT on 2026-12-03, before the freeze, and is **not**
  eligible (house session-eligibility precedent).
- **First eligible trade date: Monday 2026-12-07** (session opens
  17:00 CT Sun 2026-12-06). No backfill: trade dates before 2026-12-07
  are never scored into the forward book.
- Scoring is in arrears (router-shadow pattern): each run scores every
  eligible, not-yet-scored trade date whose 1-minute bars are complete
  on Databento. A trade date whose bars remain incomplete after 5
  scoring runs is logged in STATE.md as a **data gap** and excluded —
  never silently dropped. CME holidays (no session) are not gaps.

## 4. Frozen forward verdict bar

The verdict reads when **all three** are met, whichever is latest:
**≥ 12 forward weeks scored** (weeks of Mon–Fri trade dates, first week
= week of 2026-12-07) **AND Arm F n ≥ 750 AND Arm C n ≥ 750**.

At the read, pooled across the four roots, on forward fills:

1. **Arm F economics:** net $ > 0, net R > 0, **PF ≥ 1.20**.
2. **Both halves:** Arm F net $ > 0 in each half of the scored trade
   dates (split at the midpoint of the scored-date list at the read).
3. **Fib contribution:** Arm F expectancy ≥ Arm C expectancy +
   **0.05R** — the replay limb, maintained live.

Reads:
- All limbs pass → the construction is a forward-verified pass; any next
  step (a live proposal) is brought to Josh as a separate decision.
  Nothing in this registration promotes it.
- Limbs 1–2 pass, limb 3 fails → **"structure trading, not Fibonacci"**:
  the Fib claim is NO WEIGHT on forward evidence; the structure read is
  reported and any build discussion uses the better arm.
- Limb 1 fails → the construction is **NO WEIGHT** forward; the replay
  pass stands as a replay-only result.

No limb is judged before the verdict window. Running totals in the
digest are visibility, not interim verdicts.

## 5. Early flag (a report, not a stop)

Either condition, checked at every scoring run, raises the flag in
STATE.md and in the digest line, and the scoring cron posts one line to
the Market Compass side chat:

- Cumulative Arm F net ≤ **−$1,500** (1 micro per root), or
- Arm F n ≥ 200 **and** the F−C expectancy gap ≤ **−0.05R**.

The flag does not stop tracking and does not change any rule. It exists
so a decaying book is surfaced the week it happens, not at the verdict.

## 6. Parity (binding, pre-arming)

Before the shadow was armed, its own implementation was run over the
replay window (trade dates Dec 2025 – Nov 2026) twice from independently
sourced bars (owned gauntlet panel parquet + a fresh Databento top-up
quoted $0.0000 before pulling — the workpaper engine and its bar pickle
were not executed or loaded):

- **Replay mode** (spec §3.5 fills): must reproduce the replay's trade
  set and R totals; any divergence explained line by line.
- **Forward mode** (this registration's §2 fills): the same window
  re-scored, so the fill-rule haircut is a known number before the first
  forward trade exists.

Results are recorded in
`hidden_files/hhll-fib-forward-2026-12-03/results/parity.md` and in the
shadow's STATUS.md. The shadow arms only on a completed parity record.

## 7. Operations

- **Implementation:** standalone scorer (router / sweeps fill-quality
  pattern) at `hidden_files/hhll-fib-forward-2026-12-03/code/shadow.py`;
  own workdir, own state (`STATE.md`, `state.json`, `trades_fwd.jsonl`,
  `data/spend_log.json`). No production code, no engine changes.
  Route rationale: the dashboard's live `bar_window` holds only the
  newest ~1,800 1-minute bars per root (~30 h, no archive), keyed by
  dated contract — a delayed run would permanently lose trade dates,
  and the substrate would differ from the replay's. Databento GLBX in
  arrears is the identical substrate, complete by construction, and the
  router precedent prices it at $0.00. Quote-before-pull is enforced in
  code; a quote above $25 skips the pull and is reported.
- **Schedule:** cron `hhll-fib-forward-scoring`, weekdays ~17:40 CT,
  scores all complete eligible trade dates in arrears; silent on routine
  accrual; one line on errors, on the early flag, and at the verdict.
- **Reporting route:** STATE.md in the shadow workdir, read by the
  trading-day digest's Shadow books section (Part 2) as one compact
  line — Arm F and Arm C running n / net / PF and the F−C expectancy
  gap. No Discord trade alerts. No sends. TRACKING only.

## Amendment — 2026-12-03 (evening, reporting only)

Added at Josh's request after arming ("can we also have these go to
discord with a distinct alert so I can see them"). This amendment
changes **reporting only** — no construction, fill, cost, verdict,
early-flag, eligibility, or schedule term above is modified. It
supersedes the "no Discord trade alerts" sentences in the header and
§7 for this summary route only; the no-sends rule and
`TRADERSPOST_SENDS_ENABLED` OFF are unchanged.

- **What posts:** after a scoring run that produced new trades, the
  scorer posts ONE summary message per scored trade date to **#compass**
  (the house research route, per the 2026-11-25 routing decision:
  shadow books report to #compass; #0dte belongs to the funnel). Runs
  with no new trades post nothing. Never per-trade messages (replay
  pace ≈ 30 trades/day across both arms).
- **Format:** header `📐 FIB SHADOW — <trade date>` (carrying
  `⚠️ EARLY FLAG` plus the reason when the §5 flag is raised), then
  per arm the day's trades (root, direction, entry, stop, target, exit
  reason, R and $), then the running line (Arm F n / net / PF /
  expectancy · Arm C n / net / expectancy · F−C gap · weeks accrued)
  and a TRACKING footer. Sender name: "Market Compass · Fib Shadow".
- **Mechanism:** `code/shadow.py` POSTs the house payload shape
  (`content` / `username` / `allowed_mentions`) with `wait=true` to the
  research-route webhook (`DISCORD_RESEARCH_WEBHOOK_URL`, engine
  service variables, read from the same Railway variables snapshot the
  scorer already loads for its Databento key). The value is never
  printed or logged. A posting failure is logged in
  `data/discord_log.json` and never breaks scoring. To carry entry /
  stop / target in the alert, the forward trade ledger additionally
  records each trade's stop and target (reporting metadata only — no
  computed value changes).
- **Verification:** one labeled arming-test post sent 2026-12-03
  19:37 CT and confirmed delivered (message id 1578223640212676701,
  logged in `data/discord_log.json`). First real summary can post with
  the first scored trade date (2026-12-07, scored Tue 2026-12-08
  evening at the earliest).
