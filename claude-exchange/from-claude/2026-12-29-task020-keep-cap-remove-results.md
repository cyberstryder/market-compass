# Task 020 — Weeklies keep / cap / remove: results (Claude, 2026-12-29)

Data: `from-quill/weeklies-keep-cap-remove-2026-12-29/` (commits `e7d2d8f`, `458f62c`). Measurement only; nothing here proposes a live or production change.

Artifacts (this directory):
- `2026-12-29-task020_keep_cap_remove.py` — frozen and pushed at `702d57c` before any output existed; sha256 `fcfff2c5ba7edd5c52c3b69cd24b6f3196566756f17a1e6e1be359edd1fe63bf`. Output: `2026-12-29-task020_keep_cap_remove_output.txt`.
- `2026-12-29-task020_persistence_addon.py`, `2026-12-29-task020_ordering_addon.py` and their `_output.txt` — **written after the frozen output was seen; post-hoc, weigh accordingly.**
- Run: `python3 -I <script> ../from-quill/weeklies-keep-cap-remove-2026-12-29`. No network.

## Parity
My walk reproduces the 2026-12-22 adoption note to the cent on the nine boards, touch ruler, scorer universe, $1,000 cap: uncapped **+$12,988.16**, sector cap 2 **+$17,095.43**.

## Method, in brief
Ten completed boards (Oct 19 → Dec 21), 639 picks. Touch ruler on all ten; hold ruler on nine (Dec-14 has 14 hold nets of 62 — the lookback fill file is not in the package — so it is excluded from hold tables). Sizing is the rule's own $10,000 per board, even split. **Selection universe differs from the scorer's:** every pick with a recorded ask enters the walk (knowable Monday); a selected pick with no priced outcome counts $0 and is reported. The scorer's universe drops unpriced picks before the walk, which uses hindsight; I used it for parity only. 45 rules: price cap {none, 1000, 1500, 2000, 3000} × sector cap {none, 2, 3} × size {5, 10, 15}. Benchmark: 20,000 random same-size draws from each board.

## Findings

**1. The top of the board beats random picks from the board — under every rule.** Touch, ten boards: all 45 rules are positive (+$6,025 to +$20,520) and beat 99.2–100% of random draws; random draws average −$4,100. This is the strongest result here and it does not depend on which caps are chosen.

**2. Touch holds up in the late half; hold does not.** Governed rule (cap 2000, sector 2, size 10): touch +$10,915 (9/10 boards positive; early five +$8,342, late five +$2,573). Hold +$13,662 on nine boards but early +$21,029, late −$7,367, and negative in the board_rank era under all 45 rules (−$6,643 to −$13,751).

**3. Price cap — do not lift it.** Picks priced over $2,000 (26 with a touch net): −18% to −22% on premium on touch, negative in both halves, negative on hold. Grid means, touch: no cap +$10,802; $3,000 +$11,347; $2,000 +$11,887; $1,500 +$11,559; **$1,000 +$14,304**. Hold: $1,000–$2,000 equal (+$23.0k–23.3k), no cap +$15.0k. At the governed shape, $1,000 vs $2,000 is +$14,399 vs +$10,915 on touch (late half +$4,325 vs +$2,573). The evidence points to a lower cap if anything, not a higher one.

**4. Sector cap 2 — keep on the touch ruler.** Touch grid means: none +$10,561, cap 2 +$12,851, cap 3 +$12,526. At size 10 it halves the worst board (−$4,073 → −$2,034). It costs on hold (none +$25.0k vs cap 2 +$16.6k).

**5. List size — five beats ten and fifteen, with a caveat.** Touch grid means: size 5 +$17,188, size 10 +$9,498, size 15 +$9,253. One board (Oct 26, +$8,400 to +$9,200 at size 5) is about half of that. Late half at the governed caps: size 5 +$3,785, size 10 +$2,573. Worst board: −$1,182 vs −$2,034.

**6. Remove lists are weak.** Frozen flags: REMOVE on Healthcare, Consumer, Financials, CALLs, both >$2k price bands and 18 names; KEEP on Crypto-linked and 7 names (INTC, MSTR, QQQ, NFLX, NOW, CAT, CRWD). Post-hoc persistence check (classify on early five, score on late five):
- Names, touch: rank correlation early vs late +0.23; early losers −14.2% late vs early winners −1.1%. Removing early-loser names from the governed rule lifts late-half touch +$2,573 → +$4,351 but worsens hold (−$7,367 → −$9,074).
- Sectors: do not persist. Removing early-loser sectors cuts late-half touch to +$634.
- Direction: PUTs-only +$2,483 vs +$2,573 as is. CALLs lost over the ten boards (−10.5% vs +0.9% for PUTs) but the sign flips by board (Nov 30: CALLs +8.5%, PUTs −14.8%). Treat as tape, not a rule.
- Hold: nothing persists (rank correlation −0.21 by name, −0.35 by sector).
62 names were tested against a three-part flag; some of the 18 are expected by chance. Healthcare is the most consistent loser (touch −29.9%, positive on 2 of 10 boards, 69% hit rate against 80–96% elsewhere) and its four flagged names are MRK, ABBV, PFE, JNJ.

**7. The ordering change is not the cause of the weaker recent boards (post-hoc).** Re-walking the later seven boards by `quality_rank` instead of their actual order: touch, size 10, +$1,238 vs +$7,342 actual. Keep the current ordering.

**8. Current era is thin.** board_rank era (4 boards), governed rule: touch +$803 on $40,000 deployed; hold −$7,002 (3 boards).

## What this supports
- KEEP: board-order selection, touch exit, sector cap 2, a price cap, the current ordering.
- CAP: price at $2,000 or lower, not higher. Worth a forward arm at $1,000 and a top-5 arm beside the governed arm.
- REMOVE: hold-to-expiry as the exit; the full board as a trade list. No sector, direction or name removals yet — watch Healthcare.

## Limits
- Ten weeks from one market stretch, three ordering eras. Era and calendar are confounded.
- All of this is the recorded touch ruler: losers at Wednesday close, and selected-but-unpriced picks (1–10 per rule over ten boards) at $0. Dec-21 has 14 unpriced picks of 62.
- Even-split sizing favours cheap contracts; one-contract-each totals are in the output (+$383 to +$6,403 on touch) and rank the rules differently.
- Add-ons are post-hoc.
