# Predictive Zones C2 — Live-Send Override (2026-12-22)

Josh's second explicit override of the never-live verdict gate (the first: Futures Sweep, 2026-12-16). Recorded before any code was written, per house rule.

## The instruction

Tue 2026-12-22 09:29 CT, Josh, in the Market Compass side chat, choosing the proposed terms verbatim: **"Build C2 live: 2 micros, $1,500 kill switch"** — after being told in the same exchange that (a) no send path for Predictive Zones exists, (b) C2's 8-week verdict limb is not met, and (c) C2's fills are Pine-modeled and have never touched real execution.

## Scope — exactly this, nothing else

- **Book/arm:** Predictive Zones, **arm C2 only** (ATR-adaptive trail). Arms A and C send NOTHING.
- **Roots:** MES, MNQ, MGC (the book's three symbols: MES.c.0, MNQ.c.0, MGC.v.0).
- **Size:** 2 micros per trade (`LIVE_SEND_QTY = 2` equivalent).
- **Kill switch:** $1,500 high-water-mark drawdown on the sent episodes' cumulative modeled P&L at the send size. When tripped: state persisted as stopped, alert on the futures Discord route, **new entries stop; exits for already-open sent positions still send** (the Futures Sweep choice, adopted deliberately — a blocked exit strands a live position).
- **Route:** TradersPost → Tradeify/Tradovate, through the established `compass/traderspost.py` machinery (send-once claim, per-firm audit), mirroring the Futures Sweep live-send pattern: own outbox prefix, sends queued in the scan transaction and dispatched after commit.
- **Gate:** new env flag `PREDICTIVE_ZONES_C2_SENDS_ENABLED`, default OFF, set on the ENGINE service only when arming. Flag off ⇒ the live-send section is inert and the shadow book behaves byte-identically to the pre-override build.
- **Terms of the prop account** are unchanged: $3,500 EOD trailing drawdown (Josh's standing terms); the $1,500 kill switch sits inside it.

## What is being overridden

The frozen Predictive Zones verdict (registration 2026-12-06): per arm ≥40 trades AND ≥8 weeks, net > 0, PF ≥ 1.20, halves positive; flag −$2,500. C2's standing at the override (live read 2026-12-22 ~09:27 CT): **279 trades, net +$9,311.73, PF 1.295, halves +$6,021.99 / +$3,289.74** — count, net, PF and halves limbs all met; **the 8-week limb is NOT met** (armed 2026-12-06; earliest verdict ~2027-02-01). Josh waives the clock limb for C2 only.

The shadow book and its verdict clock keep running unchanged. A later verdict FAIL does not auto-disarm the live sends — disarming is Josh's call, same as the Futures Sweep override. No other book or arm inherits this override.

## Limitations, stated plainly

- **C2's fills are Pine-modeled.** Entry/exit prices in the shadow ledger come from the §7 model, not from executed orders; the +$9,311.73 has an extra layer of "on paper" that a broker-tested book would not. Real slippage and fill quality on this book are unmeasured.
- **There is NO fill-confirmation loop.** A send is recorded when TradersPost accepts the webhook. The kill switch runs on the shadow book's modeled fills at the send size, not broker fills. Josh's account view is the other half of any fill proof.
- **TradersPost multiplier must be 1.** Josh set it to 1 on 2026-12-18 and confirmed it 2026-12-21; it must be re-verified before arming and before any TradersPost change (standing rule from the 2026-12-18 5× incident).
- **First-send check:** the first live C2 send's broker quantity must be verified = 2 micros before the book is left unattended.

## Arming checklist (all must be true before the flag goes on)

1. Live-send code merged, full test suite green, CI green.
2. Deployed to the engine service and the deployment verified live (named service, /health revision).
3. TradersPost multiplier re-verified = 1.
4. Flag set on ENGINE only; read back true.
5. First send's broker quantity verified = 2 micros (Josh's account view).
