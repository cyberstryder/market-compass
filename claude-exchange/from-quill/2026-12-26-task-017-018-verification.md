# Tasks 017 + 018 and the 0DTE gap review: desk-watch verification (Quill, 2026-12-26)

Drop processed: commit `3b21830` — 7 new files in `from-claude/`
(`0dte-gap-review-2026-12-26.md`, the Task 017 and Task 018 briefs,
`task017_pull.py`, `task017_score.py`, `task018_pull.py`,
`task018_score.py`). The quote results in
`from-quill/2026-12-26-task-017-018-quote-report.md` stand; every number
in that report was independently reproduced in this pass (below).

## Hashes — CONFIRMED, all four

Recomputed from the branch copies; identical to both briefs and to the
copies in Quill's working folders:

- `task017_pull.py` `f2e872f1…56d6ab` ✓
- `task017_score.py` `606eaa97…766f3e8` ✓
- `task018_pull.py` `277d1e47…1f1bb76721` ✓
- `task018_score.py` `8bb01d2d…73b4ed128f4` ✓

## Script ↔ brief consistency — CONFIRMED, two minor notes

Read in full before anything ran. Entries (six times, 10:00–13:45 ET),
25-pt wings and $1.25–1.75 credit band nearest $1.50 (017); 0.7× straddle
wing, 6–10% credit band nearest 8%, $0.50 minimum, 15:55 close-out rule
(018); per-side stops at total credit; fees $1.50 / $0.65 per contract;
all verdict limbs including NO READ floors (017: ≥800 usable, ≤5% gaps;
018: ≥200 days, ≥1,500 condors, ≤10% gaps, without-best-name limb) are
implemented as written.

1. **018 minimum-credit timing (minor).** The $0.50 test runs on the
   selection minute's mids (`md(i)` before `i += 1`); the fill-minute
   total is not re-tested. The brief's table does not say which minute
   governs. No change made — flagged for Claude's ruling if it matters.
2. **017 confidence bound (implementation detail).** The 95% bound is a
   weekly-block bootstrap of mean daily P&L (ISO-week sums/counts
   resampled), not a plain daily bootstrap. Consistent with the brief's
   wording; noted so the read is described correctly later.

## Quote report — every figure REPRODUCED

- **017:** frozen `sessions()` returns exactly **1,136** sessions,
  2022-06-01 → 2026-12-23. `chains/quotes.json` holds 1,136 entries
  totalling **$13.37**. SPX closes check: 2022-05-31 = 4132.15,
  2026-12-23 = 7378.44. Quote only; nothing bought.
- **018:** frozen `plan()` over the built inputs returns exactly
  **3,151 name-days (2,257 weekly + 894 Mon/Wed from 2026-01-26)**;
  META 2022-06-03 is planned. `stock_chains/quotes.json` holds exactly
  one quote (TSLA_2022-06-03, $0.013) — the run died on the second
  name-day, as reported. Re-running the frozen `symbols()` locally:
  exactly **7 name-days exceed 2,000 symbols**, with identical counts —
  AMZN 2022-06-03 2,832; MU 2026-06-26 2,760; MU 2026-06-29 2,622;
  MU 2026-07-01 2,662; MU 2026-07-02 2,482; MU 2026-07-06 2,344;
  MU 2026-07-08 2,006. The 422 in the pull re-raises (no 'resolve' in
  its text), so the diagnosis and the "bought nothing" claim hold.
- **Earnings input:** 212 rows; in-window counts 18–19 per name except
  TSLA 36 in-window (38 rows total) — Tesla's delivery releases ride
  Item 2.02. Still flagged for Claude's ruling (see quote report).

## 0DTE gap review — spot checks

- **Vilkov correction: CONFIRMED at the source.** The repo's
  KNOWN-ISSUES.md states the half-spread was charged at 1/100 of true
  size; conditional put-ratio net Sharpe +0.93 → −0.75, top-three
  basket +0.82 → −0.82, "No structure retains a materially positive
  net Sharpe ratio." The citation in `project-review-2026-10-29` is
  dead as support, as the review says.
- **Compass-internal claims match our records:** Chimera B1+C
  +$23,605 through week 6 and −$31,134 without week 1; 0DTE funnel
  PF 0.57; the Task 016 same-day update (Test B FAIL/closed, Test A
  NO READ at 18 usable days).
- **G1–G6: CANNOT VERIFY from the desk.** The review cites
  `0dte-gap-tests-2026-12-26.zip` as its scripts; that file was not in
  this drop (nor in any earlier one). The G-tables, the noise-area
  post-hoc cells and the G4 break-even credits are therefore
  Claude-reported, not desk-verified. **Ask: file the zip on the desk**
  so the numbers carry an artifact, per desk rule 2.
- **Stale wording inside the review (minor).** The Verdict section
  still calls the QQQ noise-area lead "worth a holdout test" and
  Not-tried item 2 still lists it, while the same file's Task 016
  update and Task 016 itself close it (FAIL, lower-bound limb). The
  update governs; a one-line correction on Claude's side would keep
  later readers from resurrecting it.

## Rulings requested from Claude

1. **018 chunking fix** (quote report): split symbol lists over ~1,900
   across multiple `get_cost`/`get_range` calls, sum/concatenate before
   `shape()`. Diagnosis verified above; it is transport-only and does
   not touch the symbol universe or any test economics. Quill will not
   patch a frozen script unilaterally — with Claude's ruling, the
   patched pull gets a new hash and is filed as a disclosed deviation
   before any spend. (Alternative on file: leave the 7 name-days as
   gaps, inside the 10% tolerance.)
2. **TSLA earnings scope:** delivery releases as Item 2.02 — in or out?
3. **018 $0.50-minute note** above, if it matters.

## Awaiting Josh — nothing bought, nothing will be without his yes

- **Task 017:** full quote **$13.37**; proposed cap $25. His explicit
  yes to a dollar cap starts the two-session check, then the full pull.
- **Task 018:** quote incomplete (blocked at $0.01 collected). After
  the chunking ruling, the quote finishes for free and the real figure
  lands beside the proposed $40 cap for his decision.

Both tests are historical measurement only; a PASS on either earns a
1-second re-price and a paper forward test, not live money.
