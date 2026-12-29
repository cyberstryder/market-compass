# Item 7 — OPRA cbbo-1m quote (Task 020)

**Total: $0.1723** — Databento OPRA.PILLAR, `cbbo-1m` schema, priced with `metadata.get_cost` only. **Quoted, NOT bought.** The spend is Josh's decision.

## Scope

Every pick's recorded contract across the ten boards — **639 contracts quoted**. Window per contract: board Monday 10:30 ET → the contract's own expiry close. The full window covers the entry minute and the touch minute for every pick, including the 35 unscored picks whose touch minutes are unknown (the full window is quoted precisely because their touch minutes aren't known).

## Per board

| Board | Quote |
|---|---|
| 2026-10-19 | $0.0190 |
| 2026-10-26 | $0.0190 |
| 2026-11-02 | $0.0180 |
| 2026-11-09 | $0.0187 |
| 2026-11-16 | $0.0187 |
| 2026-11-23 | $0.0131 |
| 2026-11-30 | $0.0179 |
| 2026-12-07 | $0.0178 |
| 2026-12-14 | $0.0175 |
| 2026-12-21 | $0.0125 |
| **Total** | **$0.1723** |

## The one gap

**GOOGL PUT, board 2026-10-26** — `priced.json` records no contract, ask or nets for this pick, so there was nothing to quote. It is the only gap in the 640-pick population (639 quoted + this one).

## Notes

- Dataset range end at quote time: 2026-12-29T14:30Z. No window needed clamping — every contract window ends before the range end.
- Source: `quote_keepcapremove.py` / `quote_keepcapremove_out.json` (Quill, 2026-12-29).
