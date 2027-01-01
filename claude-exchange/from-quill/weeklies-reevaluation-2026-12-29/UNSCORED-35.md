# The 35 unscored picks — full accounting (Weeklies reevaluation, 2026-12-29)

The four scored forward boards carry 248 picks in the touch shadow's
per-pick ledger (`weeklies-touch-shadow/weeks/<board>/per-pick.csv`).
213 carry an Arm B (touch-ruler) net (`arm_b_net`); these 35 do not.
The touch shadow's frozen rule (score_week.py, 2026-11-28) counts
UNRESOLVED / unpriceable picks in a named unscoreable bucket and never
estimates them. This file is that bucket, pick by pick.

Reason split:

| Reason | n |
|---|---|
| UNRESOLVED / (blank) | 19 |
| WIN / unpriceable_no_quote | 14 |
| WIN / unpriceable_no_entry_ask | 2 |

Recorded premium P&L: the touch-ruler figure (`touch_net`) is empty for
all 35 — that is what "unscored" means here. 33 of the 35 do carry
a recorded Wednesday-ruler figure (`wed_net`, entry at the recorded ask,
Wednesday cohort value, same $1.32 fee convention): those sum to
**−$7,281.56**. The 2 picks with no figure of
any kind are the two `unpriceable_no_entry_ask` picks (MAR 2026-11-30,
MA 2026-12-14) — the same two board picks that carry no recorded ask
and so can never enter the governed walk either.

Grid population note: a pick can be unscored in the ledger yet still
enter the payoff grid (the grid needs only the underlying path and a
sigma). "In grid" below says whether the pick is in this run's grid
population; the 2026-12-21 picks are not, because their expiry
sessions (Dec 30–31) had not occurred on the run date — see RESULTS.md.

| Board | Ticker | Dir | Contract | Status | Reason (scorer's own fields) | Entry ask | Wed-ruler P&L (recorded) | Governed top-10 | In grid |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | ABNB | PUT | ABNB261204P00177500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 4.35 | -235.32 | no | yes |
| 2026-11-30 | ARKK | PUT | ARKK261204P00070000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 1.77 | -137.32 | no | yes |
| 2026-11-30 | ARM | PUT | ARM261204P00170000 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 7.30 | -449.32 | no | yes |
| 2026-11-30 | DDOG | PUT | DDOG261204P00167500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 6.35 | -435.32 | no | yes |
| 2026-11-30 | LOW | CALL | LOW261204C00237500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 4.10 | -176.32 | no | yes |
| 2026-11-30 | MAR | CALL | MAR261204C00417500 | WIN | Touched (recorded WIN) but unpriceable: the board carried no entry ask for this pick; no premium P&L of any kind is recorded. | — | — | no | yes |
| 2026-11-30 | MARA | PUT | MARA261204P00005500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 0.19 | -19.32 | no | yes |
| 2026-11-30 | MCD | CALL | MCD261204C00280000 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 1.93 | -100.32 | no | yes |
| 2026-11-30 | XOM | PUT | XOM261204P00162500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 2.17 | -105.32 | no | yes |
| 2026-12-07 | LOW | CALL | LOW261211C00237500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 6.10 | -426.32 | no | yes |
| 2026-12-07 | MCD | CALL | MCD261211C00287500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 3.25 | -161.32 | no | yes |
| 2026-12-07 | TGT | CALL | TGT261211C00177500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 2.90 | -264.32 | no | yes |
| 2026-12-14 | ABNB | CALL | ABNB261218C00187500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 4.85 | -273.32 | no | yes |
| 2026-12-14 | GOOGL | CALL | GOOGL261216C00272500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 3.75 | -227.32 | no | yes |
| 2026-12-14 | LOW | CALL | LOW261218C00227500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 3.50 | -156.32 | no | yes |
| 2026-12-14 | MA | PUT | MA261218P00660000 | WIN | Touched (recorded WIN) but unpriceable: the board carried no entry ask for this pick; no premium P&L of any kind is recorded. | — | — | no | yes |
| 2026-12-14 | MCD | CALL | MCD261218C00287500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 3.70 | -363.32 | no | yes |
| 2026-12-14 | META | CALL | META261216C00682500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 10.05 | -776.32 | yes | yes |
| 2026-12-14 | NFLX | CALL | NFLX261218C00060000 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 0.90 | -29.32 | no | yes |
| 2026-12-21 | ABNB | CALL | ABNB261224C00185000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 2.95 | -150.32 | no | no |
| 2026-12-21 | CVX | CALL | CVX261224C00202500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 1.92 | 411.68 | no | no |
| 2026-12-21 | DDOG | CALL | DDOG261224C00202500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 6.15 | -226.32 | no | no |
| 2026-12-21 | GS | CALL | GS261224C00820000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 10.25 | -828.32 | no | no |
| 2026-12-21 | HD | CALL | HD261224C00327500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 4.30 | -163.32 | no | no |
| 2026-12-21 | LOW | PUT | LOW261224P00217500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 3.00 | -146.32 | no | no |
| 2026-12-21 | MAR | CALL | MAR261224C00405000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 4.90 | -426.32 | no | no |
| 2026-12-21 | MARA | CALL | MARA261224C00004500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 0.35 | -15.32 | no | no |
| 2026-12-21 | MCD | PUT | MCD261224P00280000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 1.70 | -76.32 | no | no |
| 2026-12-21 | META | CALL | META261224C00732500 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 9.20 | -441.32 | yes | no |
| 2026-12-21 | MS | CALL | MS261224C00167500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 2.79 | -111.32 | no | no |
| 2026-12-21 | QQQ | CALL | QQQ261224C00675000 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 5.61 | -164.32 | yes | no |
| 2026-12-21 | SBUX | PUT | SBUX261224P00103000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 1.04 | -47.32 | no | no |
| 2026-12-21 | SNOW | CALL | SNOW261224C00297500 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 6.80 | -271.32 | yes | no |
| 2026-12-21 | XOM | CALL | XOM261224C00155000 | WIN | Touched (recorded WIN) but unpriceable: no OPRA quote at the recorded touch minute, so no touch-exit price and no touch-ruler P&L. | 1.59 | 234.68 | no | no |
| 2026-12-21 | ZS | PUT | ZS261224P00280000 | UNRESOLVED | Unresolved — the shadow scorer never resolved the underlying outcome; no touch score exists. | 6.70 | -523.32 | no | no |

Per-board counts: 2026-11-30: 9; 2026-12-07: 3; 2026-12-14: 7; 2026-12-21: 16.

Source: the touch shadow's per-pick.csv files (hashes in INPUTS.md),
extracted by grid.py into unscored35.json; this table is generated
from that extract, not hand-transcribed.

## Completion note (2026-12-31)

The completion re-run (fresh hourly pull through the 2026-12-31
close) puts **all 35 of these picks inside the grid population**
(the grid needs only the underlying path and a sigma): the
regenerated `unscored35.json` marks every one of the 35
`in_grid_population: true`, including the 16 from the 2026-12-21
board that the interim run could not include. The recorded-ledger
accounting above is unchanged — unscored in the ledger remains
unscored; this note is about grid population only. The only two
picks excluded from the completed grid are SMCI CALL and UBER
CALL (2026-12-21, next-week expiry session 2027-01-07 not yet
occurred) — both are touch-SCORED picks, not members of this 35.
