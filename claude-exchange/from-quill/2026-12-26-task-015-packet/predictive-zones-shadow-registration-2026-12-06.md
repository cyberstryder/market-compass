# Predictive Zones Shadow Book — Registration (FROZEN 2026-12-06)

**Commission (Josh, 2026-12-06 20:35 CT):** "ok well build what you think
will help." This book runs Josh's own method — the trigger logic of his
TradingView indicator **"Zero-Lag Predictive Zones"**
(`files/zero-lag-predictive-zones.pine`, pasted by Josh 2026-12-06) plus his
own trade management, read off his 2026-12-06 Tradovate fills — as a live
forward **shadow book** in the engine. It watches all sessions, including
the overnight and Sunday Globex hours when Josh is not awake, and
accumulates the verdict. **TRACKING only: no orders, no TradersPost sends,
the send gate stays OFF.** Josh's amendment of 2026-12-06 20:33 CT ("I also
quit early, you'd have to factor that in as well") is built in as Arm C's
frozen mechanics and the early-quit accounting.

**Amendment folded in at freeze (2026-12-06, before this book's first
scan):** the Part 2 backtest of the same port
(`files/sunday-rejection-variant-result-2026-12-06.md`, registration
`files/sunday-rejection-variant-registration-2026-12-06.md` incl. its
20:33 CT amendment) landed before this build shipped. Its findings are
cited below as prior evidence; the forward accrual registered here is the
decision instrument and the frozen limbs below bind regardless.

## Instruments and timeframe

- **MES.c.0, MNQ.c.0, MGC.v.0** (micros; `instruments.future_spec`:
  MES $5/pt, MNQ $2/pt, MGC $10/pt, fee $1.50/side).
- Triggers evaluate on **15-min bars** (Josh's chart timeframe),
  clock-aligned CT :00/:15/:30/:45 buckets aggregated from the engine's
  1-min bar feed; empty buckets produce no bar, as on TradingView.
  Exits walk on **1-min bars**.
- **All sessions**, including overnight and Sunday Globex. No RTH-only
  gate: tonight's trade happened Sunday evening, and the overnight hours
  are the point of the book.

## Triggers — Pine Section 7, ported exactly

Constructions follow the Part 2 registration verbatim, so the forward
book and the backtest are the same system:

- **Trading day / PDH / PDL:** a "D" bar is one CME trading day (repo
  label via `futures_session`: 17:00 CT open, 16:00 CT close cap).
  PDH/PDL for a trigger bar = high/low of the most recent *completed*
  trading day before the bar's own day, accumulated from the 1-min tape.
  **Plainly stated: the script's PDH is the prior FULL-day high — on
  2026-12-06 that was Friday's 7420.50, and tonight's 7331.00 top never
  came within 89.5 points of it, so no PDH sweep was possible tonight.**
  The book ports the script as written. Session-level sweeps (e.g. the
  7322.0 NY-PM high turtle soup faded tonight) remain the existing
  turtle-soup detector's territory and are **not** duplicated here.
- **VWAP:** `ta.vwap(hlc3, timeframe.change("D"), 2.0)` as TV computes
  it: anchored at each new D bar, source hlc3, cumulative over the
  trigger-timeframe (15-min) bars of the anchor day, stdev =
  sqrt(E[x²] − E[x]²) volume-weighted; bands ±2.0 SD. Values at a
  trigger bar include that bar. If the anchor day has no volume yet,
  the VWAP family cannot fire.
- **ATR(14)** for FVG displacement and Arm C2: Pine `ta.atr` (Wilder
  RMA, SMA-seeded) on 15-min bars.

Entry families (a completed 15-min bar printing any of these is a
candidate entry; entry = that bar's close, entry time = bar close time):

1. **PDH sweep (short):** `high > PDH and close < PDH`.
   **PDL sweep (long):** `low < PDL and close > PDL`.
2. **VWAP +2SD reject (short):** `high >= VWAP_U2 and close < VWAP_U2
   and close < open`. **VWAP −2SD bounce (long):** mirrored.
3. **Golden-zone (Section 7.1 + Section 3), its own family:** swing
   from the trailing 100 bars incl. current (partial window, as Pine):
   `hi = highest(high)`, `lo = lowest(low)`; `is_up_swing` per Pine
   offsets (the low older than the high ⇒ up swing). Zone = 0.618–0.65
   retracement. **GZ bear reject (short):** not up-swing,
   `gz_bot <= high <= gz_top`, `close < open`, upper wick
   `(high − max(open,close)) > 0.35 × range`. **GZ bull bounce:**
   mirrored.

**FVG/OB zones (Section 4) are NOT entry triggers.** They feed the
confluence flag only, with the Part 2 construction: bull FVG
`low > high[2] and (close[1] − open[1]) > 0.45 × ATR(14)`, zone =
[high[2], low]; bear mirrored; OB add-on when the FVG's bar[2] is an
opposing candle (zone = bar[2]'s range). Per-bar order follows the
script: zone creation on the bar, confluence snapshot, then fill check
(bull zone dies on a close below its bottom; bear on a close above its
top); at most **6 active zones**, oldest dropped.

**Confluence flag:** on each entry, count distinct components among
{sweep, VWAP-wall, opposing-zone touch} present on the entry bar or the
bar immediately before it. Opposing-zone touch: for a short, an active
bear FVG/OB zone whose [bottom, top] intersects the bar's [low, high];
for a long, an active bull zone intersected. **Confluence subset =
entries with ≥ 2 components**, reported separately, never gated.
Golden-zone is not a confluence component; GZ-coincident entries are
flagged separately.

## Trade mechanics (frozen)

- **Stop (all arms):** beyond the trigger bar's extreme + the book's
  own buffer — short stop = bar high + buffer, long stop = bar low −
  buffer, buffer = `BUFFER_MULT_DEFAULT (2.0) × sweep_ticks`, where
  `sweep_ticks = max(tick, 0.3 × ATR14)` and ATR14 is
  `turtle_soup._atr` (mean of the last 14 true ranges) on 15-min bars
  at the entry bar. R = |entry − initial stop|.
- **Session gate:** entry time must be inside an open session and
  before that session's `flatten_at` (`futures_session(entry_time)`:
  15:45 CT of the trading day). All arms flatten at `flatten_at` if
  still open (live-walk convention: the first 1-min bar at/after
  `flatten_at` closes any open arm at the previous bar's close; if the
  bar stream gaps past `flatten_at`, the exit is the first available
  bar's open, flagged `data_gap` and excluded from scored stats, per
  house rule).
- **Position semantics:** per symbol, one open trade-set at a time
  (all arms share the entry); a trigger printing while a trade-set is
  open is counted as suppressed, never booked. After the trade-set
  fully resolves, a **15-minute cooldown** applies. A bar printing
  families of *both* directions is a conflict: skipped and counted.
- **P&L:** the book's formula, 2 contracts:
  `(exit − entry) × direction × multiplier × 2 − 2 × fee × 2`
  (`instruments.future_spec`). Exit walk on 1-min bars from the first
  bar starting at/after the entry time; **stop wins intrabar** (the
  book's convention); trail moves computed from a bar take effect on
  the next bar.

## Exit arms — parallel on identical entries, all scored, none gated

- **Arm A — VWAP magnet:** target = the session VWAP value at the
  entry bar; hard initial stop; flatten backstop. An entry whose
  VWAP target is not strictly beyond the entry in the trade direction
  is **excluded from Arm A** and counted (the Part 2 rule).
- **Arm C — Josh's management (THE HEADLINE ARM).** Frozen from his
  2026-12-06 fills (Tradovate export, 5 × MESZ6 per trade; T1 long
  7289.75 → stop 7283.75, −$150.00, never trailed; T2 short 7272.00,
  stop trailed once at +1m43s to lock +4.25 pts after confirmed MFE
  0.49R, exited on the trail @ 7268.00, +$100.00; T3 long 7281.75,
  stop trailed once at +2m46s to lock +7.50 pts after confirmed MFE
  0.79R, exited on the trail @ 7289.25, +$187.50; session net
  +$109.30): hard stop placed with the entry, **no take-profit order
  ever**, and **one trail step**: when running favorable excursion on
  the 1-min walk reaches **0.5 × R**, the stop moves once to
  **entry + 0.5 × R in the profit direction** (locks half the initial
  risk), effective from the next 1-min bar; it never moves again.
  Exits: initial stop, trailed stop, or session flatten. (The
  "~1× risk" shorthand in the original build brief is superseded by
  the fill evidence, exactly as the Part 2 amendment states: a 1.0R
  trigger would have fired on neither winning fill.)
- **Arm C2 — adaptive trail (scored, not headline):** same entries,
  initial stop, no take-profit, flatten. Activation: running
  favorable excursion ≥ **1.0 × ATR(14)** (Wilder, 15-min, at the
  entry bar). Offset: the stop trails the running favorable extreme
  at a distance of **max(book buffer, 0.5 × ATR(14))**, ratcheting
  bar by bar, effective the next 1-min bar, never moving adversely.
  Before activation the initial hard stop governs. (Part 2 found C2
  loses to C on all three symbols; it stays in the book so the
  forward record prices the adaptive idea on live accrual too.)

## Early-quit accounting (frozen)

For every trade, after each arm's exit the 1-min walk continues to
the session flatten, recording per arm: the post-exit favorable
extreme (points beyond the exit) and adverse extreme. For Arm C
additionally: whether price subsequently touched Arm A's VWAP target
or the trade's **original initial stop** (a touch of the last = the
early quit protected a full loss). The readout reports, for Arm C:
trades, % touching the original stop after exit vs % touching the
target, points left on the table vs points of loss avoided, and
Arm C net/PF minus Arm A net/PF on identical entries.

## Prior evidence (Part 2 backtest, 2026-10-26 → 2026-12-06, cited)

Arm C, 15-min primary, achievable entries — MES: n 194, **−$4,693.42,
PF 0.725** (H1 −$239.28 / H2 −$4,454.14). MNQ: n 177, **−$4,875.81,
PF 0.856** (H1 +$1,269.49 / H2 −$6,145.30). MGC: n 179, **+$2,543.83,
PF 1.151** (H1 −$1,361.05 / H2 +$3,904.88) — the only positive 15-min
cell in the study, failing the limbs on PF and H1. MGC Arm C on the
1-min sensitivity: n 418, **+$3,501.67, PF 1.267, both halves
positive** — the only both-halves-positive cell anywhere in the study.
On identical entries Arm C beat both target arms on all three symbols
(MES +$1,029.91 vs A / +$3,594.81 vs B; MNQ +$5,248.27 / +$3,116.42;
MGC +$1,278.31 / +$4,575.08), and the early-quit accounting showed
price hitting the original stop after Josh's-style exit in ~75% of
trades (145/194 MES, 135/177 MNQ, 132/179 MGC) vs the target in
~21–23%: **his exits are validated; the entries are the weak link.**
No Part 2 cell earned a forward-shadow proposal under its limbs. This
book is built anyway, on Josh's direct commission: the forward
accrual — live, all-session, on the production feed — is the decision
instrument, and the limbs below bind its read.

## Verdict (frozen)

Per arm, pooled across the three symbols (per-symbol splits reported
alongside), at **≥ 40 scored trades AND ≥ 8 weeks** from first arming:
**net > 0 AND PF ≥ 1.20 AND both halves positive** (halves split by
exit order). **Early flag:** cumulative net ≤ **−$2,500** on any arm
after 20 scored trades. The confluence subset (≥ 2 stacked
components) is read separately at the same bar. `data_gap` records
are excluded from scored stats (house rule). Forward-only: no
backfill — the first eligible trigger is the first 15-min bar closing
after the book's first armed scan, recorded on the status row as
`first_armed_date`.

## Cards and readout

- One **TRACKING** entry card per trade-set and one close card per
  trade-set (all arms' outcomes) to the ICT futures Discord channel
  (the `ict_push` outbox/webhook), marked TRACKING, carrying trigger
  families, confluence count, entry/stop, and arm states on close.
  Display copy only: a failed or rejected post never blocks, delays,
  or alters a record; the delivery outcome is recorded on the record.
- `/api/simple` carries a `predictive_zones` tracking block whose
  `enabled` sources from the engine-written `predictive_zones:status`
  row with a 300 s freshness bound — never from the dashboard
  process's own Config (the flag lives on the engine service only).
- Failure isolation: the scan runs as its own pre-ICT unit in its own
  transaction (`_pre_ict_unit`); a fault in this book cannot touch
  the tick's other sections, and its health is written through
  `Store.health()`.

**Flag:** `PREDICTIVE_ZONES_ENABLED` (default OFF), set true on the
engine service only once this registration is frozen and the build is
production-verified.

## Amendment 2 — entry-fix gauntlet folded in (2026-12-06, before first scan)

The entry-fix gauntlet (`files/predictive-entry-fix-registration-2026-12-06.md`,
result `files/predictive-entry-fix-result-2026-12-06.md`) tested three
frozen entry variants against the as-is entries under Arm C exits only.
**No variant cleared the limbs at 15-min on any symbol.** Folded into
this book as follows:

1. **The as-is Section 7 families above are the CONTROL entry
   module** — the baseline the forward book measures against. They
   run unchanged on all three symbols.
2. **One HYPOTHESIS entry family is added: MNQ × session-level
   sweeps (V1).** Levels = high/low of the last *complete* window of
   each kind in `compass/session_liquidity.py` SESSION_DEFS (CT):
   asia 18:00–01:00, london 01:00–07:00, ny_am 07:00–11:30, ny_pm
   12:30–15:00, computed on the continuous 1-min tape; a window is
   complete once a bar starts at or after its end. Sweep = a 15-min
   bar pushes beyond an active level and closes back inside (one
   candidate per bar per direction; if several levels are crossed,
   the highest crossed high / lowest crossed low is recorded, with
   its session kind). Entry at trigger-bar close; stop beyond the
   trigger-bar extreme + the book buffer; the book's three arms score
   it like any entry, with **Arm C the verdict ruler** (the gauntlet
   ran V1 under Arm C only). V1 trades accrue in their **own position
   slot** (independent of the control slot, own 15-min cooldown) and
   are tagged `entry_module = 'hypothesis_v1'` in records and cards;
   the scorecard reports them separately in a `by_module` block with
   the same verdict limbs and early flag, read on Arm C.
   **Basis:** MNQ × V1 at 15-min: n 298, +$3,939.34, PF 1.080,
   H1 +$10,586 / H2 −$6,646 — fails (PF, H2). At 1-min: n 724,
   +$14,792.74, PF 1.434, H1 +$11,174 / H2 +$3,619 — **the study's
   only limb-clearing cell, on the sensitivity timeframe**, therefore
   a forward hypothesis only, not a verdict.
3. **Not added:** V1 for MES (15-min −$4,403.34, PF 0.808) or MGC
   (V1 deletes the PDH/PDL sweep family that is gold's best — it
   harmed gold); V2 (displacement confirmation — a damage-reducer,
   still negative) and V3 (failed retest — too few trades to read)
   are not added on any symbol.
4. **Day-type diagnosis recorded as context, no gate:** the
   gauntlet's dominant separator was day type — pooled ranging-day
   PF **1.590** (+$14,661, n 294) vs breakout-day PF **0.494**
   (−$21,262, n 244), consistent on all three symbols. Day type is
   only knowable at the close, so **no day-type gate is
   implemented**; the split is recorded here as context for the
   verdict read. Also recorded: the same-bar sweep+VWAP stack was
   the diagnosis's worst bucket (PF 0.322) — a breakout signature,
   not confluence — noted against the confluence subset's read.
