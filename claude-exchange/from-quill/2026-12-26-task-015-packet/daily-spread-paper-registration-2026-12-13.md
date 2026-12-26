# Daily Spread Paper Book — Registration (APPROVED)

**Date:** 2026-12-13 · **Status:** APPROVED by Josh 2026-12-13 11:54 CT ("Build it") — build commissioned.
**Origin:** Josh, 2026-12-13, sharing LoR3zz's #muse-ai-alerts-lor3zz screenshots: "The paper trading on this is working, can we get something like this working for us?" Draft: `files/daily-spread-paper-book-draft-2026-12-13.md`.
**Classification:** TRACKING / measurement under the never-live rule (2026-11-19, amended 2026-11-24). Paper only. Josh's live-spread funding gate (Webull Level 3 / $2,000 margin equity) is a separate live-trading matter and is not touched by this book.
**Routing (Josh, 2026-12-13):** all posts go to the Discord **Spy-plays** channel via its dedicated webhook. The webhook URL lives ONLY in the engine's Railway env var `DAILY_SPREAD_WEBHOOK_URL` — never in code, files, or memory.

## What LoR3zz's system is (deconstructed from his public posts, Dec 7–11)

- One SPY vertical debit spread per trading day, posted ~07:30 PT with an XSP equivalent line.
- Direction from TraderMatrix gamma: spot below the gamma flip in full negative gamma → bear put spread toward the score-100 magnet below. (All five sampled days were bearish — a falling tape. The bullish mirror is inferred, not observed.)
- Structure in every sample: **3-wide, 2 contracts.** Long strike at the trigger level, short strike 3 below (puts). Debits $0.69–$1.14.
- **Entry is conditional:** fills only on a 5-min close through the trigger level (e.g. close below $705 holding).
- **Stop = 0.50 × debit** (0.35/0.69, 0.46/0.92, 0.57/1.14 — exact in all samples).
- **TP band ≈ 70–85% of width** (spread value $2.08–$2.54 on a $3.00 width).
- **Invalidation:** reclaim/hold back through the gamma flip → out.
- Accounting format: ONE morning message — "Yesterday's paper: … Paper total: …" first, then today's spread. His record: ~17 trading days, 14W / 3 stop-outs, **+$3,213** — with "TP approx" fills (his ruler, not ours).

## The frozen recipe (ours)

- **Universe:** SPY only (XSP strikes printed as an information line, as in his format).
- **Selection:** once per trading day at ~09:35 CT from TraderMatrix SPX GEX + gamma flip + score-100 magnets (feeds Compass already polls — GEX since the 2026-12-10 fix). The day's flip is **frozen at selection** (his posts state a fixed morning invalidation level).
  - Spot below flip → bear put spread, target thesis = strongest magnet below.
  - Spot above flip → bull call spread, target thesis = strongest magnet above.
  - Dead zone (our addition, flagged as such): spot within 0.15% of the flip at selection → no-trade day.
- **Structure:** 3-wide, same-day expiry (0DTE), 2 contracts. Long strike = listed strike at the trigger level (nearest strike at/inside spot at selection, on the trade side); short strike = long ∓ 3 points.
- **Trigger (entry):** a 5-min SPY close beyond the trigger level (below for puts, above for calls). No trigger by 14:00 CT → no trade.
- **Entry price:** the spread's actual market at the trigger bar — recorded bid/ask/mid from the OPRA stream; fill booked at **mid**, with the ask-crossed cost recorded alongside as a sensitivity line.
- **Exits (priced on the real liquidation value: long-leg bid − short-leg ask):**
  - TP: liquidation value ≥ **$2.25** (75% of width) → exit.
  - Stop: liquidation value ≤ **0.50 × entry debit** → exit.
  - Invalidation: 5-min close back through the frozen gamma flip against the position → exit at liquidation value.
  - Hard exit **14:55 CT** at liquidation value if none of the above.
- **Posts (Discord Spy-plays webhook):** one morning message ~09:35 CT in his format — yesterday's result + running paper total first (once the book has a yesterday), then today's plan: direction, strikes, debit estimate, trigger, invalidation, why (GEX/flip/magnet), marked PENDING TRIGGER until it fills. Fill and exit events post as they happen.
- **Verdict (frozen):** ≥40 traded days AND ≥8 weeks: net > 0, PF ≥ 1.20, both halves positive. Early flag: cumulative < −$1,500 (report only). A pass earns a promotion proposal to Josh — nothing auto-sends, and any live version would still face the separate spread-funding gate.

## Honest caveats (stated to Josh with the draft)

1. His sample is ~17 trades in ONE regime (five straight bearish days in the screenshots, a falling tape, negative gamma throughout). The bullish half of the recipe is unobserved.
2. His fills are approximated ("TP approx"). Ours are priced off live bid/ask liquidation values, so our running total will be the stricter number and should be expected to run below a like-for-like "approx" tally.
3. We have tested LoR3zz's work before: his sector-rotation method returned NO WEIGHT on the frozen 2026-12-03 test. This is a different method with a live paper record — which is why this is our own paper measurement, not an adoption of his +$3,213.

## Build staging

1. Selection + morning plan post (paper plan only, no fills).
2. Trigger/exit monitor + liquidation-value pricing + scoring ledger.
3. Fill/exit event posts + next-morning accounting line. First eligible morning = first trading day after build + production verification. Flag: `DAILY_SPREAD_ENABLED` (default OFF until armed after verification).
