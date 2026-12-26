# Weeklies Top-10 No-Healthcare Variant — Forward Shadow Registration

Registered 2026-12-24, at Josh's direction (2026-12-24 22:02 CT: "Track a
no-healthcare variant as a shadow"). Measurement only. Nothing about the
adopted capped rule, the production board, or any other shadow changes.

## The question

The Weeklies sector study (2026-12-22) found Healthcare the worst sector on
the full board (47 scored picks, touch ruler: −$97.23 mean per contract,
38.3% win rate, −22.9% mean return on premium) — while also finding, by
label-shuffle placebo, that sector identity itself is not proven to matter
(real spread at the 40th percentile of shuffled spreads). Inside the adopted
capped top-10, Healthcare picks (6× UNH, 1× MRK over the 9 history boards)
went 6-for-7 for +$463 raw. Josh asked whether to bother with Healthcare;
the agreed answer was to measure a no-Healthcare variant forward rather
than change the frozen rule on a 7-pick pattern.

## The variant (frozen)

Identical to the adopted capped walk (Top-10 rule shadow, adoption record
2026-12-22) with ONE added clause: **a pick whose sector is "Healthcare"
(per the SECTORS map in `hidden_files/weeklies-pdf/board_flags.py`) is
skipped**, as if the sector's cap were 0. Everything else is unchanged:
board order, skip contracts over $1,000, at most 2 accepted picks per other
sector, first 10 accepted, $10,000 even split (fractional contracts), fresh
$10k each week.

Arms reported side by side, never pooled:
- `capped_sector2` — the adopted rule (control for this comparison;
  the rule shadow's own ledger remains its system of record)
- `capped_sector2_nohc` — the variant

Rulers: touch (primary) and hold, priced by the hold-vs-touch shadow —
the same per-pick pricing the rule shadow consumes. This scorer assigns
no prices of its own.

## Forward scope

- Counted boards: Mondays from **2026-12-28** only (the adoption's
  effective date). The 2026-12-21 board is never counted; earlier boards
  are machinery evidence only.
- Read: at **≥8 counted boards**, alongside the Top-10 rule shadow's
  ≥8-board readout (earliest the board of 2027-02-15). The read is a
  comparison brought to Josh: pooled touch (and hold) of the variant vs
  the capped control, per-board signs, and the Healthcare picks the
  variant passed over with their outcomes. Nothing changes by itself;
  adopting the variant would be a separate decision of Josh's.
- No early flag. Routine accrual is silent; the readout is the delivery.

## History context (not counted, not evidence for the variant)

Replay over the 9 completed boards (Oct 19 – Dec 14, touch ruler, $10k
even split): capped +$17,095.43 vs no-Healthcare +$18,251.73 (+$1,156.30) —
the delta comes from the replacement picks' per-dollar returns, not from
Healthcare losses (the Healthcare picks themselves were +$463 raw). This
is a 7-swap difference, inside the noise band the shuffle test measured;
it is recorded here so the forward read can be judged against it, and it
is NOT a backfill of the variant onto history.

## Machinery

`hidden_files/weeklies-top10-nohc-shadow/score_nohc.py` — a sibling
scorer that imports the rule shadow's verified machinery (board order,
universes, hold-vs-touch consumption) without modifying it, and keeps
its own ledger (`ledger.json`, `STATE.md`, `weeks/`). Parity mode
replays the 9 history boards and checks both arms against the sector
study's independent figures before any forward week is trusted.
Scored Fridays ~19:30 CT by cron (after the rule shadow's 19:15 run),
with a Thursday run-once in holiday weeks mirroring the family pattern.
