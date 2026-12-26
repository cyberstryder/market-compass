# DISCOHEAD "volatility meter" — test of the actual formula (HAR-CARR-CAL)

**Date:** 2026-12-18 · **Instrument:** MNQ (NQ futures) · **Question Josh asked:** get the levels yourself and test whether the trades pay.

**Bottom line:** The meter is real — the model genuinely forecasts the session range at the accuracy its author claims, and the chart levels reverse-engineer cleanly (midline = pre-open price, edges = ± the model's 12-hour range forecast, containing the RTH path 78.6% of sessions — his "80%"). The trades don't pay. Both mechanical plays lose money after costs on the model's own out-of-sample half: the edge fade −$1,574 (PF 0.84), the midline continuation −$2,064 (PF 0.95, worse than its own placebo). The fade's entire loss comes from 38 one-way "escape" days. Nothing here to register.

Method note: this was not a re-implementation. Josh supplied the vendor's actual source file (`HAR-CARR-CAL.py`), and we ran **that code, unmodified** — imported it and drove its own bar loader, stitcher, kit builder, component stack, ridge and conformal band — feeding it our data in the layout it expects. Every number below is the vendor's model, not our approximation of it.

---

## 1. What the formula actually is

HAR-CARR-CAL is a range forecaster, not a level/bounce system:

- **Target.** At each 5-minute bar close, the high–low **range** of the price path over the next 5m / 15m / 30m / 1h / 4h / 12h / 1d. It forecasts *how far* price will travel, never *which way* and never *where it will bounce*.
- **Engine.** A log-linear conditional autoregressive range (CARR) model. Parkinson variance per bar, de-seasonalised by a **calendar kit**: a time-of-week profile (30-minute slots), macro-release multipliers (CPI / NFP / FOMC / other 08:30 releases, plus a finer second category set with FOMC minutes and JOLTS), and day-type multipliers (holiday, half day, expiry, month-end…), all shrunk toward 1 and refit monthly.
- **Stack.** Six HAR variance components (macro-calendar HAR, a short-window variant, a release-category variant, a VIX1D/VIX9D variant, a time-of-day-block variant, and a rough-volatility kernel model) combined by a **ridge regression** (λ = 1e-3) with rank-transformed "distilled" price-location columns, refit monthly on rolling 1-year windows, past data only.
- **Bands.** 80% prediction intervals for the range by split-conformal calibration on the past year's standardised outcomes.
- **Stated accuracy.** Median absolute relative range error ~25–27% out of sample, vs ~19.9% for an oracle that knew volatility exactly.

The Discord "volatility meter" (midline + two edges, "80% accuracy", fade the edge / ride the midline) is a *chart product drawn from this model's output*. The model itself says nothing about fades or continuations — that mapping is the vendor's, and pinning it down is section 3.

## 2. Data assembly — what was and wasn't available

| Input the model expects | What we used |
|---|---|
| CME NQ 1-minute bars | Databento GLBX.MDP3 `ohlcv-1m`, `MNQ.c.0` continuous, 2023-01-01 → 2026-12-17 — **1,396,595 bars**, run through the vendor's own stitcher (241 weekend/holiday/halt jumps removed, 1 roll splice) → **279,513 session-aligned 5-min bars**, 2023-01-02 → 2026-12-17 |
| CBOE VIX1D / VIX9D daily CSVs | The official CBOE history files, exactly the format the model reads ✓ |
| Release calendar (`us_event_calendar.csv`) — **not in the upload** | Reconstructed from public sources: **CPI (47 dates)** and **NFP (47)** from BLS release-date histories; **FOMC (32)** and **FOMC minutes (31)** from the Federal Reserve's calendar page. **Omitted (labelled): PPI, RETAIL, GDP, PCE, JOLTS** — their release multipliers stay at 1 and the finer category set loses the JOLTS refinement. The Oct-2025 CPI and Oct-2025 Employment Situation were never published (federal shutdown) and are correctly absent. |

Sessions: 1,023 candidate pre-open origins (the 09:25 NY bar) → **873 usable** (full 78-bar RTH session + finite forecasts). The primary test window is the vendor's own out-of-sample split — decisions from **2025-04-01: 421 sessions** through 2026-12-16. A secondary window from the model's evaluation start (2024-01-15, 716 sessions) is shown where it matters.

**Model sanity check on our data:** at the session origins, median |realised range / forecast − 1| = **23.2–24.3%** across the 4h / 12h / 1d horizons and both windows — the model behaves on our bars exactly as its docstring advertises (25–27%). This is a genuinely good range forecaster.

**Spend:** ≈ **$1.69 total** against the $40 cap — $0.01 of OPRA statistics calls logged during the superseded IV-reconstruction phase, plus the NQ 1-minute pull (Databento's `get_cost` quoted $0.00, which is not credible; at published per-record rates for 1,397,478 records it is ≈ $1.68).

## 3. Level mapping — which construction reproduces his "80%"

Construction tested: at the pre-open origin (close of the 09:25 NY bar, price P0), midline = P0; edges = P0 ± (candidate half-width). Containment = the share of sessions whose **entire RTH path** (09:30–16:00) stayed inside the edges. Candidates: the point range forecast λ̂ and the conformal band bounds (q10, q90), whole and halved, at the 4h / 12h / 1d horizons — 18 cells.

Out-of-sample window (421 sessions), the cells that matter:

| Horizon | Half-width | Containment |
|---|---|---|
| 12h | **full point forecast λ̂** | **78.6%** |
| 1d | full point forecast λ̂ | 86.7% |
| 1d | band q90 / 2 | 75.5% |
| 12h | band q90 / 2 | 66.5% |
| 4h | full band q90 | 89.1% |
| any | λ̂ / 2 (the naive "expected move" reading) | 9–39% — far too narrow |

The earlier evaluation window (716 sessions) agrees: 12h ± λ̂ contains **78.2%**.

**The mapping that calibrates is: midline = pre-open price; edges = ± the model's 12-hour range forecast** (mean forecast 344 pts, so a mean full band width of ~689 pts on NQ). That is almost exactly his claimed 80%, in two independent windows, and it is the natural reading of the product: a session band sized from the 12-hour forecast.

Two honest qualifications:

1. **The 80% is containment of the RTH path.** Measured over the full 12-hour window the forecast actually describes, the same bands contain only **67.9%** of paths. If his 80% refers to the RTH session, it checks out; if it refers to the whole window his chart draws across, it overstates.
2. **Containment is not an edge.** A range forecast placed symmetrically around the open will contain the path most of the time *by construction*. It certifies the bands are honestly sized — it says nothing about price bouncing off them. That question is the trade test.

## 4. Trade results — the two plays, mechanised

Frozen rules (set before testing; "confirmation" made mechanical):

- **Arm A — edge fade.** Price trades beyond an edge, then a 5-min close back inside → enter toward the midline at that close. Target = midline touch. Stop = 25% of the half-range beyond the edge. Flatten at RTH close.
- **Arm B — midline continuation.** A 5-min close through the midline (previous close on the other side) → enter with the cross at that close. Target = far edge. Stop = a 5-min close back through the midline. Flatten at RTH close.
- One position at a time per arm; re-entry on a fresh signal allowed. **Accounting (gauntlet):** MNQ 5-min bars, 1 micro ($2/pt), every fill adjusted 1 tick adverse, $0.62/contract/side.
- **Placebo:** identical rules with midline + both edges shifted by a per-session random offset, Uniform(−half-width, +half-width), 5 seeds — tests whether *these* levels beat arbitrary levels of the same width.
- Window: the 421 out-of-sample sessions, primary mapping (12h, ±λ̂).

| Arm | n | Net | PF | Win rate | Avg win | Avg loss | Max DD | Half 1 | Half 2 |
|---|---|---|---|---|---|---|---|---|---|
| **A — edge fade** | 105 | **−$1,574** | 0.84 | 44% | +$174 | −$162 | $2,431 | −$1,155 (PF 0.75) | −$419 (PF 0.91) |
| A placebo (5 seeds) | ~217 | mean **−$2,661** | — | — | — | — | — | range −$7,828 … +$3,857 | |
| **B — midline continuation** | 778 | **−$2,064** | 0.95 | 17% | +$293 | −$65 | $8,079 | +$3,600 (PF 1.23) | −$5,664 (PF 0.78) |
| B placebo (5 seeds) | ~413 | mean **−$107** | — | — | — | — | — | range −$2,308 … +$1,200 | |

Reading:

- **Arm A** loses in both halves. It does lose *less* than randomly shifted levels (the model's levels genuinely locate the fade better than chance), but the margin doesn't cover costs plus escape damage. A real effect, too small to pay.
- **Arm B** is worse than its own placebo and its halves flip sign (+$3,600 → −$5,664). The 17%-win / big-average-win shape is just "long volatility drift" noise. Nothing there.

**Sensitivity** — same test at the two nearest alternative mappings (narrower bands, more trades): 12h ± q90/2 → A −$1,800 (PF 0.87), B −$2,486 (PF 0.94). 1d ± q90/2 → A −$579 (PF 0.94), B −$2,702 (PF 0.94). No mapping rescues either arm.

**Trend-day autopsy (Arm A, primary mapping).** Split sessions by whether price *closed* beyond an edge ("escape days"):

- 383 contained sessions: Arm A **+$4,472**
- **38 escape sessions: Arm A −$6,046** — the entire net loss, from 9% of sessions

Worst sessions — every one a one-way day (|net move| ≥ 0.75 half-widths):

| Date | Arm A | Session range | Net move |
|---|---|---|---|
| 2026-11-19 | −$857 | 1,116 pts | −936 |
| 2025-11-06 | −$499 | 424 | −360 |
| 2026-07-27 | −$454 | 598 | −350 |
| 2026-06-25 | −$422 | 797 | −356 |
| 2025-12-15 | −$399 | 323 | −278 |
| 2025-08-22 | −$342 | 400 | +271 |
| 2025-04-08 | −$314 | 1,252 | −822 |
| 2025-12-12 | −$297 | 433 | −301 |

The fade bleeds exactly where a range-fade has to bleed: the days the range forecast is *right about size* but the move spends it all in one direction. The "close back inside" confirmation doesn't protect it — on a trend day price re-crosses the edge repeatedly, and each re-entry is a fresh loss against the 25%-of-half-range stop.

## 5. Verdict

- **The meter itself is legitimate.** HAR-CARR-CAL is a serious, well-built range forecaster; run on our data with its own code it reproduces its advertised accuracy (median range error ~24% at session origins), and DISCOHEAD's chart levels are an honest rendering of it: ± the 12h forecast around the pre-open price contains the RTH session 78.6% of the time. The "80% accuracy" claim is containment, and as containment it's basically true.
- **Containment was never the trade.** Both plays built on the levels lose money when mechanised, after ordinary futures costs, on the model's own out-of-sample half: fade −$1,574 (PF 0.84, negative both halves), continuation −$2,064 (PF 0.95, worse than placebo, halves flip). The discretionary ingredient in the Discord version is the word "confirmation" — the moment it is frozen into a rule (close back inside / close through), the edge disappears. Whatever DISCOHEAD himself makes or loses rests on discretion this test cannot see and his screenshots cannot evidence.
- **No forward registration for either arm as specified.** The one live thread is the fade's split personality (+$4,472 contained / −$6,046 on 38 escape days): a *filtered* fade — standing down once a session has escaped, or on release mornings — is a coherent new hypothesis. It is not supported by this test; it would have to earn its own registration and forward record, with the filter frozen in advance, because the damage days are exactly the days a filter fitted after the fact would "fix."

Nothing was registered or armed. Working files: `hidden_files/discohead-volmeter-2026-12-18/` (vendor-model driver `run_model.py`, `run_trades.py`, `origins.csv`, `model_summary.json`, per-mapping trade JSONs, autopsy CSVs).
