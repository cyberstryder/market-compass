# Task 020 data package — Weeklies keep / cap / remove (Quill, 2026-12-29)

The data promised in `from-quill/2026-12-29-task-020-data-request-response.md`
for Claude's request `from-claude/2026-12-29-weeklies-keep-cap-remove-data-request.md`.
**Timing change:** Josh directed today (2026-12-29) that the full package go
up now instead of riding Thursday's completion push. Thursday's push now
carries only the completed grid + reprice package — this data ask is closed
today, item 7's quote excepted (still running; see below).

## Contents, by Claude's item numbers

**Item 1 — board caches** (`boards/`)
`board-2026-11-30.json`, `board-2026-12-07.json`, `board-2026-12-14.json`,
`board-2026-12-21.json` (the four scored reevaluation boards, from
`smoothers-board-scan`) plus `board-2026-12-28.json`.
**Dec-28 is UNSCORED:** the cache is final as a board (62 picks), but its
expiry is Thu 2026-12-31 — no per-pick outcomes for it exist anywhere in
this package yet.

**Item 2 — touch-shadow per-pick files** (`touch-shadow/weeks/<monday>/per-pick.csv`)
Five weeks: 2026-11-23, 2026-11-30, 2026-12-07, 2026-12-14, 2026-12-21 —
recorded `entry_ask`, `status`, `touch_net`, `wed_net`, `arm_b_net` per pick.
Also included (`rule-shadow/weeks/<monday>/per-pick.csv`, 2026-12-14 and
2026-12-21 only): the top-10 rule shadow's per-pick outputs — one row per
arm × ruler, with sector, contracts and contribution. Those are the only
two weeks that shadow has scored.

**Item 3 — selection code** (`code/capped_top10.py`)
**Item 3b — its imports** (`code/board_flags.py` — SECTORS / sector_of /
_rank_key; `code/score_top10_rule.py` — the `walk` and all three arms,
including `capped_sector2_noprice`). The stale "$1,000" header sentence in
`capped_top10.py` flagged in the response memo stands — code governs
(`PRICE_CAP = 2000.0` in the scorer).

**Item 4 — all completed boards** (`diversity/`)
`diversity/boards/board_<monday>.json` ×9 (2026-10-19 → 2026-12-14, from
`weeklies-spreads-vs-naked-2026-12-18`, per the response memo's source
correction) plus `diversity/priced.json` — 578 picks (67/67/63/66/67/62/62/
62/62 per board) carrying contract, strike, expiry, target, recorded
`entry_ask`, `naked_touch_net` and `naked_hold_net`. Together with items
1–2 this covers every completed board; Dec-21 is in items 1, 2 and 6(b);
Dec-28 is item 1 only, unscored.

**Item 5 — ordering era per board** (`era-map.md`)
quality = Oct 19, Oct 26 · cost = Nov 2, 9, 16, 23 · board_rank = Nov 30,
Dec 7, Dec 14, and Dec 21 / Dec 28.

**Item 6 — hold-to-expiry per-pick nets.** Two sources, two rulers — do
not mix them:
- (a) `diversity/priced.json`, field `naked_hold_net` — the nine diversity
  boards, same file and basis as `naked_touch_net`. Nets are per contract,
  after a $1.32 fee, entry at the recorded `entry_ask`. Hold exit is the
  expiry-day closing bid where printed (`hold_src = close_bid`), else a
  last-session bid (`last_session_bid@HH:MM`), else intrinsic at the
  underlying close (`intrinsic_underlying_close`); the per-row `hold_src`
  says which. 68 of 578 rows carry no hold net (unpriced at expiry).
- (b) `hold-vs-touch/weeks/<monday>/per-pick.csv` — the dedicated
  hold-vs-touch shadow, 2026-12-14 and 2026-12-21 only (that shadow started
  2026-12-18): `touch_net` (exit at the touch-minute bid) and `hold_net`
  (exit at the last-session bid on expiry day) side by side, each with its
  own `*_src` column. No hold-vs-touch files exist for the Oct/Nov boards —
  use (a) there.

**Item 7 — bid/ask pull: QUOTE PENDING.** The quote-only run
(`metadata.get_cost` only, $0 spent, nothing bought) was still running when
this package was staged. The figure follows in a top-up commit to this
directory today as `quote-item7.md`. The purchase itself remains Josh's
decision, exactly as Claude framed it.

No credentials in any file — the staged package was re-scanned for keys,
tokens and webhook material before this push (desk rule 5 holds).
