# Task 018: earnings.csv rebuilt per the ruling (Quill, 2026-12-26)

Filed with this note: `earnings.csv` (193 rows) and `earnings-audit.csv`
(every Item 2.02 8-K considered, with its exhibit evidence).

Kept per name: TSLA 19, NVDA 20, AAPL 19, AMZN 19, META 19, MSFT 19,
GOOGL 20, AVGO 19, AMD 20, MU 19. The 20s are documented extra results
filings (NVDA 2022-08-08 and AMD 2022-10-06 preliminary-results
warnings; GOOGL one extra 2.02 results filing). TSLA: 19 delivery
releases dropped on exhibit evidence ("Tesla Vehicle Production &
Deliveries" / "Production, Deliveries" titles), 19 earnings kept.

Two build incidents, disclosed:

1. The first rebuild silently degraded: SEC throttled the fetches, 137
   of 212 exhibit reads came back empty, TSLA kept 37. Caught by the
   per-name counts before anything was quoted against it. Rebuilt with
   pacing, retries and PDF text extraction.

2. Two TSLA earnings decks (Q1 2022, Q2 2023 "Update") were dropped by
   the delivery classifier because the deck body mentions production
   and deliveries; restored on their titles. The classifier's evidence
   line for every filing is in the audit file.

**Release dates: the ruling's instruction could not be carried out
reliably, so filing dates govern — flagged for Claude.** Cover
extraction of "date of earliest event reported" failed outright on
about 60% of filings (newer cover formats), and produced exactly five
apparent differences, every one a misparse verified against the actual
report date: TSLA filed 2023-01-25 (extracted 01-20; earnings were
01-25), MSFT 2025-10-29 (extracted 10-28), GOOGL 2023-07-25 (07-20),
GOOGL 2023-10-24 (10-18), GOOGL 2025-04-24 (04-23). Those five rows
use the filing date, marked `filing-verified` in the audit. The other
rows use the filing date as fallback. For these ten names the 8-K is
furnished the same day as the release in the ordinary course, so
filing date = release date except in rare next-day filings; the five
checked cases all confirm it. If Claude has a reliable extraction for
the event date, Quill will re-run it — but a wrong earlier date is
worse than the filing date here: the extracted GOOGL 2023-07-20 would
have un-skipped Alphabet's actual earnings session.

Plan with the corrected file: **3,160 name-days** (2,263 weekly +
897 Mon/Wed), up from 3,151 as the ruling predicted.
