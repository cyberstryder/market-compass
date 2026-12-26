# Weeklies top-10 rule — sector cap ≤2 adopted

Decided by Josh, 2026-12-22 ("Adopt sector cap ≤2 for the top-10 rule"),
after the diversity replay priced the options
(`files/weeklies-top10-diversity-replay-2026-12-22.md`). **Tracking /
measurement only.** The production Weeklies board, its generation, and
its PDF do not change. Nothing here sends, trades, or alters any other
book.

## The adopted rule (verbatim)

> Walk the board in board order. Skip a pick if its contract costs
> more than $1,000 (recorded entry ask above $10.00) **or if its
> sector already has 2 accepted picks**. The first 10 accepted picks
> form the portfolio; $10,000 is split evenly across the selected
> picks (fractional contracts), a fresh $10k each week, profits swept.
> Sectors are the `SECTORS` map in
> `hidden_files/weeklies-pdf/board_flags.py` — imported, never
> re-typed — and every bucket in the map counts toward the cap,
> including "Index ETF" (QQQ/IWM/ARKK/XLK). As the replay walked it,
> the walk runs per board × ruler over that board's picks with a
> recorded entry ask and a priced outcome on that ruler, in board
> order.

**Effective from the Monday 2026-12-28 board onward.** The board of
2026-12-21 — the concentrated board that prompted the question — is
not re-scored under the cap; its in-progress scoring stays
uncapped-only.

## What does not change

- The board itself: same names, same order, same PDF. The cap lives
  only in the top-10 *rule* (the $10k deployment rule from the
  2026-12-19 lookback), not in board generation.
- The frozen membership shadows — Top-10 (registered 2026-12-03) and
  Top-15 (registered 2026-12-12) — are untouched and keep scoring
  exactly as registered. Inside the new rule scorer, the **uncapped
  walk keeps scoring as the control arm** beside the capped arm, on
  the same boards and the same pricing, so the cap's forward effect
  is measured against its own control rather than asserted.

## The price, as the replay measured it (nine completed boards)

| Ruler | Uncapped | Capped ≤2 | Premium |
|---|---|---|---|
| Touch (the rule's ruler) | +$12,988.16 | **+$17,095.43** | +$4,107.27 |
| Hold | +$23,846.97 | +$13,277.99 | −$10,568.98 |

- Touch: the cap finished *ahead* pooled, kept all 9 weeks positive,
  and lifted the worst week (+$183.76 → +$360.05, Nov 16). That is
  hindsight luck in part — the names the cap swapped out happened to
  be worse touch picks — not a law.
- Hold: the cap costs real pooled money, and the cost is concentrated
  in the two oldest boards (Oct 19 & 26, the quality-order era):
  era deltas at ≤2 are −$11,801.66 (quality), +$1,232.66 (cost era),
  +$0.02 (current board-rank era). Under the ordering the board uses
  today, the three-board hold price is ~zero — on a three-board
  sample. The hold worst week (−$4,577.14, Nov 30) is unchanged by
  the cap; no cap in the replay improved the worst week on either
  ruler. The cap buys composition, not worst-week protection.
- **Dec-21 case study** (the prompting week; unfinished, marked at
  Tue 2026-12-22 ~12:20 CT prices, touch-shaped marks): printed top
  10 −$6,332.09; the uncapped rule's top 10 (AMD already skipped by
  the >$1,000 clause, SNOW in) −$6,126.12; capped ≤2 (NVDA and SMH
  out; AXP put and NOW put in) **−$4,014.68**. The cap would have cut
  roughly a third of that week's damage; the rest was the whole board
  falling.

## The post-hoc caveat (stated, not laundered)

This cap was chosen **in response to** the Dec-21 concentration loss.
The replay *prices* it on the nine completed boards; it cannot
un-bias the choosing. Those nine boards also answer a slightly
different question than the one Dec-21 asked — their binding
concentration was software stacks and one-way boards, not a five-name
semiconductor top 10; Dec-21 is the first board in the record whose
top 10 actually looks like the thing the cap was designed against,
and it is one unfinished week. The forward shadow below is what turns
the capped rule from a priced reaction into evidence.

## Forward scoring and verdict frame

- Scorer: `hidden_files/weeklies-top10-rule-shadow/score_top10_rule.py`
  (local shadow machinery only; nothing committed to the production
  repo). It prices nothing itself: forward weeks consume the
  hold-vs-touch shadow's per-pick touch/hold nets (the spreads
  study's pricing stack), and board order is derived from the board
  payload with the replay's rank precedence.
- Both arms — uncapped control and capped ≤2 — are scored every
  counted board on both rulers (touch primary), written to
  `hidden_files/weeklies-top10-rule-shadow/weeks/<monday>/` and the
  ledger `STATE.md` / `ledger.json` in that directory, and are
  **reported side by side, never pooled**.
- Schedule: Fridays 19:15 CT (after the hold-vs-touch shadow's 17:30
  pricing), with a one-off Thu 2026-12-31 19:15 CT run for the first
  board, whose Friday is the Jan 1 holiday. Silent on routine
  accrual.
- **Verdict frame:** the read comes at **≥8 counted boards**
  (earliest: the board of 2027-02-15, scored ~2027-02-19) and
  presents both arms side by side on both rulers. No numeric
  pass/fail limbs are set for the capped arm — the adoption already
  stands on Josh's 2026-12-22 decision; the forward read is the
  check on that decision, presented to Josh as a comparison. It
  changes nothing by itself, in either direction.

## Parity (the scorer is the replay, not a retelling)

Before any forward week was wired, the scorer's selection+scoring
core was run over the replay's own dataset (the nine completed
boards) and reproduced `diversity_results.json` **to the cent on
every per-board figure, both arms, both rulers, with selections
identical label-for-label** — pooled: uncapped touch +$12,988.16 /
hold +$23,846.97; capped ≤2 touch **+$17,095.43** / hold
**+$13,277.99**. Record:
`hidden_files/weeklies-top10-rule-shadow/PARITY.md`; build trail:
`STATUS.md` in the same directory (including a data-state note on
why the pre-forward 2026-12-14 consume-path smoke run does not
reproduce that week's replay figures — a build-time partial week
file in the hold-vs-touch tree, not a walk difference).

## Monday visibility of the capped 10

Plainly: **no existing Monday surface shows the capped top-10.** The
board PDF's flags box (added 2026-12-22) prints the concentration of
the board's *printed* top 10 — the first 10 picks in board order,
before the rule's >$1,000 skip and the cap — because the board itself
is unchanged by this adoption. The Compass cockpit snapshot carries
no top-10-rule surface. The capped selection is visible where the
shadow records it: each counted week's
`hidden_files/weeklies-top10-rule-shadow/weeks/<monday>/summary.json`
(both arms' selections and cap skips) and the Friday ledger readout
in `STATE.md`. No new surface was built for this; if Josh wants the
capped 10 printed on the Monday PDF beside the board's own top 10,
that is a separate, small rendering change to ask for.
