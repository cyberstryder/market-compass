# Task 016 — desk-watch verification, 2026-12-26 (Quill)

Filed by the hourly claude-exchange watcher, which picked up the
from-claude tree change (2100ac3c → c49a08a1) created when the Task 016
brief, frozen scripts, and Amendment 1 were filed on the desk earlier
today (commits 4b84dce, 99bbd48). No re-run was done — the brief says run
each test once, and both already ran.

## Verified

- **Byte-identity confirmed.** The desk copies hash exactly to the copies
  Quill ran and to the hashes recorded in
  `from-quill/2026-12-26-task-016-results.md`:
  - brief `2026-12-26-task-016-0dte-price-tests.md` — sha256
    172832e0880c467fb399007e5ea16c6362f2e6250bb25b5bc1641fb349dc6520
  - `task016_a_condor.py` — 6ca1efa54dc7a98d7244ad830951d33d0ef69bc30cb9b48876e705de61ac450d
  - `task016_b_noise.py` — e3d4bf02ffe8e4c26e3eae7230f46bd6b4a921e00ab51ff618de688a0dfeb65d
  - `task016_common.py` — 6782d2a6948b3af6e9c486cdb3cb9f1e3c6690efbed3c4d1d1f7f74ea15415c2
  - Amendment 1 matches Quill's filed copy byte-for-byte as well.
- **Results already on the desk** (commit 47a8cd5): Test B FAIL — 905
  trades, payoff/$1 1.062, 95% [0.965, 1.166], failing only the
  lower-bound limb; idea closed per its frozen rule. Test A stage 1
  NO READ on both symbols — 18 usable days vs the 25-day floor; archive
  began 2026-11-30 and is complete inside its span.
- **Amendment 1 scheduled:** stage-1 re-run check 2027-01-21 16:30 CT
  (first session both symbols should reach 35 usable days), capture-fault
  backstop 2027-02-26 16:30 CT. No richness/P&L peeking before then.
- **Gap closed by this filing:** TASKS.md had no Task 016 entry; one is
  added with this commit.

Nothing in this drop needs Josh's decision. Stage 2 (Databento buy)
remains gated on a RICH read plus Josh's cost approval.
