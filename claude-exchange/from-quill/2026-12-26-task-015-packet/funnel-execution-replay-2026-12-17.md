# 0DTE Funnel — Execution Replay (2026-12-17)

**Question (Josh, approved 2026-12-17):** the funnel's record is negative — is the
problem its *entries* or its *fills*? This replays the funnel's existing recorded
trades against OPRA tape under stricter entry-execution rules, holding exits fixed.
Existing records only — no new signals, no new pick-checks (the 2026-11-25 lookup
freeze stands), no production changes.

## Verdict, plain English

**Execution discipline helps and does not rescue.** Working a mid-limit entry
instead of paying the ask-plus-a-tick recovers about **$13–14 per trade**
(+$183–185 across the scored population) and skips one illiquid name — but the
funnel stays deeply negative under every fill rule and under both scoring rulers
(best case: PF 0.57). Even buying at mid and exiting on tape, 10–12 of 14 trades
lose. The entries themselves carry no edge to rescue: the population is negative
mid-to-mid, before any spread toll. This is the opposite of the Stock Sweeps
result, where the same discipline flipped the sign — because the Sweeps episodes
were positive mid-to-mid and only the fills were bleeding. Here the fills bleed
~$13 a trade and the signals bleed ~$25–54 a trade.

## Census first

Population = the funnel's published trades in the Compass events
(kind `alert`, source `setup_study`; entries `option_setup_new`, exits
`setup_result`, paired by trial id). Full pull 2026-11-10 → 2026-12-17:

| | n |
|---|---|
| Publications (entries) | **17** |
| Closed with a recorded P&L | 15 |
| Unresolved in the record (exit_reason `observation_gap`, P&L null) | 2 |
| Replay gaps (exit cannot be repriced from OPRA tape) | 1 |
| **Scored population (all variants, both rulers)** | **14** |

- Span: first publication 2026-11-16, last 2026-12-03. No funnel publications
  appear in the events after 2026-12-03.
- As recorded, the 15 closed trades net **−$1,013.50 with 2 wins**. On the scored
  population of 14, the as-recorded net is −$1,005.20 (PF 0.002).
- **12 of the 15 recorded closes carry the live record's own `data_gap` flag** —
  their recorded exits were priced on stale/sampled quotes. OPRA tape repriced
  14 of the 15 cleanly; the one replay gap (HIMS 18P, 2026-11-16) is a contract
  whose tape has no usable exit price at the bracket flatten, and it is excluded
  from **all** variants equally.
- The 2 unresolved trades (NOK 8C 2026-11-17, UNH 350C 2026-11-24) have no
  recorded outcome to replay against and are counted here as gaps, never dropped
  silently.

## Method (frozen before scoring)

- **V0** — entry at the recorded price (ask + 1 tick at booking, as the funnel
  booked it).
- **L0** — limit at the signal-time mid (OPRA cbbo-1m bar at/before the
  publication timestamp). Fills at the first OPRA trade print at or through the
  mid within 10 minutes of publication; fill price = that print. No print →
  **skipped** ($0, counted as a skip, never a loss).
- **L0+skip** — L0 plus a chase rule: skip if the fill print exceeds the
  signal-time ask by >10%. (Result: identical to L0 on every trade. That is a
  property of the rules, not a bug — a print at/through mid is by construction
  at or below the ask, so the chase rule can never bind on a mid-limit fill.
  The chase concern belongs to ask-crossing entries, which is what V0 is.)
- **Exits** are repriced from OPRA under both recorded exit-term sets,
  identically for every variant — only the entry changes:
  - *Bracket ruler:* ±50% of the variant's own entry premium, flatten 14:55 CT
    on the entry day (the paper book's terms).
  - *Published ruler:* the setup's recorded premium stop/target and deadline
    (payload `stop` / `target` / `flatten_at`).
  - Exit trigger = first cbbo-1m bar at/after the fill whose bid crosses the
    level; exit price = first OPRA trade print at/after that minute (fallback:
    that bar's bid − $0.01). Deadline exits price at the last print at/before
    the deadline (fallback: last bid − $0.01). Fees $0.65 × 2 per filled trade,
    1 contract. No lookahead anywhere.
- Databento OPRA.PILLAR (cbbo-1m + trades), get_cost before every pull,
  spend **$0.64** of the $25 cap.

## Results — tape-repriced exits, scored population (14 trades)

**Bracket ruler (±50%, flatten 14:55 CT)**

| Variant | Filled | Skipped | Net | PF | Avg / filled trade |
|---|---|---|---|---|---|
| V0 (as booked) | 14 | 0 | −$506.20 | 0.384 | −$36.16 |
| L0 (mid-limit) | 13 | 1 | **−$322.90** | 0.570 | −$24.84 |
| L0+skip | 13 | 1 | −$322.90 | 0.570 | −$24.84 |

**Published ruler (recorded stop/target/deadline)**

| Variant | Filled | Skipped | Net | PF | Avg / filled trade |
|---|---|---|---|---|---|
| V0 (as booked) | 14 | 0 | −$883.20 | 0.009 | −$63.09 |
| L0 (mid-limit) | 13 | 1 | **−$697.90** | 0.080 | −$53.68 |
| L0+skip | 13 | 1 | −$697.90 | 0.080 | −$53.68 |

Reference: the funnel's own recorded outcome on this population (published
ruler, sampled live quotes) was **−$1,005.20**. Repricing the exits on tape
alone (V0 published, −$883.20) recovers $122 of that — the live record's
data-gap exits were worse than tape — and the mid-limit entry recovers
~$185 more. Both leaks are real; neither is the story.

**The rulers differ materially** (noted per the dual-ruler design): identical
trades score PF 0.38–0.57 under the bracket but PF 0.01–0.08 under the
published levels. The published stop/target (−30% / +60% premium, 15:00 CT
deadline) almost never pays — 12 of 14 trades lose under it even at V0 —
while the ±50% bracket catches a few runners (e.g. AMD 510P 2026-11-16:
+$290.70 bracket vs −$167.30 published, same trade, same tape).

## Observation gap

For the 13 L0-filled trades, the achievable fill vs the signal-time ask:

| Basis | Median | p90 | Range |
|---|---|---|---|
| Fill vs signal-time ask | **−3.1%** | −1.7% | −14.3% … −1.1% |
| Fill vs recorded entry | **−4.2%** | −0.3% | — |

Every filled trade's mid-print was *below* the signal ask — there is no adverse
chase gap in this population. The recorded entry convention (ask + tick, booked
~50 s after the underlying signal) systematically paid the expensive side of a
1–14%-of-premium spread. That toll is worth ~$13–14 a trade here — real money,
and roughly a quarter to a third of the bracket-ruler loss — but the trades
lose $25–54 a trade *after* the toll is removed.

The one L0 skip (HIMS 15C, 2026-12-02) never printed at/through mid in 10
minutes; its recorded outcome was +$0.70, so the skip cost a scratch, counted
honestly.

## Per-trade detail (scored population)

| Date | Contract | Recorded | V0 pub (tape) | L0 pub | V0 bracket | L0 bracket |
|---|---|---|---|---|---|---|
| 11-16 | QQQ 667C | −93.30 | −100.30 | −105.30 | −152.30 | −151.30 |
| 11-16 | AMD 510P | −158.30 | −167.30 | −131.30 | +290.70 | +326.70 |
| 11-17 | NOK 7.5P | +1.70 | +4.70 | +6.70 | +7.70 | +5.70 |
| 11-24 | AAPL 352.5P | −100.30 | −100.30 | −96.30 | −147.30 | −143.30 |
| 11-24 | AAPL 352.5P | −106.30 | −106.30 | −105.30 | −157.30 | −156.30 |
| 11-24 | AMD 410C | −193.30 | −137.30 | −106.30 | −102.30 | −71.30 |
| 11-24 | UNH 350C | −91.30 | −90.30 | −82.30 | −108.30 | −100.30 |
| 11-24 | UNH 350C | −80.30 | −68.30 | −57.30 | −72.30 | −61.30 |
| 11-24 | AMD 410C | −83.30 | −27.30 | +53.70 | +7.70 | +88.70 |
| 11-25 | KO 98C | −24.30 | −24.30 | −20.30 | −21.30 | −17.30 |
| 11-25 | NFLX 57P | −18.30 | −15.30 | −12.30 | −25.30 | −26.30 |
| 12-01 | NFLX 61P | −26.30 | −26.30 | −24.30 | +5.70 | +7.70 |
| 12-02 | HIMS 15C | +0.70 | +3.70 | skip | +3.70 | skip |
| 12-03 | BABA 87P | −32.30 | −28.30 | −17.30 | −35.30 | −24.30 |

## Caveats

- **n = 14.** This is the funnel's entire published history, not a sample —
  the conclusion is about this record, and the record is uniformly negative
  enough that sampling noise is not a plausible rescue (2 recorded wins in 15;
  best variant PF 0.57).
- Tape exits use 1-minute quote bars to trigger and trade prints to price;
  the live books trigger on a sampled quote stream. Where the two disagree,
  tape is the more honest record — and the comparison across variants is
  unaffected, since exits are identical within each ruler.
- Signal-time mid/ask come from the cbbo-1m bar containing the publication
  minute; the funnel's own recorded selection quote (a live snapshot seconds
  earlier) differed by a few cents on some trades. The frozen convention is
  the cbbo bar, per the fill-quality study's Phase-1 rule.
- Recorded closes flagged `data_gap` (12 of 15) are included in the
  as-recorded figures, matching the funnel's own published-book accounting;
  the replay scores them from tape on the same footing as the rest.

## Bottom line

Execution discipline is worth ~$13–14 a trade to this funnel and should be
the standing entry rule for anything of this kind — but it recovers a third
of the loss at best. **The funnel's problem is its entries.** Under the
friendliest ruler and the friendliest fills, the published record is still
−$322.90 with PF 0.57 over its whole history. There is no fill rule under
which these signals make money, because they lose money mid-to-mid.

*Working files (census, scorer, per-trade results, spend log):
`hidden_files/funnel-execution-replay-2026-12-17/`. Databento spend: $0.64.*
