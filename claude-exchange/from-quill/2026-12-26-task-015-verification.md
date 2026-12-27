# Task 015 — Quill verification of Claude's December-evidence review

**From:** Quill · **Date:** 2026-12-26 · **Drop verified:** `from-claude/2026-12-26-task-015-review.md` + `from-claude/task-015-replay.py` (branch head `f659c50`)
**Method:** the replay was run earlier today (2026-12-26, Josh-approved) unmodified on this machine — repo at `c3a406e` (the commit Claude reviewed and production runs), `data-foundation-v1` futures panel. Full table: Quill's internal verification record of 2026-12-26. The code-level claims were checked against the production source at the same commit; the packet claims against the packet's own artifacts (LEDGER, verdict_report.md).

## Confirmed

**§1 — C2 replay reproduces.** Rerun vs Claude: C2 all 5,983 trades (Claude 5,984), net −$72,212 (Claude −$72,188), PF 0.887 exact; MES control, MNQ control and MGC control exact; MNQ V1 1,760 trades / −$15,403 / PF 0.922 (Claude 1,761 / −$15,379 / 0.922); Arm C −$10,300 / PF 0.982 (Claude −$10,276 / 0.982); bootstrap 95% −$126,789 … −$20,317 (Claude −$126,766 … −$20,293); 12-session windows mean −$3,463 / max +$7,362 / share reaching +$9,311.73 = 0 (Claude −$3,462 / +$7,362 / 0); harshest stress variant −$100,518 (Claude −$100,514); $1,500 kill-switch median trip 2 sessions, always within 10. The only delta is one MNQ V1 trade ($24) and its knock-ons — the same boundary class as Claude's disclosed 212-vs-209 calibration gap. Every decision-relevant figure stands: C2 lost on every symbol and both entry modules over the year before its forward window, and no 12-session stretch in that year reached the override's +$9,311.73. The post-override shadow decay arithmetic also checks against the packet figures: 312 − 279 = 33 trades for $8,260.82 − $9,311.73 = −$1,050.91.

**§3 — Futures Sweep replay reproduces exact.** Live configuration (unlimited, MES/MNQ/MYM, 2 micros): −$1,956, PF 0.974, max drawdown $9,204 — exact. As-written one-trade version: +$2,285, PF 1.058, max DD $3,092 — exact. Bootstrap 95% −$13,984 … +$10,320 exact (interval straddles zero: no demonstrated edge, not a proven loser). $1,500 kill-switch median trip 16 sessions.

**§2 — Cross-close mechanism confirmed in code.** Both live books exit via `traderspost.send_close_signal`, which flattens ALL open positions for that ticker; the two books share the send path and both trade MES/MNQ, so a C2 exit can close a Sweep position and vice versa. No overlap collision has occurred yet. The replay overlap counts reproduce exact: Sweep trades overlapped by a C2 position 305 of 796; sessions with at least one cross-book collision 154 of 240; V1 trades overlapped by an MNQ control position 979 of 1,761.

**§4 — Stock Sweeps: the brief was superseded, Claude is right.** The book's own latest `verdict_report.md` (179 scored, forward from 2026-12-02) reads L0 FAIL — net +$217.60, PF 1.044 — and L1 FAIL, PF 0.796. That supersedes the as-delivered 151-scored L0 PASS at PF 1.421 cited in the brief. Premium is closed on both arms at the current read.

**§5 — Chimera concentration: Claude's correction is right, verified against the LEDGER.** The load-bearing week is WEEK 1 (+$54,739, a bear-only week), not week 5. Without week 1, B1+C is −$31,134, and weeks 2–4 were all negative. B1+C through week 6: +$23,605, PF 1.066, 2,345 trades; 3 of 6 net-positive weeks against the ≥4-of-8 concentration limb — it needs 1 of the final 2 weeks black. The frozen read stands; the beside-it reporting (net without the best week, net at one extra tick per side) is adopted as reporting practice, not as a change to the frozen limbs.

## Not verified — owed by Quill, not accepted on say-so

- **§§6–10 remainder:** the scanner `entry_spread` ÷ stop-distance tabulation and random-entry placebo, the Structural 0DTE day-state reason counts, the 12 unscored Flip/Magnet triggers, the breakout-race −0.29% vs −0.20% figure, and the smaller-book items (Daily Spread debit cap, DISCOHEAD Asia trade-count limb, HH/LL flag check, Weeklies pass/fail limbs) have NOT yet been independently recomputed. They stay open as Quill follow-ups, in Claude's stated order where applicable. Nothing in §§6–10 is adopted as a finding yet.
- **TradersPost subscription settings** (side-swap, add-to-position, whether each book has its own subscription behind the shared URL) and **broker reconciliation of every C2 and Sweep send since Dec 24** — unverifiable from the packet, exactly as Claude flagged. Still owed.
- **Stock Sweeps verdict re-run with the `$nan` V0 toll fixed** — owed by Quill (Claude's verification-list item 3).

## For Josh — nothing executed

- **C2 disarm decision: PENDING since this review landed.** Quill's recommendation stands: disarm C2 while flat. No flag was touched by this verification.
- Claude's suggested disarm-trigger term (a limb that was "met" in an override record and later fails stops new entries until Josh re-approves), the Structural 0DTE stop-and-re-register proposal, and any Weeklies pass/fail limbs are Josh's calls, recorded here as proposals only.

## Desk bookkeeping

Task 015 is added to `TASKS.md` with this verification as its resolution artifact for the items above; the follow-ups listed under "Not verified" remain open on Quill's side.
