# Daily Spread paper book — first full record readout (2026-12-25)

Read from production on 2026-12-25 via the book's new read path,
`GET /api/admin/daily-spread-export` (cron-token gated, read-only),
shipped in commit `c3a406e19eb2783bd3b58cf68ac97187158d41b8` and
verified live on the dashboard (revision `c3a406e…` on /health).
Until today the book's day records existed only as engine state
rows with no read path (blind spot documented 2026-12-17); every
figure below is the book's own stored record, and the exported
closed rows reconcile exactly with the stored ledger (6 trades,
net +$181.00 both ways).

The book: SPY 3-wide 0DTE vertical, 2 contracts, selection from
TraderMatrix GEX (frozen flip + strongest magnet), entry on a
5-minute close through the trigger at the spread mid, exits at
TP $2.25 / stop 0.50× debit / flip invalidation / 14:55 CT hard
exit. Registration: files/daily-spread-paper-registration-2026-12-13.md.

## Day by day

| Date | Outcome | Spread | Spot / flip at selection | Entry debit | Exit | Net |
|---|---|---|---|---|---|---|
| Mon 2026-12-14 | No trade — selection window missed (the Sun-night date bug day; fixed that evening) | — | — | — | — | — |
| Tue 2026-12-15 | **TP** | Put 695/692 | 695.04 / 715.36, magnet 695 (score 54) | 1.21 (est. 1.02 at selection) | 2.32 | **+$222.00** |
| Wed 2026-12-16 | Data gap — put 690/687 selected, trigger never priced, no fill | Put 690/687 | 690.41 / 718.60 | — | — | — |
| Thu 2026-12-17 | Hard exit (EOD) | Call 712/715 | 711.69 / 704.99, magnet 715 (69) | 2.205 | 2.19 | −$3.00 |
| Fri 2026-12-18 | Hard exit (EOD) | Call 721/724 | 720.75 / 716.95, magnet 725 (100) | 2.07 | 2.05 | −$4.00 |
| Mon 2026-12-21 | **Stop** | Call 732/735 | 731.16 / 718.47, magnet 735 (70) | 1.22 | 0.29 | −$186.00 |
| Tue 2026-12-22 | Hard exit (EOD) — the day Lor3zz posted NO TRADE; the book's own recipe took the trade | Call 728/731 | 727.89 / 722.38, magnet 733 (100) | 0.36 | 0.32 | −$8.00 |
| Wed 2026-12-23 | **TP** | Call 729/732 | 728.87 / 724.52, magnet 730 (100) | 1.45 | 2.25 | **+$160.00** |
| Thu 2026-12-24 | No fill — call 741/744 selected, trigger never printed | Call 741/744 | 740.04 / 726.33, magnet 745 (77) | — | — | — |

## Cumulative tally (the stored ledger)

- Traded (closed) days: **6** — 2 wins, 4 losses
- Net: **+$181.00** (ask-crossed basis: +$166.00)
- Gross profit +$382.00 / gross loss −$201.00 → **PF 1.900**
- Halves: first half (Dec 15–18) **+$215.00**, second half (Dec 21–23) **−$34.00**
- No-trade / no-fill days: 3 (Dec 14 window missed, Dec 16 data gap, Dec 24 no trigger)
- First trade: 2026-12-15

## Against the frozen verdict

Verdict at ≥40 traded days AND ≥8 weeks: net > 0, PF ≥ 1.20,
halves positive; early flag at −$1,500.

- Traded days: 6 of 40 · Weeks: ~1.3 of 8 · Net positive ✓ · PF 1.900 ✓ (so far) · Halves: second half negative ✗ (so far) · Early flag: not tripped
- Far too early to read anything into it — six trades, and the
  two TPs are carrying four small-to-one-large losses. The point
  of today is that the record is now countable at all.
