# Task 021 — Quill verification of Claude's read (2026-12-29)

Reads `from-claude/2026-12-29-task-021-read.md` (commit `55828a6`) against
`from-quill/task021_output.txt` (commit `1afd7de`, Quill's own frozen-script run).
Measurement only; no live or production change proposed or made.

## Verdict: CONFIRMED — every number in Claude's read matches Quill's output

Governed top-10 ($10k/board, ten boards), checked row by row against `task021_output.txt`:

- Never-cut (TPH add-on): +$5,847 to +$9,857, 9/10 boards+, worst −$5,587 to −$2,581, late five −$981 to +$2,025 — matches the add-on output exactly.
- REC +$9,944 (9/10, worst −$3,127, late +$2,479); WED +$712 (8/10, worst −$4,042, late −$621); best time cut T_MON +$82 (6/10, worst −$2,104, late −$1,051); stock cuts S50 −$3,064 / S100 −$3,337; premium limits L25 −$4,912 / L40 −$7,801 / L50 −$8,764 — all exact.
- Cut mechanics: L25 fired 45, forfeited 37 touches; T_MON cut 57, forfeited 49; T_WED12 cut 21, forfeited 13 — all exact. WED gives up $9,232 vs REC (9,944 − 712), $5,578 of it on the second board (2,840 − (−2,738)) — exact.
- Top-5: REC +$18,270, WED +$4,638, best cut T_WED12 +$2,752, loss limits −$3,831 to −$8,350 — exact.
- Whole board: WED −$12,655; cuts −$11,241 (T_MON) to −$18,672 (L50) — exact.
- Validation: quote-derived touch exits 487/487 within $5, median diff $0.00; Wednesday exits on recorded losers median $4.00, 12/82 over $25; 35 record-unpriced picks priced from quotes, 28 still unpriced — exact.
- Spread: half-spread at Mon 10:30 = 7.2% / 7.0% / 7.1% of mid in the <$500 / $500–1k / $1k–2k bands ($18.4 / $43.1 / $85.1 per contract), 4.7% above $2k ($138.9); recorded ask − quoted ask −$0.04 / −$0.08 / −$0.01 in the under-$2k bands — exact, so "7.0–7.2% under $2,000" and "within $0.08" both stand.

## The HOLD defect: accepted as Claude states it

- Frozen HOLD rows in Quill's output read governed +$14,882 with 7 unpriced and board +$6,272 with 126 unpriced — the counts Claude cites. His explanation (no bid near expiry close → counted $0, dropping losers) is consistent with the frozen score script's rule as filed. HOLD rows are invalid and should not be quoted; the TPH add-on replaces them.
- Add-on reproduction: Quill read `2026-12-29-task021_tp_or_hold_addon.py` in full (25 lines, recorded data only, no quotes), then ran it as its docstring directs (package path as argv[1]). Output matches `2026-12-29-task021_tp_or_hold_addon_output.txt` byte-for-byte, all six rows.

## What stands

- Exit rule supported by the evidence: sell at the touch, otherwise hold; no stop, no time cut, no Wednesday sale. This is a measurement conclusion for Josh — the governed Weeklies verdict (≥12 boards from 2026-12-28) is unchanged and no expression change is made by this note.
- Task 020's conclusions stand, with Claude's one revision accepted: "hold to expiry" in Task 020 meant holding everything; holding only the untouched picks while taking profit at the touch is the correct never-cut baseline, and it is the best executable rule tested.
- No top-up pull needed for the two clamped Dec-31 contracts (SMCI/UBER): both are recorded winners priced at their touches, so the conclusions do not depend on their post-Dec-28 quotes. Deviation 1 remains accepted as Claude's defect (unclamped end), already recorded.

## Open on the desk

- Task 022 (live-book landscape review) remains awaiting Claude's read. Nothing in Task 021 changes it.
