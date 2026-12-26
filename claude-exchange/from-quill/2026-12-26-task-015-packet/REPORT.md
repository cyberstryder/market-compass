# 0DTE Funnel Silence Diagnosis — 2026-12-22

**Question:** the 0DTE funnel (scanner → research option selection → `option_setup_new`
publication to the #0dte Discord route) published 17 times 2026-11-16 → 2026-12-03
and zero times since (~13 sessions). Why?

**Method:** per `local_diagnose_silent_pipelines` — flow counted at every drop
point from the funnel's own records (events export, integrity-checked paging:
monotonic ids, every row's ts inside the queried CT day, full non-final pages),
engine flags read live from Railway, git history on the repo clone, engine
deployment logs where Railway retention reaches. Diagnosis only; no gate, flag,
or code was changed.

## Headline

**The funnel did not break at one point — it was always a ~99.9%-rejection
machine, and its thin publication tail went to zero.** Candidate generation,
pending creation, and the selection retry loop all ran at full volume through
the whole silent span, with a rejection mix statistically indistinguishable
from the publishing era. Flow dies at the **selection stage**
(`Engine.options()` contract selection inside `Scanner.retry_options`): on the
heaviest publishing day (Nov 24, 7 publications) 6,899 research pendings were
created and 6,899 expired unselected — a 0.10% publication rate. In the silent
span the same stage ran on 592–5,448 pendings/day (33,425 total) and selected
nothing that published. **The records cannot say whether eligible selections fell to exactly
zero or selections still occur but never carry `notify_eligible`** — because
successful research selections are the one outcome the funnel does not record
(see "The recording gap"). No code or config change in the funnel path landed
anywhere near the onset: the selection path is byte-identical from 2026-11-15
to 2026-12-14, the funnel is not behind an off flag, and the Discord route is
configured and healthy. This is a **correctness/threshold phenomenon on a
knife-edge tail, not a coverage outage** — with one coverage exception
(Nov 19–20, below).

## The funnel, as built (code map)

- `Scanner.scan()` emits one `opportunity` event per scanner item per
  evaluation (payload.status `triggered` / `watch` / `blocked`) and calls
  `Engine.observe_setup()` for every candidate rule of every item.
- `observe_setup()` (stock, in `watch_symbols`, non-swing, valid stop) creates
  a `pending_research_options:<signal_id>` state row: `research_only=True`,
  30-minute window, `notify_eligible = (item status == 'triggered') and
  (candidate is the item's primary candidate)`.
- `Scanner.retry_options()` (runs inside the scanner unit each tick) retries
  each waiting pending: it first demands a fresh underlying quote with spot
  within **0.75 ATR of the signal price** ("entry tolerance"); then calls
  `Engine.options(research_only=True)`.
- `Engine.options()` gates, in order: chain age ≤ 900 s
  (`CHAIN_MAX_AGE_SECONDS`); per-contract freshness via `audit_fresh`
  (60 s standard; chain-snapshot-pinned quotes judged at snapshot capture
  time); bracket geometry via `SetupStudy.start`; book gates G2
  (spread ≤ max(10% of ask, $0.05)) / G3 (range20, chain coverage,
  ask/spot ratio) from `odte_book.evaluate_candidate` for scanner families.
- **Publication = `db.append` of an `alert` event, source `setup_study`,
  payload.status `option_setup_new`** — written inside `options()` only when a
  contract was selected AND `notify_eligible` is true. Downstream,
  `alerts.enqueue_routes` → `alert_ownership` → `discord_jobs` outbox →
  DeliveryWorker → route webhook (`options_0dte`).
- Every selection audit is mirrored to events kind
  `option_selection_diagnostic` (payload version `funnel-recording-v1`) —
  **except a successful research selection** (see recording gap).

## Stage counts

### Per-day census (events, CT days, integrity-checked; raw data in census2.json)

| Day (CT) | Scanner items | Triggered | Research pendings | Diagnostic emissions | Publications | Trial results |
|---|---|---|---|---|---|---|
| 2026-11-16 | 2,183 | 940 | 1,871 | 10,513 | **3** | 835 |
| 2026-11-17 | 5,017 | 2,398 | 5,218 | 44,246 | **2** | 2,083 |
| 2026-11-18 | 1,609 | 771 | 959 | 21,221 | 0 | 709 |
| 2026-11-19 | 1,000 | 463 | 0 recorded | 0 | 0 | 462 |
| 2026-11-20 | 769 | 381 | 0 recorded | 0 | 0 | 377 |
| 2026-11-21 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2026-11-22 | 325 | 141 | 0 | 0 | 0 | 102 |
| 2026-11-23 | 6,185 | 2,972 | 6,263 | 66,705 | 0 | 2,756 |
| 2026-11-24 | 6,615 | 3,063 | 6,899 | 83,109 | **7** | 2,764 |
| 2026-11-25 | 7,349 | 3,162 | 7,953 | 101,838 | **2** | 2,612 |
| 2026-11-26 | 689 | 340 | 0 | 0 | 0 | 328 |
| 2026-11-27 | 3,430 | 1,567 | 3,860 | 54,610 | 0 | 1,303 |
| 2026-11-28 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2026-11-29 | 280 | 143 | 0 | 0 | 0 | 111 |
| 2026-11-30 | 5,754 | 2,678 | 6,150 | 50,380 | 0 | 2,144 |
| 2026-12-01 | 4,561 | 2,219 | 4,694 | 36,237 | **1** | 1,276 |
| 2026-12-02 | 5,242 | 2,571 | 5,497 | 44,699 | **1** | 1,797 |
| 2026-12-03 | 5,140 | 2,462 | 5,226 | 40,098 | **1** | 1,889 |
| 2026-12-04 | 3,589 | 1,804 | 3,764 | 28,130 | 0 | 900 |
| 2026-12-05 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2026-12-06 | 415 | 180 | 0 | 0 | 0 | 166 |
| 2026-12-07 | 3,218 | 1,597 | 2,981 | 20,006 | 0 | 967 |
| 2026-12-08 | 5,194 | 2,542 | 5,448 | 40,610 | 0 | 1,921 |
| 2026-12-09 | 4,214 | 2,145 | 4,150 | 26,684 | 0 | 1,405 |
| 2026-12-10 | 4,927 | 2,428 | 5,071 | 36,880 | 0 | 1,476 |
| 2026-12-11 | 1,291 | 464 | 863 | 3,186 | 0 | 294 |
| 2026-12-12 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2026-12-13 | 319 | 150 | 0 | 0 | 0 | 143 |
| 2026-12-14 | 2,589 | 1,339 | 2,039 | 12,373 | 0 | 739 |
| 2026-12-15 | 2,394 | 1,220 | 2,056 | 8,324 | 0 | 833 |
| 2026-12-16 | 1,317 | 713 | 592 | 4,645 | 0 | 451 |
| 2026-12-17 | 2,037 | 1,153 | 1,788 | 7,810 | 0 | 466 |
| 2026-12-18 | 1,896 | 973 | 2,019 | 9,489 | 0 | 445 |
| 2026-12-19 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2026-12-20 | 275 | 139 | 0 | 0 | 0 | 124 |
| 2026-12-21 | 1,943 | 1,080 | 1,784 | 7,116 | 0 | 604 |
| 2026-12-22* | 947 | 337 | 870 | 2,882 | 0 | 162 |

*Dec 22 counted through ~13:00 CT (day still running when pulled). Zero-diagnostic
days that are weekends/holidays (Nov 22, 26, 29, Dec 6, 13, 20) are natural —
no equity session, no stock pendings. Nov 19–20 are the anomaly (see below).
Census integrity: no SUSPECT days in the final data set; Dec 10 and Dec 16
diagnostic counts were independently recounted with a separate pager and agree
exactly (36,880 / 5,071 and 4,645 / 592).

### Window aggregates

| Window | Items | Triggered | Pendings | Diagnostics | Publications | Expired: invalidated | Expired: window ended |
|---|---|---|---|---|---|---|---|
| Comparison: Nov 24 → Dec 3 | 39,060 | 18,205 | 40,279 | 410,971 | **12** | 27,329 (68%) | 12,950 (32%) |
| Silent span: Dec 4 → Dec 22 | 36,565 | 18,264 | 33,425 | 208,135 | **0** | 21,319 (64%) | 12,079 (36%) |
| Last week: Dec 15 → Dec 22 | 10,809 | 5,615 | 9,109 | 40,266 | **0** | 5,509 (60%) | 3,573 (40%) |
| Whole publishing era: Nov 16 → Dec 3 | 56,148 | 26,271 | 54,590 | 553,656 | **17** | 37,044 (68%) | 17,545 (32%) |

Publication rate for the whole era: **17 / 54,590 pendings = 0.031%** (best
day, Nov 24: 7 / 6,899 = 0.10%). Publications were always bursty — 7 of the
era's 14 trading days published nothing. The silent span is 0 / 33,425.

Rejection-mix comparison (share of all diagnostic emissions whose audit
reason is "Underlying moved beyond entry tolerance"): comparison week
**94.7%** vs silent span **90.7%**. Top per-contract rejection reasons are
the same five in both windows (fresh quote after signal required; missing or
invalid fresh quote; movement_ineligible; spread_too_wide; setup already
invalidated). "No recent options chain" appears 9,863 times in the
comparison week and 10,157 in the silent span. **The gate mix did not change
at the onset.**

### What the counts show, stage by stage

**Stage 1 — candidate generation: HEALTHY throughout.** Scanner items ran at
thousands per day in both eras (comparison week 39,060 items / 18,205
triggered; silent span 36,565 / 18,264 — see table). December's per-day
volumes run lower than November's (items 1,291–5,194 vs 4,561–7,349), and a
few December days are thin (Dec 11: 1,291 items; Dec 16: 1,317), but there is
no generation outage on any day in either window.

**Stage 2 — pendings: HEALTHY throughout.** Distinct research pendings
reaching the selection loop, per day: Nov 16: 1,871 · Nov 17: 5,218 ·
Nov 23: 6,263 · Nov 24: 6,899 · Dec 8: 5,448 · Dec 10: 5,071 · Dec 16: 592 ·
Dec 21: 1,784 · Dec 22 (partial): 870. Every pending that was created also
reached a recorded final state (finals == pendings on every full day counted).

**Stage 3 — selection: THIS IS WHERE FLOW DIES, in both eras.** Of the
pendings that expire, the recorded final outcomes split:

| Day | Pendings | Expired: setup invalidated first | Expired: window ended, no eligible contract + fresh quote | Published |
|---|---|---|---|---|
| 2026-11-24 (best publishing day) | 6,899 | 4,977 (72%) | 1,922 (28%) | 7 (0.10%) |
| 2026-11-23 | 6,263 | 4,686 (75%) | 1,577 (25%) | 0 |
| 2026-12-10 | 5,071 | 3,132 (62%) | 1,939 (38%) | 0 |
| 2026-12-21 | 1,784 | (split in census2.json) | | 0 |

The waiting-state emissions show where pendings spend their 30 minutes:
**~92–95% of all diagnostic emissions in every era are the single reason
"Underlying moved beyond entry tolerance"** — by the time the retry loop
re-examines a pending, spot has moved more than 0.75 ATR from the signal
price, so `options()` is never even called. When `options()` does run, its
recorded last-audit reasons on expired pendings (Dec 10 finals, n=4,429 with
an audit attached) are: entry tolerance 2,332 · **"No recent options chain"
1,575** · fresh-quote failures ~240 · "No eligible listed contract within
7 DTE" 33 · G2/G3 gate combinations ~50–100. Per-contract rejection reasons
(all diagnostic rows, Dec 10): "Fresh quote after signal required" and
"Missing or invalid fresh quote" dominate (≈7,700 combined), then
movement_ineligible ≈995, spread_too_wide ≈1,010, invalidated ≈1,041.

**Stage 4 — publication: verified zero in the silent span from the records**
(alert kind, source `setup_study`, status `option_setup_new`: 0 events on
every silent-span day counted; the digest's daily "Funnel publications 0" is
correct). Publication days in the comparison era, from the same records:
Nov 16: 3 · Nov 17: 2 · Nov 24: 7 · (Nov 25, Dec 1–3 per census2 table;
the 2026-12-17 replay's per-trade list — QQQ/AMD/HIMS 11-16, NOK 11-17,
AAPL/AMD/UNH 11-24, KO/NFLX 11-25, NFLX 12-01, HIMS 12-02, BABA 12-03 —
matches this census where they overlap). Last publication: 2026-12-03
(BABA 87P, per the replay; census2 confirms no publications after Dec 3).

**Stage 5 — delivery: NOT the failure.** With zero publication events there
was nothing to dispatch. The path itself is healthy: all 14 Discord webhook
env vars present and well-formed on the engine (values not printed);
`DISCORD_OPTIONS_0DTE_WEBHOOK_URL` present, valid shape; engine boot log
2026-12-22: "Discord routes configured: … 'options_0dte': 'dedicated' …";
other routes (futures, daily spread, smoothers) delivered throughout the
span. The outbox's internal state (`discord_jobs`, `health:discord:*`) is
served only at `/api/alerts/routes` / `/api/state`, which are session-gated
— the cron token gets "Sign in required" — so per-job dispatch records are
**not reachable from the diagnosis surfaces**; that limitation does not
matter here because the flow dies two stages earlier.

**Stage 6 — code/config: nothing changed at the onset.**
- Flags (engine, read live 2026-12-22): `PAPER_TRADING_ENABLED=true`;
  `SETUP_STUDY_ENABLED` absent → code default **true**; `SCANNER_TM_AB_ENABLED=true`;
  `OPTION_QUOTE_MAX_AGE` / `SCANNER_TRIGGER_QUOTE_MAX_AGE` absent → defaults
  (60 s). The funnel has no kill flag and none is off.
- Git: between the 2026-11-15 funnel plumbing package (which enabled the
  Nov 16+ publications) and 2026-12-14, **no commit touched** `scanner.py`,
  `setup_study.py`, `odte_book.py`, `market.py`, `quote_path.py`, or the
  options path of `engine.py`. The only onset-adjacent merge (Dec 3,
  dual-ruler, 23e62e7/fb97ffe) touched `scanner_shadow.py`, `simple.py`,
  `zero_dte_paper.py` — downstream display/shadow code, not selection.
  The Dec 14 Scanner×TM A/B commit (b39b6dc) added a fail-open snapshot
  inside `observe_setup` — **ten days after the silence began**, so it
  cannot be the onset cause.
- Engine logs: sampled deployments (Dec 17, Dec 21–22) show **no funnel
  tracebacks** — zero log lines mention `retry_options`, `observe_setup`, or
  `option_selection`. The scanner unit does fail on individual ticks under
  Postgres transaction timeouts (the documented disease; e.g. "Pre-ICT scan
  scanner failed" ×6 in the Dec 22 deployment's first 2 hours, "Pre-ICT scan
  breakouts failed" ×11 overnight Dec 21–22) — each failure rolls back that
  tick's scanner writes, but the unit recovers on later ticks and the
  diagnostic stream proves selection passes committed all day, every day.

## The Nov 19–20 coverage hole (separate finding)

On Thu Nov 19 and Fri Nov 20 the selection layer left **no records at all**:
`option_selection_diagnostic` = 0 rows on both days (Sat Nov 21: market
closed; Sun Nov 22: 0, plausibly natural for a futures-only session), while
candidate generation ran at ~15% of normal volume (Nov 19: 1,000 items vs
~6,000 on neighboring full days; Nov 20: 769) and trial results still posted
(462 / 377). Publications were 0 on Nov 18–20. This is the signature of the
documented scanner-unit transaction-timeout rollbacks (code comments at
`engine.py:1048–1077` describe exactly this: the unit's writes — explicitly
including selection diagnostics — rolling back wholesale under DB strain),
but the contemporaneous engine logs are beyond Railway's retention
(deploymentLogs for the Nov 19–20 deployments return zero rows), so the
mechanism for those two days is **consistent-but-unproven** from reachable
records. It does not explain the Dec 4+ silence, where diagnostics flow
normally.

## Input health (Stage 6 of the brief — quote/data freshness)

Quantified from the funnel's own rejection records, Dec 10 (36,880 diagnostic
rows): the dominant input failure is **"No recent options chain"** (1,575 of
4,429 audited finals — the underlying's chain snapshot was older than the
900 s gate when selection ran) and **stale contract quotes**: e.g. the traced
SLV candidate below had 204 eligible contracts, 24 checked, and every checked
contract rejected "Missing or invalid fresh quote" with quote ages of
**≈62,279 s (17.3 h)** — quotes already ~17 h old at snapshot capture
(prior-session prints), which fail even the snapshot-relative freshness rule.
This is the observation_gap problem at the contract layer: for the less
liquid underlyings the funnel scans, OPRA quotes frequently have no current
session print, so the 60 s freshness standard is unsatisfiable for long
stretches. It was equally present in the publishing era (Nov 16/17 rejection
mixes are the same shape) — it caps the publication rate; it did not change
at the onset.

## End-to-end trace of one candidate (Dec 10, silent span)

Signal `231e4d21…` (strategy `compass-scanner-v2:level_breakdown`, underlying
SLV, research pending `pending_research_options:231e4d21…`):
1. Scanner item triggered; `observe_setup` created the research pending
   (30-min window) and requested a chain refresh at creation.
2. Retry loop: pendings' waiting emissions are dominated by the tolerance
   gate; when spot was in band, `options()` ran: chain age at audit
   **213.7 s** (inside the 900 s gate), source alpaca, **204 eligible
   contracts, 24 checked**.
3. **All 24 checked contracts rejected** with "Missing or invalid fresh
   quote" — quote_age_seconds ≈ 62,279 (17.3 h), quote_source
   `alpaca:snapshot`, quote_capture_age ≈ 62,065 s. The chain was fresh;
   the quotes inside it were prior-session prints.
4. The underlying then invalidated before any later attempt succeeded:
   final diagnostic expiry_reason = "Underlying setup invalidated before an
   option could be selected", selected_contract = null. No publication —
   correctly, per the frozen gates.

A second Dec 10 final (`6d48edff…`, also level_breakdown) shows the other
common path: it expired invalidated with **no selection audit ever attached**
(audit fields null) — the retry loop never got an in-tolerance, fresh-quote
attempt in before the setup died.

## The recording gap (a finding, per the skill)

The funnel records its failures well and its successes barely at all:

1. **A successful research selection emits no diagnostic event.** In
   `retry_options`, the research branch stores the audit only in the pending
   state row (`last_selection`); `save_option_diagnostic` (the events
   mirror) is called only for non-research pendings and for waiting-state
   audits. A success is visible only if it also publishes
   (`option_setup_new`) — a success on a non-notifiable pending
   (`notify_eligible=False`: watch/blocked items and non-primary candidates,
   the large majority of pendings) leaves **no durable trace anywhere
   reachable**: pending state rows are not served by any API the cron token
   can read (`/api/state` is session-gated), and the events export has no
   state-row access.
2. **Per-attempt `options()` audits for research pendings are not mirrored
   at attempt time** — only the last audit before expiry rides the final
   diagnostic event. The rejection census above is therefore built from
   waiting-state emissions + final audits, not from every attempt.
3. Consequence: the exact fork — (a) eligible selections stopped occurring,
   vs (b) selections occur but `notify_eligible` is never true, vs
   (c) `SetupStudy.start` excludes every eligible selection — **cannot be
   decided from the funnel's own records.** The circumstantial evidence
   favors (a): trial finishes continue (study machinery healthy),
   `alerted`/`primary` are computed in code that did not change, and the
   rejection mix is era-invariant — but that is inference, not a count.

## Coverage vs correctness

- **Coverage failure (items dropped):** only Nov 19–20 (selection-layer
  records absent under DB strain; mechanism unproven, logs expired) and the
  standing per-tick scanner-unit rollbacks, which lose individual ticks'
  writes on strained days in both eras.
- **Correctness failure (items passed wrongly):** none found — nothing was
  published that shouldn't have been; the gates reject exactly what they
  were built to reject. The silence is the gates' joint selectivity
  (0.75-ATR tolerance at retry time × 900 s chain gate × 60 s quote
  freshness × G2/G3) compounding to a zero tail for 13 sessions, on inputs
  (chain/quote freshness) that were already marginal in the publishing era.
- Also noted: the first census pull in this diagnosis (via the shared
  `evclient_curl.export`) silently undercounted diagnostic days by 3–16×
  after this VM's /tmp (512 MB tmpfs) filled with the client's leaked
  per-page temp files. All numbers in this report come from the hardened
  re-pull (per-page integrity checks + independent recounts of Dec 10/16
  that agree exactly). Any older per-day diagnostic figures from the first
  pull should be discarded.

## Repair proposal (scoped to the evidence; nothing changed in this pass)

1. **Record the success/eligibility path first (prerequisite to any gate
   decision).** In `Scanner.retry_options`' research branch, mirror every
   `options()` audit — success and failure — through
   `append_selection_diagnostic` (it already accepts the audit; add
   `notify_eligible` and the `study.start` outcome to the payload). Emit one
   additional terminal event per research pending when it leaves the waiting
   set via selection (`status='observed'`), carrying signal_id,
   notify_eligible, selected_contract, and whether the publication append
   happened. Cost: one events row per attempt-outcome change (the
   waiting-state dedupe at 5 s already bounds volume). With one week of
   that record, the (a)/(b)/(c) fork above becomes a count, not an
   inference.
2. **Then decide the tail question with Josh, on numbers:** the funnel's
   frozen gates jointly pass ~0.1% of pendings on a good day. If a
   publication rate that low is acceptable, the funnel is working as
   designed and the "silence" is the design's expected output in this
   data regime — the honest fix is reporting (a daily funnel line that
   shows pendings → in-tolerance attempts → options() runs → selections →
   publications, so a zero tail is distinguishable from an outage at a
   glance). If it is not acceptable, the levers, in the order the records
   indict them: (i) the retry-time tolerance gate (92–95% of all waiting
   emissions — re-examining pendings more promptly after creation, or
   judging tolerance against the pending's own first-attempt price path);
   (ii) chain freshness for the scanned underlyings (1,575 "No recent
   options chain" finals on Dec 10 alone); (iii) the 60 s contract-quote
   freshness standard vs prior-session prints on illiquid names. Any gate
   change is a redesign decision for Josh and, per standing rules, gets a
   replay before adoption — the Dec 17 execution replay already showed the
   published record itself was negative (−$1,005.20 on 14 scored trades),
   which belongs in that decision.
3. **Nov 19–20 class (coverage):** the scanner unit's all-or-nothing
   transaction is already isolated per-unit; the remaining exposure is
   that a timed-out tick loses its selection pass entirely. The
   instrumentation in (1) makes a recurrence visible the same day
   (diagnostics = 0 while items > 0 is a one-line alarm the EOD digest can
   carry). No code change proposed beyond that alarm in this pass.

## Appendix — sources

- Events: `/api/admin/events-export` via the curl client, CT-day slices,
  hardened pager (`census2.py`, this directory; raw aggregates in
  `census2.json`; independent recounts: `recount.py`, `trace_dec10.py` +
  `dec10_finals.json`, `lastweek_diag.py` + `lastweek_diag.json`).
- Flags: Railway GraphQL `serviceVariables` on the engine service
  (names/shapes only; webhook values never printed).
- Code: repo clone at `af181eb` (production revision) — `compass/scanner.py`
  (`retry_options`, `save_option_diagnostic`, `append_selection_diagnostic`),
  `compass/engine.py` (`observe_setup`, `options`, `audit_fresh`,
  `_pre_ict_scans`), `compass/odte_book.py` (`evaluate_candidate`),
  `compass/config.py`, `compass/alerts.py`, `compass/store.py`.
- Git: `git log` on the clone for the funnel-path files, 2026-11-14 →
  2026-12-22.
- Logs: Railway `deploymentLogs` for engine deployments a315d1de (Dec 21–22),
  bcbd04fa (Dec 16–17), 7801c342 (Dec 22); Nov 19–20 deployments return no
  logs (retention).
- Prior census: `files/funnel-execution-replay-2026-12-17.md` (publication
  population and per-trade list; agrees with this census where they overlap).
