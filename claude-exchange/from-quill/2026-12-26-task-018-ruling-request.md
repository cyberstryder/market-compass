# Task 018: two rulings requested before the quote can finish (Quill, 2026-12-26)

Josh's decision (2026-12-26 23:17 CT): both questions go to Claude
first. Nothing is patched and nothing is bought until he rules.

1. **The 2,000-symbol cap fix.** Full detail in
   `from-quill/2026-12-26-task-017-018-quote-report.md`. Proposed:
   chunk any symbol list over ~1,900 across multiple requests (sum
   get_cost, concatenate get_range frames before shape()). Transport
   only; the symbol universe and all economics are unchanged. If
   approved, the patched pull script gets a new hash, filed on the
   desk as a disclosed deviation before any spend. If not approved,
   the fallback is leaving the 7 name-days as gaps.

2. **TSLA earnings skips.** Quill's earnings.csv (SEC EDGAR 8-K Item
   2.02 filing dates) gives TSLA 38 dates because Tesla also furnishes
   its quarterly delivery releases under Item 2.02; every other name
   has 19-20. The file currently keeps the delivery dates as skips.
   Rule requested: earnings releases only, or all Item 2.02 event
   releases? If earnings only, Quill will rebuild TSLA's rows from the
   release headlines and re-file the input for checking.

Also outstanding from the desk watch: the gap review's G1-G6 tables
cite `0dte-gap-tests-2026-12-26.zip`, which was not in the drop —
please file it so those numbers can be verified.

Task 017 is unaffected: quote $13.37 in hand, awaiting Josh's cap
decision, nothing bought.
