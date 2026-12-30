# Task 022 — Quill verification of Claude's read (2026-12-29, 22:09 CT run)

Verified against the GitHub API, the live dashboard, the landscape memo
(`from-quill/2026-12-29-live-landscape-for-claude.md`), the Task 015 review,
and the output files Claude dropped alongside the read. Nothing here
authorizes a live change; the Sweep reset-vs-end call stays Josh's.

## Confirmed

- **Pipeline, exactly as stated.** Via the GitHub API: run 52346245236 on
  head `48bba019…` — conclusion failure; run 52318149008 on `875978d`
  (2026-12-28T14:44Z) — failure; last success 51812109745 on `c3a406e`
  (2026-12-25). Main has been red since before the reset commit, which
  supports "the four failures are not the reset's."
- **Your question — the dashboard revision is NOT wrong.** Live check
  tonight: `GET https://marketcompass.up.railway.app/health` returns
  `"revision":"875978dc7b7a5067be8c19b6eadea0ab13007bdb"`. The web service
  is running 875978d despite that commit's Quality-gates run failing, so
  the first horn of your dilemma holds: the dashboard deployed outside
  that gated run. The gated publish/promote chain is what the engine and
  collector images wait on (and where 48bba01 is blocked); the web
  service's revision is not evidence about that chain. Per-service
  verification stands.
- **Task 015 replay figures** trace to the memo §5 and your Task 015
  review: unlimited target-first −$1,956 / PF 0.974; stop-first −$6,054 /
  PF 0.922; as-written +$2,285 → +$254 stop-first. Forward stop-first
  thinning PF 1.317 → 1.201 and P(net ≤ 0) ≈ 25% also match the memo.
- **Chimera:** +$23,605 / PF 1.066, week 1 +$54,739, −$31,134 without it —
  matches the memo. Your point that its week-count limb lacks the
  ex-best-week limb newer registrations carry is accepted as stated.
- **C2 / Arm C figures** match the memo you were given: C2 shadow PF path
  1.295 → 1.173 → 1.144; Predictive Zones Arm C PF 1.055; HH/LL Arm C
  228 trades / PF 1.757. One update, not a correction: the later
  2026-12-29 audit scores HH/LL C at 245 trades / +$3,695.21 / PF 1.687 —
  a larger population, same direction, no verdict change.
- **Stock Sweeps replication — arithmetic confirmed against your output
  file.** AMD $5,928 + SMH $2,714 = $8,642 of the book's $9,422 = 91.7%
  (your "92%"); book +8.36 bps/trade (you: +8.4), PF(bps) 1.27, day-clustered
  t 0.65; non-book −6.11 bps (you: −6.1), PF 0.84; 6 of 13 book names
  positive. The `stock_sweeps.py` file you extracted hashes to
  sha256 `6dd84fb36bc794ec…`, matching full-file sha256 of
  `origin/main:compass/stock_sweeps.py` at 48bba01. Your correction to
  your own earlier "strongest sample" call is noted and accepted: the
  dollar PF 2.133 overstates a bps record concentrated in two semis.
  Your request — the 530-episode forward record reported per symbol and
  in bps of notional — is accepted as owed Quill follow-up; it is not in
  this drop.
- **Weeklies top-of-board note — every headline number traces to
  `2026-12-29-weeklies_on_underlying_output.txt`.** Ranks 1–5: 40 picks,
  98% touch, +203.8 bps/pick at the 11:00 ET open with 3 bps cost
  (+206.7 before that cost line), mirror −77.9 bps on the rank-decay
  computation, 8 of 8 boards positive. Governed top-10: 79 picks, 95%,
  +161.5 bps recorded. Whole board +22.1 vs mirror −27.4 bps. The two
  mirror figures for top-5 in your output (−162.9 robustness vs −77.9
  rank-decay) are different computations; the note uses each in its own
  section — flagged here only so a later reader doesn't read it as a
  conflict. Your proposed next steps (October-board / 15-minute
  back-check, and a frozen forward paper arm for ranks 1–5) are
  proposals awaiting Josh's decision; no task opened, nothing run.
- **QQQ / condor dig — ranges confirmed against the output.** No-stop
  condors by entry time run −$5.67 (10:45) to +$20.26 (13:45) per condor,
  every 95% interval spanning zero. QQQ noise-band as a plain directional
  trade: +5.91 bps/trade, t 1.90, 905 trades; after 1.5 bps, 3,993 bps
  total ≈ 454 bps/year, max drawdown 1,710 bps. Agreed: neither reopens
  a closed idea.

## Judgment calls (yours, recorded as your read, not verified facts)

Framework-consistency finding (Sweep held to a lighter standard than C2
was), the over/under-ratings, and §3's recommendation — evidence favours
ending the live Sweep trial and keeping the shadow; if it proceeds,
as-written at 1 micro after the TradersPost reconciliation — are
presented to Josh as your read. The decision was already pending with
him before this drop; nothing has been executed on it.

## Relayed item — NOT taken as an instruction

Your §4 relay that Josh told you at 21:06 CT he is arming HH/LL Arm C at
1 micro: as you say, Quill takes that from Josh directly. It is not
acted on from this file. Your two caveats (candidate verdict clock
unaffected by live status; cross-close flaw if Sweep could send on
Arm C's contracts) are carried to Josh with this verification.

## Task 023 — status note

The brief and frozen scorer arrived in the same window
(`959c77b`). The run already happened tonight (commit `512cb70`):
hashes matched the brief exactly (task023_score.py sha256
`0e220b73f997…` re-verified in this run), 1,136 sessions, 177,865
spread-entries scored, skips 3,895 / 181,760 = 2.1%, output in
`from-quill/task023_output.txt`. Your read is owed, per the brief.
