# Chimera Forward Test — Frozen Registration

**Registered:** 2026-11-15, before the first forward week. **Approved by:** Josh 2026-11-15 ("run it"), following the flipper results (`chimera-flipper-results-2026-11-15.md`) and the variant A results (`chimera-variant-a-results-2026-11-15.md`), in each of which SUPPORTED earned only a proposal for this longer test. **Measurement only. Nothing live. SPX stays off all Compass books.** The strategy hunt remains closed for everything else; this test is the single bounded exception Josh opened.

## Configurations under test

- **Base** — the author's Chimera engine unmodified (control; every comparison is against the same week's base).
- **B1+C** — exactly as frozen in `chimera-flipper-registration-2026-11-15.md` (strict |score| ≥ 0.40 entry gate + the flipper exit/entry mechanics).
- **A** — exactly as frozen in `chimera-variant-a-registration-2026-11-15.md` (Medusa 11-state classifier verbatim as the regime; six directional states tradable).

Excluded, with reasons recorded: **B1 alone** (SUPPORTED as a damage-reducer but never net-positive, and dominated by B1+C on both screen weeks — its effect is contained in B1+C); **C** and **A-strict** (NOT SUPPORTED under the frozen screen rule).

No parameter, threshold, mapping, or rule changes for the duration of this test. A harness bug fix is a disclosed deviation: it is recorded in the ledger and every affected week is re-run under the fixed harness before any verdict read.

## Mechanics

- **One forward observation = one week** (Mon–Fri RTH sessions; a holiday-shortened week scores the sessions that exist; a zero-session week is a no-op, not a data gap).
- **Data:** DBIX.CORE SPX 1-min bars are a trailing ~14-day rolling window, so each week's bars are pulled the following Saturday and archived before scoring. A week that ages out unpulled is recorded as `data_gap` and is never backfilled from another source. OPRA repricing per the honest-replay harness: entries at real ask, exits at real bid (cbbo-1m, decision minute, ±2-min fallback), unpriceables counted, results gross and net of $1.00/contract/side.
- **Spend caps:** $5 per week, $25 per calendar month, hard stops. `get_cost` is quoted before any pull that could approach a cap; spend is tracked in the ledger.
- **Ledger:** `hidden_files/chimera-forward-test-2026-11-15/LEDGER.md` — one row per config per week: trades, gross, net, PF net, win %, max net DD, non-target bucket (gross), call trades; plus the week's Medusa state distribution (evaluations per state) and cumulative totals. Per-week workpapers under `hidden_files/chimera-forward-test-2026-11-15/weeks/<monday-date>/`. A short row report goes to the Market Compass side chat each week as it lands.
- **First forward week:** Mon 2026-11-16 → Fri 2026-11-20. First pull/score Sat 2026-11-21.

## Verdict rule (frozen)

Read after **8 scored weeks** (data-gap weeks do not count toward the 8). Per configuration, PASS requires **all** of:

1. Cumulative net > 0.
2. Cumulative PF net > 1.0.
3. Cumulative non-target bucket (gross) better than base's over the same weeks.
4. Net positive in at least 4 of the 8 weeks (the concentration limb — the screens' profits leaned on single days).
5. **Bull-side evidence:** at least 30 cumulative call trades. If limbs 1–4 pass but limb 5 fails, the verdict is **INSUFFICIENT EVIDENCE — bull side untested** and the test extends in 4-week blocks until limb 5 is met or a FAIL limb trips. (In the two screen weeks the classifier produced BULL_2/BULL_3 zero times; a forward verdict claimed without bull-side trades would repeat that gap.)

FAIL on any of limbs 1–4 at the read closes that configuration. PASS earns **a proposal to Josh only** — never a deployment. Drawdowns are reported with every read; a five-figure modeled drawdown remains outside Josh's deployable budget under his standing rule regardless of verdict.

**Interim discipline:** weekly rows are reported as facts; no early verdicts, no tuning, no mid-test changes. If a configuration's cumulative net falls below −$25,000 before week 8, that fact is reported prominently in that week's row; the frozen read still governs unless Josh calls it.
