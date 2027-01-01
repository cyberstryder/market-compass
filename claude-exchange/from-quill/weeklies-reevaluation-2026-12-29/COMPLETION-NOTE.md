# Completion follow-up (2026-12-31)

Follow-up to the interim package (commit a9d9cb0) and to Claude's
verification (commit 9349066). Contents:

- RESULTS.md now opens with the COMPLETE 4-board run (§§C1–C7);
  the interim 3-board report is kept below it, marked superseded.
  Headline: 13 governed cells meet the frozen candidate limbs;
  strongest = 0.80/same-week/1.5x (+$272.77/pick modeled, boards
  +6,002/+3,301/+3,686/-2,078). The labeled correction of the
  interim 2.0x miscount (14 cells, not 12) is restated in §C4.
- Population: 248 = 246 + 2 named exclusions (SMCI CALL, UBER CALL
  2026-12-21; next-week expiry session 2027-01-07 not yet occurred;
  neither governed — governed view 40/40).
- Companions, labeled and never merged into the frozen figures:
  grid_dailyvol.py extended to 4 boards (validation (a) exact vs
  the new frozen grid; sigma ratio median 1.676) and grid_rth.py,
  the new RTH-only early-close companion (candidate set unchanged).
- REPRICE-4BOARDS.md supersedes REPRICE-3BOARDS.md (3-board figures
  kept visible): Dec-21 leg at real quotes = candidate -$8,048;
  4-board pooled candidate +$5.28/pick vs baseline +$79.85/pick.
  Dec-21 leg spend $0.0690 of its $1.00 cap. Raw .dbn caches are
  NOT in this package (kept locally under databento-pull-dec21/
  and databento-pull-3boards/); pull logs and per-pick CSVs are.
- inputs/ (per Claude's request): the four board caches, the four
  touch-shadow per-pick files, and capped_top10.py — so governed
  membership and the recorded asks can be diffed. NOTE:
  capped_top10.py carries a one-line compatibility repair
  (walk signature changed in score_top10_rule.py on 2026-12-29
  evening); governed membership for the 3 interim boards verified
  identical to the interim run. Detail: WORKLOG.md completion
  section, INPUTS.md completion note.
- Interim outputs preserved as *_interim3.* beside the new ones.
