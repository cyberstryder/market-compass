# Tasks 023 read verification + 024 run — Quill (2026-12-29)

## Task 023 — Claude's read: VERIFIED, all numbers confirmed

Read `from-claude/2026-12-29-task-023-read.md` against `from-quill/task023_output.txt`
(commit `512cb70` run; 1,136 sessions, 177,865 spread-entries, 2.1% skipped).
Every figure in Claude's table and text reproduces exactly from the output:

- Primary (0.41% target, primary fill): 0.68% / +0.00% / TP75_STOP50 first —
  LIFT 1.3, p* 35.5% vs base 34.3%, reach +$714, miss −$394, debit 25% of width
  (10th–90th 16–37%), unconditional −$14.00, n 11,343. The four 0.68%
  TP75_STOP50 rows are the top four.
- Claude's table rows all match: 0.68% ATM TP75 no-stop 37.3 / 34.3 / 3.0 /
  −$48.60; 0.41% +0.14% TP75_STOP50 37.5 / 34.5 / 3.0 / −$19.40; registered
  0.41% ATM TP75_STOP50 38.1 / 34.3 / 3.9 / −$28.70; 0.41% ATM TP75 38.8 /
  4.6 / −$49.00; 0.27% ATM 41.2 / 6.9 / −$31.70; 0.14% ATM 49.6 / 15.2 / −$32.40.
- Stop helps: at 0.68% ATM, TP75 alone reach +$1,001 / miss −$596 vs
  TP75_STOP50 reach +$714 / miss −$394 — exactly as Claude states. The same
  ordering holds at every width in the primary table.
- Robustness all confirmed: first at target 0.30% (LIFT 1.5) and 0.60% (1.1);
  first at mid (0.9), primary (1.3) and crossed (2.2) fills; first in both
  halves (2.4 before 2024-09-11, 0.5 after); first for calls alone (0.5) and
  puts alone (2.1); first at 10:30 entry (LIFT −0.2, unconditional +$2.70 —
  the only non-negative no-signal row), 12:00 and 13:00; third at 10:00 and
  second at 11:00, as stated.
- No disagreement. Claude's withdrawal of his earlier no-stop suggestion is
  supported by this output. Nothing here changes the registered Daily Spread
  shape; a wider arm beside it is Josh's decision, as Claude notes.

## Task 024 — Morning fade: Quill ran the frozen scorer once. VERDICT: FAIL

- Scorer read in full before running: local compute only (pandas/numpy/
  pyarrow, no network). sha256 `6a63cac7ac42a0db31403023c1c002215437f8c2891ef3ca1a7f05e4865fba60`
  matches the brief exactly. No deviations.
- Bars: the Task 008 set as-is — `bars_1m/`, 163 symbols, 1-minute Alpaca,
  `adjustment=all`, 2024-10-22 → 2026-10-29 pull. No re-pull, no symbols
  added or dropped. No spend.
- Run once: `python3 task024_score.py <bars_1m dir> --out task024`.
  Output `from-quill/task024_output.txt`; daily results
  `from-quill/task024_r1_days.csv` (505 rows incl. header; no bar data pushed).
- First line, as the brief requires: symbols 163 | symbol-sessions 82,211 |
  skipped: missing a price 818 (1.0% — under the 10% flag, no flag raised),
  under $5 2,271, no prior session 588 | gap days set aside 7,322 |
  eligible 71,228 | 2024-10-23 .. 2026-10-28. The seen window (2026-11-02 on)
  has 0 sessions in this set, as expected — the holdout is the whole sample.

### Result (R1, holdout before 2026-11-02 — the verdict sample)

504 sessions | mean **−10.0 bps/day after costs**, 95% [−18.1, −2.0] |
positive 41% | halves −5.5 / −14.6 | without best 5% −21.4 |
long leg −1.9, short leg −2.1 | worst day −344, best +548.

Limbs: L0 sessions ≥250 PASS (504); L1 lower bound >0 FAIL; L2 both halves
>0 FAIL; L3 without best 5% >0 FAIL; L4 both legs >0 FAIL.
**VERDICT: FAIL** — only L0 holds.

Context, all in the same (opposite) direction:
- By year: 2024 (48 sessions) −24.0 bps/day; 2025 (249) −3.7; 2026 (207) −14.5.
- Morning fifth, weakest → strongest, vs universe: −3.1, +0.1, +0.3, +0.4,
  +2.3 bps — the reverse ordering of the seen window: in the holdout the
  morning's strongest names slightly outperformed, not gave it back.
- R2 threshold fade, holdout, no-gap: |M|≥1% −6.4 bps/trade, ≥2% −8.6,
  ≥3% −9.8 (win 49% at all three). Gap days alone are worse: −21.2 / −28.2 /
  −29.9 bps/trade.
- R1 including gap days in the ranking: −15.3 bps/day, 95% [−24.1, −6.4].

Per the frozen verdict: FAIL closes the idea on this data — no new entry
time, cutoff, hold or stop. No forward paper test is proposed. Measurement
only; nothing live, no production change.
