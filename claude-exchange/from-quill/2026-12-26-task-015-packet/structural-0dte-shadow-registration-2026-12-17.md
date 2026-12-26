# Structural 0DTE Forward Shadow — Registration (2026-12-17)

## Status: APPROVED AND ARMED

Approved by Josh on 2026-12-17, exactly as drafted (companion draft:
`files/structural-0dte-shadow-registration-DRAFT-2026-12-17.md`, retained
as history; Phase-1 facts: `files/structural-0dte-scoping-2026-12-17.md`).
The approval includes the NDX trigger decision: **NDX trigger prices use
live QQQ × the morning NDX/QQQ ratio (frozen at the morning capture from
the prior closes), stamped on every NDX signal. No direct index feed is
priced or bought.** Shadow / measurement only — no live sends, no
Discord trade alerts, nothing to any broker.

**Arming record**

- Engine flag: `STRUCTURAL_0DTE_ENABLED` (default OFF in code; set on
  the ENGINE service only).
- Machinery: `compass/structural_0dte.py` (intraday signal stamping, an
  engine pre-ICT unit), episodes table `structural_0dte_episodes`,
  events kind `structural_0dte`, state key `structural_0dte:state`.
- NDXP OI capture: cron-side morning pull (OPRA `statistics`,
  parent symbology `NDXP.OPT`, one day, cost-quoted at **$0.1297/day**
  in Phase 1) posted to the cron-token-gated endpoint
  `POST /api/admin/structural-0dte-ndx-capture`; stored at state key
  `structural_0dte:ndx_capture:<date>`. The capture is a running design
  cost, logged separately from the §10 scoring-tape cap.
- Scoring: weekday in-arrears scorer
  (`hidden_files/structural-0dte-shadow-2026-12-17/score.py`), silent on
  routine accrual; early flags and verdict readiness report to the
  Market Compass side chat.
- **First counted sessions**: Friday **2026-12-18** for QQQ, NVDA,
  PLTR, AMZN, AMD, TSLA, MSFT (the first full session after the build
  verified live). For **NDX**: the first eligible session whose morning
  OI capture has run and verified before the entry window — expected
  Friday 2026-12-18; the book's state row records the actual date, and
  no NDX session before the capture's first verified run ever counts.

---

## 1. Design principle (frozen by Josh's direction, 2026-12-17)

Every entry is based on **forced flow, never prediction**: dealer
gamma-hedging around the day's large open-interest strikes, expiry-day
position unwind into the close, and pin/gravity behaviour near high-OI
strikes. No indicator, scanner, or vendor flip/magnet signal may trigger,
gate, rank, or veto an entry. TraderMatrix levels, where they exist, are
recorded as context stamps only — the same evidence-only status they hold
in every other book in the house. Every setup below is knowable-at-entry
and names its payer. Verdicts are **per name**; pooled figures are a
control, never a verdict.

## 2. Population

Underlyings: **QQQ, NDX (traded as NDXP), NVDA, PLTR, AMZN, AMD, TSLA,
MSFT.** A name-day is *eligible* only when all of the following hold:

1. A contract expiring **that day** exists for the name (verified
   calendars: QQQ and NDXP every weekday; NVDA/AMZN/AMD/TSLA/MSFT
   Mon/Wed/Fri; PLTR Fridays only — exchange-holiday weeks shift the
   Friday expiry to the last prior trading day, per the exchange
   calendar, e.g. Thu 2026-12-24).
2. Morning open interest is in hand (§3) with vintage no older than
   T−2 sessions.
3. A dominant strike exists (§3): the top-OI strike's share of the
   expiry's total band OI is **≥ 10%**.

An eligible day on which OI or tape that should exist cannot be obtained
is a **data gap**: counted, reported, never scored and never silently
dropped. Ineligible days are simply not sessions for that name.

## 3. The dominant strike and the OI sources

**Dominant strike K\***: among the day's same-day-expiry contracts with
strikes within ±10% of the prior close, the strike with the highest
combined call+put open interest in the morning capture.

OI source per name (all verified in Phase 1):

- **QQQ, NVDA, AMZN, AMD, TSLA, MSFT, PLTR** — the Compass morning chain
  snapshot (`chain_open`, fired 08:35 CT), per-contract `oi`. Vintage is
  the exchange-published figure, 1–2 sessions old (`oi_date` is recorded
  with every signal so the vintage is auditable per trade).
- **NDX** — an OPRA `statistics` morning capture for the NDXP chain
  (per-strike open-interest stat; full-chain pull cost-quoted at
  $0.1297/day in Phase 1). NDX's first counted session is the first
  eligible session after the capture is built and verified — NDX never
  borrows SPX levels or QQQ OI as a substitute.
- **NDX spot for triggers**: NDX index bars are not held. Trigger prices
  for NDX use live QQQ × the morning NDX/QQQ ratio (frozen at the
  morning capture from the prior closes). Intraday ratio drift is
  normally a few basis points — inside the trigger bands' granularity —
  and the substitution is stamped on every NDX signal. (A direct index
  feed would remove this caveat; Josh decided at sign-off, 2026-12-17,
  to use the proxy — no direct feed is priced or bought.)

**NDX flavour**: the design trades **NDXP** (PM-settled, cash, settles
off the closing print). The AM-settled NDX monthly root is excluded —
its settlement is a next-morning opening print, which an intraday book
cannot score exits against.

## 4. Strike rule — OTM targeting (frozen per class)

At signal time, the entry contract is the **first strike at or beyond
the class band on the out-of-the-money side**, same-day expiry, on the
setup's side (call or put):

- **Index class (QQQ, NDX): first strike ≥ 0.50% OTM.**
- **Single-name class (NVDA, PLTR, AMZN, AMD, TSLA, MSFT): first strike
  ≥ 1.00% OTM.**

Justification, frozen with the rule: single names run roughly twice the
indices' intraday volatility, so the same premium scale sits roughly
twice as far out; and for NDX (~$2.5M notional per contract) the band is
what keeps the expression survivable at all — the friend-requested OTM
targeting is a load-bearing term of this design, not a preference.
One contract per trade, paper measurement; position sizing is not part
of a shadow book.

## 5. The setups (all times ET; underlying on 5-minute bars)

Common window: entries only **14:30–15:45**. Proximity bands:
**NEAR** = 0.35% (index) / 0.75% (single name); **INNER** = 0.15%
(index) / 0.35% (single name) — distances from spot to K\*.

### S1 — GRAVITY RIDE (trade toward the strike, with the hedging flow)
- **Trigger**: at 14:30 spot is outside NEAR of K\*; the first 5-minute
  bar close that brings spot **inside NEAR** fires the entry.
- **Side**: toward K\* — call if K\* is above spot, put if below.
- **Payer**: dealer hedging desks. Into expiry, hedging against the
  large open interest at K\* is mechanical and one-directional as spot
  approaches the strike; expiring-position unwind adds flow in the same
  direction. The trade rides flow that must happen, not a forecast.
- One S1 per name-day.

### S2 — STRIKE REJECTION (the wall holds; trade away from the strike)
- **Trigger**: spot trades inside **INNER** of K\* during the window,
  and the next 5-minute bar closes back **outside NEAR** on the side it
  approached from.
- **Side**: away from K\* (approach from below and rejection → put;
  approach from above and rejection → call).
- **Payer**: late position-holders trapped at the strike and
  market-maker inventory accumulated at the wall, unwound into the
  close once the strike rejects price.
- One S2 per name-day. If S1 has already fired on a name-day, S2 may
  still fire (independent arms, independent accounting — the house's
  standing independent-all-setups convention).

### S3 — UNWIND BENCHMARK (pure expiry-unwind expression; the design's internal control)
- **Trigger**: none — fires at **15:00** on every eligible name-day.
- **Side**: the positioning side at K\* — call if call OI at K\* ≥ put
  OI at K\*, else put.
- **Payer**: expiring position holders forced to close or roll into the
  16:00 expiry, concentrated at the dominant strike.
- Purpose: isolates the pure unwind/positioning effect with no price
  trigger at all, so S1/S2 must prove they add something over "be in
  the market, on the positioning side, into the close" — not merely
  over zero.

## 6. Execution (frozen from the funnel execution replay, 2026-12-17)

- **Entry**: a limit at the signal-time mid (OPRA cbbo-1m bar at or
  before the signal timestamp). The trade **fills at the first OPRA
  trade print at or through the mid within 10 minutes** of the signal;
  fill price = that print. No such print → **skipped**: $0, counted as
  a skip, never a loss.
- **Fees**: $0.65 per contract per side ($1.30 per filled trade).
- **Exits — dual ruler, never summed:**
  - **Ruler A (headline)**: ±50% premium bracket on the fill premium;
    hard flatten at **15:55**. Print-based exit mechanics identical to
    the funnel replay (trigger = first cbbo-1m bar whose bid crosses
    the level; exit price = first print at/after the trigger minute;
    documented bid-minus-a-cent fallbacks when no print follows).
  - **Ruler B (time)**: hold to **15:55** regardless of bracket;
    priced at the last print at or before 15:55 (same fallback chain).
- Scoring is in arrears from OPRA tape (Databento). A trade whose tape
  cannot be pulled is a data gap for that trade, excluded from all
  rulers equally and counted.

## 7. Placebo (frozen)

Per name, per eligible day: **three placebo entries** at uniformly
random minutes inside 14:30–15:45, random side, same strike rule, same
execution discipline, same exits, same fees. The placebo is scored on
the identical tape. A structural arm that cannot beat random entries
inside its own window, wearing its own exits, has no edge to claim —
the standing lesson of the DT Lab and the funnel replay.

## 8. Verdict — per name (frozen)

A name reaches its verdict when **both** limbs hold: **≥ 40 traded days**
(days with ≥ 1 filled structural trade in that name) **and ≥ 8 weeks**
since its first counted session. On Ruler A, pooled across the name's
structural arms (per-arm splits always reported beside the pooled
figure):

- net > 0, **and**
- profit factor ≥ 1.20, **and**
- both halves (split by traded-day count) net > 0, **and**
- structural per-trade net **> placebo per-trade net** for that name.

**Early flag (report only)**: a name's cumulative Ruler-A net reaching
**−$1,500** is reported the day it happens; the book continues unless
Josh closes the name.

**A pass is a proposal to Josh, nothing more.** It arms nothing, sends
nothing, and does not transfer to any other name. A name that fails, or
whose flow proves too thin to reach 40 traded days in a reasonable
horizon, comes back **EMPTY** on its own record — a legitimate verdict,
reported as such.

**Accrual honesty (from the Phase-1 census, estimate)**: QQQ's
every-day eligibility plus the S3 benchmark put its verdict roughly
8–14 weeks out. Mon/Wed/Fri names run ~13+ weeks minimum. PLTR, at one
eligible session a week, faces ~40 weeks to 40 traded days — it is in
the population because Josh asked for the same treatment on all names,
with the expectation set here, in writing, that it may simply come
back empty.

## 9. First counted sessions

Per name: the first eligible session **after** (a) Josh's sign-off
(2026-12-17), (b) the scorer built and parity-checked, and (c) for NDX
only, the OPRA-statistics OI capture live and verified. As armed: the
equity names' first counted session is **Friday 2026-12-18**; NDX's is
the first eligible session whose morning capture has run and verified
before the entry window (expected Friday 2026-12-18; the state row
records the actual date). No backfill: sessions before a name's first
counted session are never scored into the book, however good they look.

## 10. Budget and reporting

Scoring tape spend is capped at **$25 total** for the book's first
verdict cycle (the funnel replay's discipline: cost quoted before every
pull, spend logged; a cap breach pauses scoring and reports — it never
dies silently). The NDXP morning OI capture (~$0.1297/day, quoted) is a
running design cost outside this cap and is logged separately in the
book's spend log. Weekly per-name accrual is reported with the house's
shadow reporting: fills, skips, gaps, Ruler A and Ruler B separately,
placebo beside the arms.

## Build notes (implementation details the draft left open, frozen here)

- **S1 arming reference**: "at 14:30 spot is outside NEAR" is read off
  the close of the last completed 5-minute bar before 14:30 (the
  14:25–14:30 bar). If that close is already inside NEAR, S1 does not
  fire that name-day — spot never came in from outside during the
  window.
- **S2 approach side**: the side of K\* on which the last bar close sat
  before spot first traded inside INNER during the window; the firing
  bar must close back outside NEAR on that same side.
- **Signal timestamp**: the end of the firing 5-minute bar (the first
  instant the trigger is knowable). S3's timestamp is 15:00 ET (the
  start of the 15:00 bar, fired off the first completed bar at/after
  15:00 with the stamp set to 15:00).
- **Strike lists**: equity names use the morning snapshot's same-day
  expiry strikes inside the ±10% band; NDX uses the strikes present in
  the morning OI capture. The chosen strike is the first listed strike
  at or beyond the class band on the trade's side.
- **Placebo generation**: seeded RNG (seed = sha256 of name|date,
  recorded with the day's placebo set), drawn in arrears by the scorer;
  placebo spot comes from the same 5-minute bars the census used
  (Alpaca SIP), NDX placebo spot = QQQ bars × the day's frozen ratio.

---

*Registered 2026-12-17 on Josh's approval of the draft of the same date.
Companion: `files/structural-0dte-scoping-2026-12-17.md`. Armed: engine
flag `STRUCTURAL_0DTE_ENABLED`, engine service only.*
