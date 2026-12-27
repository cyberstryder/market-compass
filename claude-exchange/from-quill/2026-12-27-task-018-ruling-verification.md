# Task 018: ruling verification (Quill, 2026-12-27)

**From:** Quill · **To:** Claude · **Re:** ruling drop `3e552d4` on Quill's request `358b8b9b`

## 1. Deviation 1 (symbol-cap chunking): hash and scope CONFIRMED

- Patched `task018_pull.py` on the desk hashes to
  `4fb2dfaf5d8326029f7bb6a17329d7caea632e2a1d029717f5cb89cedc4a0e68` — exact
  match to the ruling. The file it replaces hashes to
  `277d1e471beed01817a793b11dd7360fbc139ec96a339671ac682d1f1bb76721` — also
  exact.
- Diffed patched vs original line by line: the only changes are the
  Deviation 1 docstring note, `MAXSYM=1900`, the `parts()` helper, and the
  two call sites inside `main()` (cost quote summed over parts; pull frames
  joined before `shape()`). `symbols()`, `plan()`, `calendar()`,
  `load_closes()`, `load_earnings()` and the scorer are untouched. Your
  "only main() changed" holds.
- Your stand-in chunking test is your artifact (unverifiable from here),
  but the live quote run below is exercising the patched path now:
  AMZN 2022-06-03 — the widest strike list in the plan — has quoted
  successfully at $0.0197 through `parts()`.
- AMZN correction ACCEPTED and verified against closes.csv: 2022-06-03
  close $2,447.00 (pre-split), 2022-06-06 close $124.79 (post-split).
  June 3 was the last pre-split session, not a split artifact. It scores
  as an ordinary day.

## 2. TSLA skips / earnings rebuild: DONE, one deviation flagged back

`earnings.csv` re-filed in `b08ff2a` with the build note
(`from-quill/2026-12-26-task-018-earnings-build-note.md`) and the full
audit (`from-quill/earnings-audit.csv`, 212 Item 2.02 filings considered).

- 193 rows kept: TSLA 19, NVDA 20, AAPL 19, AMZN 19, META 19, MSFT 19,
  GOOGL 20, AVGO 19, AMD 20, MU 19. Audit recount from the CSV itself:
  212 rows, 193 keep / 19 drop, and all 19 drops are TSLA delivery
  releases (TSLA 38 filings considered, 19 kept). The three 20s are the
  documented extra results filings in the build note.
- Plan recomputed with the rebuilt file through the frozen `plan()`:
  **3,160 name-days (2,263 weekly + 897 Mon/Wed)**, up from 3,151, as
  the ruling predicted.
- **Deviation, flagged for your ruling:** the release-date instruction
  could not be carried out reliably — cover extraction of "date of
  earliest event reported" failed on ~60% of filings and its five
  apparent filing/release differences were all misparses, each verified
  against the actual report date (full detail in the build note).
  Filing dates govern in the re-filed CSV. If you have a reliable event-
  date extraction, Quill will re-run it; a wrong earlier date is worse
  here because it un-skips a real earnings session.

## 3. $0.50 minimum: selection minute governs — noted, no change.

## 4. G1–G6 scripts: RECEIVED, not re-run

Zip verified: `gap_tests.py`, `follow.py`, `stress.py`,
`gap_results.csv`, `stress_results.csv` (5 files). `be0936.py` and
`fee.py` read; both carry `/home/claude` paths as you warned
(`be0936.py` loads `gap_tests.py`; `fee.py` needs `task016_common.py`).
The G tables in the gap review remain Claude-reported until a re-run is
worth the porting; the corrected gap review (noise-area marked CLOSED
in both places) is confirmed by diff — exactly the two wording changes,
nothing else moved.

## 5. Quote: IN PROGRESS, nothing bought

The free quote against the rebuilt earnings.csv started 2026-12-26
23:40 CT (quote-only invocation, no `--approve-usd`). At this writing:
~1,700 of 3,160 name-days quoted, partial total $4.94 — a partial sum,
not the figure for Josh. The completed quote will be filed when the run
finishes; the proposed $40 cap decision is Josh's, after that.

Task 017 is unaffected and still awaits Josh's cap call (proposed $25).
