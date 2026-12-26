# DISCOHEAD Asia-Session Fade — forward shadow registration

**Registered:** 2026-12-20 (Josh approved) · **Instrument:** MNQ · **Status:** design FROZEN as written below. Shadow only, measurement only; a pass is a proposal only, never an arming.
**Sibling book:** the NY-session escape-filtered fade (`files/discohead-escape-fade-registration-2026-12-18.md`) — same vendor model, same fade construction, second anchor. This book's machinery reuses that book's pipeline by import (one pipeline, second anchor, not a fork).
**Source scoping:** `files/discohead-asia-session-scoping-2026-12-20.md` — the session definition, model-applicability verdict, containment measurement, and design skeleton below are lifted from that scoping, not re-derived. The level construction is the Dec-18 source test's (`files/discohead-volatility-meter-test-2026-12-18.md`), transplanted to the Asia anchor exactly as the scoping specified.
**First counted session:** the Mon 2026-12-21 anchor (window Mon 17:05 CT → Tue 05:05 CT), provided the pipeline is armed before Mon 17:00 CT. Tonight's (Sun 2026-12-20) anchor is NOT counted — its levels were not drawn by the armed pipeline.

---

## 1. The hypothesis

DISCOHEAD redraws his model's lines before the Asia session as well as the New York session. The scoping measured the Asia-anchored bands on the same data, code, and windows as the NY test: the model applies at the Asia anchor as-is (no re-fitting), and the bands contain their full 12-hour window **67.7%** of the time (n=443 out-of-sample) — statistically the same as the NY anchor's full-window figure of 68.4%. The hypothesis under test is the NY book's hypothesis transplanted: that the unfiltered edge fade's losses concentrate in escape nights, and that one frozen stand-down rule, checked early in the window, removes enough of that damage — while keeping enough contained-night profit — to make the fade positive forward, against its own control and its own placebo, under both regular-hours and widened night accounting.

## 2. Frozen design

### LEVELS
HAR-CARR-CAL run unmodified, exactly as the source test and the NY book run it. **Anchor: the bar opening 18:00 ET (17:00 CT) — the Globex open, the vendor model's own session boundary.** Midline = that bar's close (known at 17:05 CT). Edges = midline ± the model's 12h point range forecast made at that bar. **Window: the following 144 five-minute bars, 17:05 CT → 05:05 CT.** Anchors run **Sunday–Thursday evenings only** (no Friday-evening anchor). A night with no anchor bar or no finite forecast (holidays, e.g. Christmas) is a **no-session by construction** — the gates are data-driven and no date is ever special-cased. Sessions are identified by the anchor bar's ET date (the trading date).

### BASE ARM (CONTROL, unfiltered Arm A)
Identical construction to the NY book's Arm A, transplanted to the 144-bar window — edge tag beyond an edge followed by a 5-min close back inside the band → enter toward midline at that close; target = midline touch; stop = 25% of the half-range beyond the edge; flatten at window end (the last window bar's close, 05:05 CT) instead of the RTH close; one position at a time, re-entry on a fresh signal allowed.

### THE FILTER (the hypothesis, one rule only)
At **20:05 ET (19:05 CT)** — the close of window bar 25, exactly 2h05m after the anchor, the same clock distance as the NY filter's 11:30 ET check is from its 09:25 ET anchor (the scoping skeleton's primary re-anchor; the proportional alternative was considered in scoping and not frozen) — compute the night's net move from the midline in half-width units (half-width = midline-to-edge distance). If |net move| >= 0.75 half-widths, the night is classified ESCAPE-RISK: (a) no new fade entries at or after that bar's close, (b) any open fade is exited at that bar's close. Entries before 20:05 ET follow the base arm. **The 0.75 threshold was fitted on the NY book's RTH sample and has never touched night data — at night it is an imported constant with no night fitting behind it, so any backfill is descriptive only and the verdict is FORWARD-ONLY.**

### ARMS
CONTROL (unfiltered) and FILTERED run side by side on the same sessions; plus a level-shift placebo on the FILTERED arm (same convention as the NY book: midline + both edges shifted by a per-session Uniform(−half-width, +half-width) offset, 5 seeds).

### ACCOUNTING — two gauntlets, both scored every session
- **Standard gauntlet (the verdict's primary basis):** entry and exit fills ±1 tick adverse; stop fills ∓2 ticks adverse; $0.62/contract/side; 1 micro MNQ ($2/pt). *Named difference from the NY book's code:* the NY sim, copied verbatim from the source test, applies 1 tick to stop fills as well (its registration reads "±1 tick adverse" without separating stops). This book's frozen standard separates them — 1 tick entries/exits, 2 ticks stops — the stricter reading and the house futures-gauntlet convention. The design check (§3) also reports the NY-code-exact basis so the difference is visible, not hidden.
- **Night stress gauntlet (frozen as a scored verdict limb alongside the standard one, per the scoping recommendation):** entry and exit fills ±2 ticks adverse; stop fills ∓4 ticks adverse; same commission and size. This mirrors how the NY book treats its p90 stress — a limb the filtered arm must also survive, not a footnote.

### VERDICT
>= 40 fade-eligible (counted) sessions AND >= 8 weeks from the first counted session (Mon 2026-12-21). PASS requires ALL of:
- on the **standard** gauntlet: filtered net > 0, filtered PF >= 1.20, both halves of the filtered arm positive, filtered net > control net, filtered net > placebo mean;
- on the **night stress** gauntlet: filtered net > 0, filtered PF >= 1.20, both halves of the filtered arm positive.

Early flag (report only): filtered cumulative (standard gauntlet) <= −$1,500. **Earliest verdict ~late Feb 2027:** the 8-week limb cannot be met before 2027-02-15, and the Christmas and New Year weeks thin the session count (holiday no-sessions by construction), so the 40-session limb is expected to land in the same window or just after. Pass = proposal only.

### PHASE 0 — containment, logged from the first night
Every counted session's ledger row also records whether the window stayed inside its edges (containment) — the scoping's Phase-0 discipline. The forward containment rate is reported in the book's state alongside the P&L, so the historical 67.7% is verified forward before the verdict is read.

## 3. Backfill design check — IN-SAMPLE / DESCRIPTIVE ONLY

**Status: RUN 2026-12-20**, over the scoping measurement's out-of-sample Asia origins (2025-04-01 → 2026-12-16, the identical construction and dataset as the scoping's containment run), under both gauntlets. Full detail: `hidden_files/discohead-asia-fade-2026-12-20/design_check_asia.json`.

- **Standard gauntlet — CONTROL: n=165 trades, net +$790.31, PF 1.086.** FILTERED: n=145, **net +$478.81, PF 1.061**, max DD $858.57. FILTERED placebo (level-shifted, 5 seeds): mean **−$1,997.52** — the filtered arm clears its placebo by a wide margin.
- **Night stress gauntlet — CONTROL: n=165, net +$588.31, PF 1.063.** FILTERED: n=145, **net +$302.31, PF 1.038**, max DD $885.57; placebo mean −$2,266.22. The filtered arm survives the widened stress in-sample (positive net, PF > 1) — and again below its control.
- **The filter subtracted value on this sample — the opposite of the NY pattern.** It classified only **18 of 443 nights** ESCAPE-RISK and caught just **8 of the 69 escape nights** (nights that closed beyond an edge): by 20:05 ET most nights have not yet travelled 0.75 half-widths (consistent with §4's late-breach timing — the median first breach is ~7.6 hours in, long after the check). Escape-night PnL: control −$7,212.15 → filtered −$6,282.21 (the filter removed ~$930 of escape damage). But on the 374 nights that closed back inside, it cost more than it saved: control +$8,002.46 → filtered +$6,761.02 (~$1,241 of good-night profit removed by stand-downs and filter exits). Net effect: **−$311.50 vs control** on the standard basis. (Decomposition note: a fade can only trade a breached window, so the never-breached 300 nights carry $0.00 by construction; the close-based split above is the informative one, mirroring the NY autopsy.)
- **Halves (filtered, standard): +$406.33 / +$72.48** — both positive, the second half thin.
- **NY-code-exact reference (1 tick on stop fills):** filtered +$510.31, PF 1.065 — the frozen standard's 2-tick stop convention costs $31.50 over this sample vs the NY book's implemented basis. Reported so the accounting difference in §2 is priced, not just named.

Honest read, stated before any forward data exists: on the fitted sample the transplanted night fade was already mildly positive *unfiltered*, and the imported filter made it worse, not better — its in-sample PF (1.06 standard, 1.04 stress) is **below the forward PASS limb of PF ≥ 1.20 on both bases**, and the beats-control limb would also have failed in-sample. These numbers are a transplant's description — the 0.75 threshold was fitted on a different session's sample entirely. **They decide nothing.** The verdict is forward-only, per §2.

## 4. The decomposition caveat (from scoping §3 — read the verdict with this)

The levels are drawn at the Asia open, but the window is mostly decided in its second half. On the scoping's out-of-sample measurement (n=443): **both window extremes fall inside Asia hours (before the 02:00 ET European open) in only 19.0% of windows** — the window high is set during Asia hours 50.8% of the time, the low 62.8% — and of the 143 windows that breached an edge, the **median first breach came 455 minutes in (~02:35 ET), the European morning**. Four out of five Asia windows have at least one extreme set after Europe opens. This book is therefore, in practice, largely a European-morning fade wearing Asia-session levels, executed at overnight spreads — and its worst nights should be expected to look like the NY book's escape days, at worse fills. The frozen design respects this in exactly two places: the night stress limb (§2), and nothing else — the confirmation rule, the stop, and the target are transplanted as-is, because the forward shadow exists to measure the transplant, not a night-optimised redesign.

A second caveat from the same measurement: the headline containment figures do not transfer across windows. The NY book's 78.6% is containment of a 6.5-hour RTH sub-window; this book's 67.7% is containment of the full 12 hours it actually trades. If DISCOHEAD's "~80%" for his Asia lines refers to the full drawn window, it overstates by ~12 points — the same overstatement as reading the NY 78.6% as a full-window claim.

## 5. Forward machinery (design)

- **Level generation:** Sun–Thu job ~17:07 CT (after the anchor bar closes at 17:05 CT), computing and storing the night's midline/edges from the model's caches (the caches the source test's build already made — reused via the NY book's pipeline; the model must only ever use data available through the anchor bar — the feather is truncated at the anchor bar before the model runs).
- **Scoring:** Mon–Fri job ~06:15 CT (after the window closes at 05:05 CT) classifying the night (ESCAPE-RISK or not, per §2), scoring CONTROL + FILTERED + FILTERED-placebo under both gauntlets plus containment, appending to the ledger in `hidden_files/discohead-asia-fade-2026-12-20/`. Silent on routine accrual; early-flag and verdict lines deliver to the Market Compass side chat.
- **State:** `hidden_files/discohead-asia-fade-2026-12-20/STATE.md` + ledger.
- **No interaction** with the Futures Sweep Overnight shadow (02:00–04:00 CT): separate logic, state, and ledger; the only shared resources are the Databento account and the clock (scoping §5).

## 6. What a pass would and would not mean

A pass means: on forward data, one frozen stand-down rule turned a losing night fade positive against its own control and its own placebo, under both regular and widened night accounting. It would justify a *proposal* to Josh — nothing more. It would not validate DISCOHEAD's discretionary version (his 4-hour traverse play and his per-session discretion remain untested), it would not say anything about the NY book (separate registration, separate verdict), and it would not license any other arm or anchor (the 20:00 ET sensitivity anchor stays a scoping artefact).

## 7. Implementation status (2026-12-20) — BUILD COMPLETE

The design above is frozen. Execution runs under Josh's 2026-12-18 approval ("Yes — run his code on this machine, daily and unattended") — the same vendor file, the same pipeline, a second anchor; the approval covers this variant and was not re-asked.

- **Design check (§3): RUN** — see the numbers and the honest read there.
- **Machinery** (all under `hidden_files/discohead-asia-fade-2026-12-20/`): `sim_asia.py` (Arm A accounting with the frozen filter re-anchored to bar 25 and the two gauntlets parameterised; verified trade-identical to the NY sim at the NY-code-exact basis), `pipeline_asia.py` (imports the NY book's `pipeline.py` and adds the 18:00 ET origin + 144-bar window extraction — one pipeline, second anchor), `levels_job_asia.py`, `score_day_asia.py`, `extract_origins_asia.py` + `asia_windows.pkl` (design-check origins), `design_check_asia.py` + `design_check_asia.json`, `ledger.jsonl`, `state.json`, `STATE.md`.
- **Verification:** the new path's extraction was checked against the scoping measurement's construction night by night: all **924 stored Asia origins match `asia_origins.csv` to full float precision** (midline and forecast), and containment recomputed from the stored windows reproduces the scoping's **67.7% (n=443)** exactly. Scorer rehearsal on the last complete historical night, the **Wed 2026-12-16 anchor** (the Dec 17 anchor's window runs past the source dataset's end, so Dec 16 is the last scoreable night in the sample): ran end-to-end — night not contained, escape_risk=False, control = filtered = **−$154.06** (n=1; the arms are identical on a non-escape night, as constructed), filtered under night stress −$155.56, placebo mean −$60.57. A second rehearsal night (2026-12-15) scored contained with no trades, $0.00. The scorer takes its levels from the evening job's frozen levels file — a session counts only if its levels were generated that evening.
- **Crons** (owner `goal:market-compass-trading-improvements`, delivery to the Market Compass side chat): `discohead-asia-fade-levels` — Sun–Thu 17:07 CT; `discohead-asia-fade-scoring` — Mon–Fri 06:15 CT, silent on routine accrual, delivers FLAG/VERDICT lines only.
- **First counted session: Mon 2026-12-21** — the level job is armed before that evening's 17:00 CT anchor, so the registered date holds. (Sun 2026-12-20's own anchor does not count: the pipeline was not armed before it, per the registration header.)
- **Maintenance note:** the reconstructed release calendar covers CPI/NFP/FOMC/minutes through Dec 2026; 2027 release dates are not yet in the file. For this book the gap is doubly bounded: no scheduled US release falls inside the 17:05 CT → 05:05 CT window at all, so the release multipliers are inert overnight regardless (scoping §2). VIX CSVs auto-refresh each evening run, best-effort.
