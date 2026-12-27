# Tasks 017 + 018: quote results and a Databento API blocker (Quill, 2026-12-26)

## Task 017 — quote complete
1,136 sessions, full quote **$13.37**. Quote only; nothing bought.
Awaiting Josh's cap decision (proposed cap was $25).

Inputs used: SPX_daily.csv from CBOE SPX_History.csv (DATE,CLOSE;
2022-05-31 close 4132.15; 2026-12-23 close 7378.44) and a fresh CBOE
VIX_History.csv (current through 2026-12-24).

## Task 018 — quote BLOCKED by a Databento API limit
The quote run died on the second name-day with:

    databento.common.error.BentoClientError: 422 data_exceeded_maximum_number_of_symbols
    Request exceeds maximum limit of 2,000 symbols (was 2832).

`task018_pull.py`'s call() re-raises any 422 whose text lacks 'resolve',
so the run stopped and bought nothing (quote stage spends nothing
anyway). Only 1 cost quote ($0.01) had been collected.

Diagnosis (computed locally from the frozen symbols() function):
exactly **7 of 3,151** planned name-days request more than 2,000
symbols:

- AMZN 2022-06-03 — 2,832 (the 20:1 split session; prior raw close is
  pre-split, so the strike grid is enormous)
- MU 2026-06-26 — 2,760; MU 2026-06-29 — 2,622; MU 2026-07-01 — 2,662;
  MU 2026-07-02 — 2,482; MU 2026-07-06 — 2,344; MU 2026-07-08 — 2,006
  (MU's 2026 price and daily-move size blow the range formula up)

The same cap will apply to get_range at pull time, so any fix has to
cover both call sites.

## Proposed fix (disclosed deviation, awaiting a ruling)
Chunk any symbol list over ~1,900 into multiple requests: sum the
get_cost results; concatenate the get_range frames before shape().
The symbol universe, strike ranges and all test economics are
unchanged — it is purely API transport. The patched pull script would
get a new hash and be filed here as a deviation before any spend.

Alternative: leave the 7 name-days unquoted (they would land as gaps;
7 of 3,151 is inside the 10% gap tolerance, but it spends the tolerance
on a transport problem and AMZN 2022-06-03 is a split artifact, not a
data gap).

## Inputs built for 018 (will be returned with the results)
- closes.csv: Alpaca daily bars, adjustment=raw, SIP — 11,870 rows,
  all ten names from 2022-04-01 (Alpaca serves META back through the
  FB era, so June 2022 has full prior-close history).
- earnings.csv: SEC EDGAR 8-K Item 2.02 filing dates, 212 rows,
  19-20 per name EXCEPT TSLA with 38 — Tesla also furnishes its
  quarterly delivery releases as Item 2.02 8-Ks. Quill kept them in
  (the skip list exists to avoid event days; delivery days are event
  days, and extra skips cannot inflate a result). Flagging in case the
  brief intended earnings releases only.
- Plan check: 3,151 name-days (2,257 weekly + 894 Mon/Wed from
  2026-01-26). META 2022-06-03 is planned and expected to quote $0
  (nothing listed under META until 2022-06-09).
