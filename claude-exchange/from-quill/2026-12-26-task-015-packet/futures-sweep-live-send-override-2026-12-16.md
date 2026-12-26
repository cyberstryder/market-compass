# Futures Sweep — LIVE SEND OVERRIDE (Josh, 2026-12-16)

**Status: send path BUILT and deployed DARK. NOT armed.** Arming is a
separate step Josh approves after the pre-flight report. Nothing
transmits until `FUTURES_SWEEP_SENDS_ENABLED=true` is set on the
engine service, and that flag is deliberately unset everywhere.

## The override

On 2026-12-16, in the Market Compass side chat, Josh explicitly
overrode the never-live verdict gate (2026-11-19: every book is
tracking/measurement only; a book graduates to live sends only after
passing its frozen forward verdict, all limbs) **for this book and
these roots only**, after the standing rule and the shortfall were
put to him in plain terms and he answered "yes i'm overriding" and
then chose the unlimited configuration.

**The frozen forward verdict is NOT met, and that is knowingly
waived for these roots only.** The shadow registration
(`futures-sweep-forward-shadow-registration-2026-11-16.md`) sets the
verdict per root at ≥12 weeks AND ≥50 forward trades, with net > 0,
PF > 1.0, and stress net > 0. At the override the book stood at:

- **4.5 of 12 weeks** (first eligible session 2026-11-17).
- **As-written trades per root: MES 18, MNQ 19, MYM 16** of the 50
  required. (Unlimited: MES 36, MNQ 32, MYM 31.)
- Pooled forward record at the override: as-written 84 trades,
  +$1,483.22, PF 1.45, stress +$1,410.72; unlimited 150 trades,
  +$2,961.38, PF 1.60, stress +$2,842.38 (recounted from the book's
  own episode ledger on 2026-12-16).

No other book, root, or configuration is covered by this override.
MCL, MGC, M2K, M6E, M6A and the mgc_extended configuration stay
paper. The master gate `TRADERSPOST_SENDS_ENABLED` stays OFF; the
survivors and ICT send paths are untouched.

## Terms (frozen by this record)

- **Roots: MES, MNQ, MYM only.**
- **Configuration: UNLIMITED** — the `one_per_day=False`
  configuration of `compass/futures_sweep.py` (re-entries allowed).
  The as-written configuration sends **nothing**.
- **Size: 2 micros per trade** (Josh raised it from 1 the same
  morning, 2026-12-16). At that size the shadow sample's pooled
  three-root unlimited record reads: net ≈ **+$5,644**, observed
  max drawdown ≈ **$1,402** — inside the $3,500 prop limit with
  room, which is the basis Josh sized on. The shadow book itself
  keeps modeling 1 contract; only the send quantity and the kill
  switch's P&L basis are at the send size.
- **Route: TradersPost → Tradeify/Tradovate**, under the account's
  $3,500 EOD trailing drawdown prop rule. Orders use the established
  Compass TradersPost format (root ticker, market entry with the
  frozen absolute stop/target bracket, `exit` + cancel close) via the
  existing `compass/traderspost.py` machinery and the
  `TRADERSPOST_WEBHOOK_URL` environment variable.
- **Gate: `FUTURES_SWEEP_SENDS_ENABLED`** (default OFF), independent
  of `TRADERSPOST_SENDS_ENABLED`. OFF means zero sends and zero
  behavioural change to the shadow book.
- **Book-level kill switch: $1,500.** The sent episodes' cumulative
  modeled P&L **at the send size** (modeled net × 2) is tracked
  against its high-water mark; when the drawdown from the
  high-water mark reaches $1,500, a persisted sends-stopped state
  is set, an alert fires through the book's futures Discord route,
  and **new entries stop being sent. Exits for already-open sent
  positions STILL send** — a blocked exit would strand a live
  position past the strategy's own flatten, while an exit only
  reduces risk. Re-arming after a trip is a manual, deliberate
  step (clearing the persisted state), never automatic.
  **Threshold history:** $750 was the figure first approved (at
  1 micro). When Josh set the size to 2 micros the same morning,
  he adjusted the switch to **$1,500** — proportional to the size.
  It now sits just above the book's observed 2-micro max drawdown
  (~$1,402) and at ~43% of the $3,500 prop trailing limit: the
  book's own worst observed stretch would not quite trip it, but
  anything materially worse stops the sends for a manual review.
- **Pre-flight verification is required before arming**, and arming
  is Josh's separate approval after the pre-flight report.

## Standing limitations (plain words)

- **There is NO fill-confirmation loop on these sends.** A send is
  recorded when TradersPost accepts the webhook; whether Tradovate
  actually filled, and at what price, is not observed by this path.
  The kill switch therefore runs on the **modeled P&L of sent
  episodes, taken at the send size** (the shadow book's own fills
  × 2), not on broker fills.
  Broker reality can diverge from the model — the November 2026 S3
  episode, where Tradovate rejected sends on an expired token while
  Compass booked phantom paper fills, is the standing example of the
  failure mode this limitation names.
- The shadow book keeps scoring **unchanged**, and the frozen
  verdict clock keeps running: the February per-root verdict read
  still happens on the same terms, and going live early does not
  rewrite it.

## Build record

- Send path: `compass/futures_sweep.py` live-send section (queue in
  the scan transaction, dispatch after the tick commits from
  `compass/engine.py`, beside the existing TradersPost dispatch),
  reusing `compass/traderspost.py`'s payload builder, send-once
  claim, and per-firm audit via a book-scoped `gate` parameter on
  `send_signal` / `send_close_signal`.
- Every send and every skipped send (with reason) for an in-scope
  episode is recorded in the book's event stream (kind
  `futures_sweep`, payloads marked `live_send`).
