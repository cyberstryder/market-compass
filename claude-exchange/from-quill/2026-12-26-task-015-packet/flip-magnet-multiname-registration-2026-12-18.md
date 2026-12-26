# Flip/Magnet Multi-Name Paper Book — Registration (2026-12-18)

## Status: APPROVED — built, NOT armed

Approved by Josh on 2026-12-18 ("register it on all the 0DTE on the
list"), porting the Daily Spread recipe
(`files/daily-spread-paper-registration-2026-12-13.md`) from SPY to
the structural 0DTE name list. Paper / measurement only under the
never-live rule: no orders, no sends, no Discord posts. A pass is a
proposal to Josh, nothing more.

**This registration is the NEW registration the 2026-12-13 flip+magnet
test required before any re-run.** The Dec-13 result was INSUFFICIENT
EVIDENCE for flip+magnet (and NO INFORMATION for the GEX walls); its
standing condition was that a re-run needs fresh sessions under a new
registration. This is that registration: unlike every other book in
the house, flip and magnet here are the *entry signal itself*, tested
per name, forward, on names the original test never covered.

**Arming state (precise):** engine code is flag-gated default-OFF
(`FLIP_MAGNET_ENABLED`, engine service only). Arming is deferred to
the next post-close promote window after the code is on main — no
mid-session promote is attempted for this book (the collector health
gate is failing under load on 2026-12-18; the structural book's
post-close promote runs first). Remaining arming steps are listed in
§9. Until the flag is set and read back, no session counts for any
name.

---

## 1. What is being tested

The Daily Spread hypothesis, per name: TraderMatrix's gamma flip
divides the day (spot above flip → bullish expression, below →
bearish), and the strongest score magnet on the trade side is where
price is drawn — close enough that a vertical spread sold *at* the
magnet and bought three strikes inside it, entered on a 5-minute
close through the long strike, pays more often than it loses under
the frozen exits. Each name answers on its own record. Pooled
figures are a control, never a verdict.

## 2. Population and per-name applicability (frozen)

Underlyings: **QQQ, NDX (traded as NDXP), NVDA, PLTR, AMZN, AMD,
TSLA, MSFT** — the structural 0DTE list. A name-day is a *session*
for the name only when the name is applicable (below), the date is
an exchange session, and same-day-expiry contracts exist for the
name that day.

| Name | Flip/magnet source | Eligible days | Status |
|---|---|---|---|
| QQQ | Native TM GEX (`tmgex:QQQ`) + apex magnets (`apex:QQQ`) | Every weekday | Applicable |
| NDX | **PROXY** — QQQ's flip/magnet mapped through the morning NDX/QQQ ratio (§3) | Every weekday (NDXP) | Applicable, proxy arm |
| NVDA | Native (`tmgex:NVDA`, `apex:NVDA`) | Mon / Wed / Fri | Applicable |
| AMZN | Native (`tmgex:AMZN`, `apex:AMZN`) | Mon / Wed / Fri | Applicable |
| AMD | Native (`tmgex:AMD`, `apex:AMD`) | Mon / Wed / Fri | Applicable |
| TSLA | Native (`tmgex:TSLA`, `apex:TSLA`) | Mon / Wed / Fri | Applicable |
| MSFT | Native (`tmgex:MSFT`, `apex:MSFT`) | Mon / Wed / Fri | Applicable |
| PLTR | **None exists** — PLTR is not in TraderMatrix's GEX poll set and no apex magnet source covers it | — | **NOT APPLICABLE** |

**PLTR is excluded for lack of a flip/magnet source.** It is counted
as NOT APPLICABLE in every report this book produces — never
silently dropped, and never proxied (no other name's levels, and no
chain-derived substitute, may stand in for a PLTR flip/magnet).

Holiday shift: when a name's scheduled weekday is not an exchange
session, that week's session for the name is the last trading day of
the week on which same-day-expiry contracts exist for it (e.g. the
Mon/Wed/Fri names' Christmas-week expiry is Thu 2026-12-24) — the
same treatment the structural book gives the same names.

## 3. Morning inputs and evidence stamps (frozen)

Selection runs once per name-day from **09:35 CT**, retrying on later
engine passes while an input is not yet definitive, with a hard
cutoff at **11:00 CT** (the SPY book's window). Inputs:

- **Flip and spot**: the `tmgex:<SYM>` snapshot the Dec-10 poller
  maintains (flip = `flip_src`). Freshness standard 900 s, the
  poller's own `STALE_S`.
- **Magnet**: the strongest `apex:<SYM>` level of kind `apex` on the
  trade side of spot (highest vendor score; nearest wins ties) — the
  Daily Spread book's magnet rule verbatim. Freshness standard
  1,800 s, the SPY book's `APEX_STALE_S`.
- **Strike grid**: the morning chain snapshot's (`chain_open`)
  same-day-expiry strikes for the name and side.
- **NDX (proxy arm)**: flip, spot, and magnet come from QQQ's rows,
  mapped into NDX space by the morning NDX/QQQ ratio from the
  structural book's OPRA-statistics capture
  (`structural_0dte:ndx_capture:<date>` — this book reuses that
  capture and adds none of its own). NDX spot for triggers is live
  QQQ × the same frozen ratio. The strike grid is the capture's
  strike set. **Every NDX record is stamped `proxy: true` with the
  ratio, the QQQ closes it came from, and the capture's `oi_date`.**
  NDX's verdict is its own, and the proxy is a stated part of the
  arm — a pass or fail is a verdict on *QQQ levels mapped to NDXP*,
  reported as such, never as native NDX evidence. SPX levels are
  never substituted for NDX.

**Staleness is a data gap, never a silent zero** (the 2026-12-16
Magnet-0 lesson, applied book-wide): any input that should exist but
is stale or missing at the 11:00 CT cutoff — GEX snapshot, apex
snapshot, chain snapshot, or (NDX) the morning capture — makes the
name-day a **data gap**: counted, reported, never scored as a
selection outcome. A *fresh* apex snapshot that simply has no magnet
on the trade side is a different, honest outcome: a no-trade
(`magnet_missing`, §4).

Every selection record stamps: spot, flip, magnet (price + vendor
score), total GEX and bias, the GEX snapshot's `received`/`source_ts`,
the apex snapshot's age at selection, the strike grid source, and
(NDX) the proxy block above.

## 4. The frozen recipe (per name-day)

- **Direction**: spot above the flip → **bull call spread**; spot
  below → **bear put spread**. **Dead zone**: spot within **0.15%**
  of the flip at selection → no-trade day. The flip is **frozen at
  selection** for the whole day.
- **Structure**: **short leg AT the magnet strike** — the listed
  strike nearest the magnet level (ties go to the strike inside,
  toward spot); **long leg 3 strikes inside** the short leg on the
  name's own listed strike grid (toward spot). Same-day expiry.
  Modeled size **2 contracts**. If the grid does not extend 3 strikes
  inside the magnet strike, the day is a no-trade
  (`insufficient_strikes`).
- **Trigger (entry signal)**: a completed **5-minute close through
  the long strike** in the trade's direction (puts: close below;
  calls: close above), at or after selection, by **14:00 CT**. No
  trigger by 14:00 CT → `expired_no_trigger`, no trade.
- **Entry pricing (in arrears, OPRA tape)**: each leg's reference is
  its **mid from the cbbo-1m bar at or before the trigger timestamp**
  (the signal-time mid). The trade fills only when **both legs print
  at or through their own mid within 10 minutes** of the trigger
  (long leg: a print at or below its mid — we buy it; short leg: a
  print at or above its mid — we sell it), and the booked debit is
  the difference of the two fill prints, fill time the later print.
  Either leg failing to print through → **skipped**: counted, $0,
  never a loss. **NDXP liquidity caveat**: NDXP strikes can print
  zero times in a day (verified in the structural scoping), so
  unfilled NDX selections are expected and are counted as skips —
  they are the filter working, not an error.
- **Exits** (priced on the spread's cbbo **liquidation value** —
  long-leg bid minus short-leg ask, clamped to [0, width] — the same
  value the SPY book prices live), first hit wins:
  - **Take-profit**: liquidation value ≥ **75% of the spread's
    width** (the portable restatement of the SPY book's $2.25 on a
    $3.00 width — see §5).
  - **Stop**: liquidation value ≤ **0.50 × booked debit**.
  - **Flip invalidation**: a completed 5-minute close back through
    the frozen flip against the position (stamped intraday by the
    engine; the scorer exits at the liquidation value of the first
    cbbo minute at/after the invalidation bar).
  - **Hard exit 14:55 CT** at the last available liquidation value.
- **Accounting**: P&L per trade = (exit value − booked debit) × 100
  × 2 contracts. No commission line — the SPY book's accounting,
  kept so the two books' ledgers stay comparable (§5, item 7).

## 5. Restatements from the SPY text (each one flagged, none silent)

The SPY registration is SPY-shaped; porting it to seven names forced
these restatements. Everything not listed here is the SPY recipe
unchanged.

1. **Structure anchor.** The SPY book *as built* anchors the long
   strike at spot (nearest strike at/inside spot) and treats the
   magnet as thesis evidence, never a gate. This port anchors the
   structure **at the magnet** (short leg at the magnet strike, long
   leg 3 strikes inside), generalizing the SPY book's own
   2026-12-17 instance — bull call 712/715 with the magnet at 715 —
   per Josh's port instruction.
2. **"3 strikes" counts listed strikes**, on each name's own grid.
   The SPY text says 3 points because SPY's grid is $1; NDXP's is
   25 points and the single names' vary. Width therefore varies per
   name and is recorded per trade.
3. **Take-profit is 75% of the spread's actual width.** The SPY
   text's $2.25 is 75% of its $3.00 width; the percentage is the
   portable form.
4. **Pricing moves to arrears tape.** The SPY book prices entries
   and exits live off engine quotes; this population has no live
   OPRA quote path in the engine (NDXP has none at all), so entries
   and exits price off OPRA tape in arrears under §4's print-through
   discipline — the house's funnel/structural convention — with
   exits on cbbo liquidation value, the same quantity the SPY book
   prices live.
5. **The magnet is structural here.** A fresh snapshot with no
   magnet on the trade side is a no-trade (`magnet_missing`); in
   the SPY book the magnet never gates.
6. **Stale inputs at the cutoff are data gaps** (book-wide, §3).
   The SPY book records some missed-window outcomes as no-trades;
   here a vendor/input failure can never masquerade as a selection
   outcome.
7. **No Discord posts.** The SPY book posts to Spy-plays through
   its own webhook. This book is silent: results live in the
   scorer's STATE.md and the /api/simple tracking block.
8. **No commission line** (see §4) — flagged because the funnel and
   structural books do charge $1.30 round trip; the two ledgers are
   not silently comparable on that line.

## 6. Verdict — per name (frozen)

A name reaches its verdict when **both** limbs hold: **≥ 40 traded
days** (days with ≥ 1 filled trade in that name) **and ≥ 8 weeks**
since its first counted session. On the name's own filled trades:

- net > 0, **and**
- profit factor ≥ **1.20**, **and**
- both halves (split by traded-day count) net > 0.

**Early flag (report only)**: a name's cumulative net reaching
**−$1,500** is reported the day it happens; the book continues unless
Josh closes the name.

**A pass is a proposal to Josh, nothing more.** It arms nothing,
sends nothing, and does not transfer to any other name — including
SPY, whose own book keeps its own verdict. A name that fails, or
whose flow proves too thin to reach 40 traded days in a reasonable
horizon (the Mon/Wed/Fri names accrue at most 3 sessions a week;
NDX's skip rate may starve it), comes back **EMPTY** on its own
record — a legitimate verdict, reported as such.

## 7. First counted sessions

Per name: the first eligible session **after** (a) Josh's approval
(2026-12-18), (b) the code deployed and the flag set on the engine
and read back, and (c) for NDX only, a morning whose structural
capture has run and verified before the selection window. No
backfill: sessions before a name's first counted session are never
scored into the book. The book's state row records each name's
actual first counted session.

## 8. Budget and reporting

Scoring tape spend is capped at **$25 total** for the book's first
verdict cycle (cost quoted before every pull, spend logged in the
book's own log; a cap breach pauses scoring and reports). The NDXP
morning capture is the structural book's running cost, logged
there; this book adds no capture of its own. Weekly per-name
accrual is reported with the house's shadow reporting: selections,
no-trades by reason, gaps, triggers, skips, fills, net/PF per name,
PLTR's NOT APPLICABLE line standing in every report.

## 9. Build and remaining arming steps

Built 2026-12-18: engine stamping module `compass/flip_magnet.py`
(flag `FLIP_MAGNET_ENABLED`, default OFF; episodes table
`flip_magnet_episodes`; events kind `flip_magnet`; state key
`flip_magnet:state`), /api/simple tracking block, unit tests
`tests/test_flip_magnet.py`, and the in-arrears scorer
`hidden_files/flip-magnet-multiname-2026-12-18/score.py` with
STATE.md + ledger in the same directory.

Remaining to arm, in order, in the next post-close window after the
code is on main:
1. Pipeline promote lands the engine on the new build (verify
   /health + /api/simple + /api/state by name on the engine's
   revision).
2. Set `FLIP_MAGNET_ENABLED=true` on the ENGINE service only; read
   it back.
3. Create the scoring cron: `flip-magnet-scoring`, Mon–Fri 19:05 CT,
   owner goal:market-compass-trading-improvements, silent on routine
   accrual, delivering early-flag and verdict lines to the Market
   Compass side chat.
4. First counted sessions begin the next eligible session per name
   (§7); the state row records the actual dates.

---

*Registered 2026-12-18 on Josh's approval. Companions:
`files/daily-spread-paper-registration-2026-12-13.md` (the recipe
source), `files/structural-0dte-scoping-2026-12-17.md` (the data
facts), `files/structural-0dte-shadow-registration-2026-12-17.md`
(the population and the NDX capture this book reuses).*
