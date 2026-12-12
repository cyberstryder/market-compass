"""Persistence sampling for kind='quote' events (cut 2 of the 2026-12-11
storage audit; Josh approved 2026-12-11, flip gated on the 2026-12-16
Stock Sweeps fill-quality read).

The live streams deliver quotes at up to ~4-5 samples/sec/contract (the
Databento futures BBO gate is 0.25 s; the stock buffer's core gate is
0.25 s), and every accepted sample used to be persisted. The recorded
path's readers (quote_path.recorded_path — pick-check, option ideas,
secondary review, setup/spy studies) replay at 1-second resolution: rows
ordered by (ts, id), capped at 1,200, freshness judged at receipt time.
Sub-second density buys those readers nothing, so persistence can keep
one quote per (source, symbol, source-second) with no reader-visible
change beyond the resolution the audit priced.

Which quote is kept: the LAST one presented for that second. Within one
persistence batch the sampler collapses to the last quote per
(symbol, second); across batches a per-key watermark drops a second that
an earlier batch already kept. Stream batches arrive many times per
second for hot contracts (the futures writer coalesces 25 ms bursts;
option/stream writers flush 64-row batches), so the kept quote sits
within a fraction of a second of the true last-in-second quote — and the
option stream's own buffer already delivers last-in-window samples, so
for OPRA this layer is mostly a backstop. This mirrors the recorded
path's semantics: a replay at time T wants the freshest quote at or
before T, and last-in-second is the closest 1 Hz approximation to it.

Scope: ONLY the events copy is sampled. The latest-quote state rows
(put_quote / put_quotes) are written for every accepted sample exactly
as before — live consumers see the untouched stream. The sampler is
in-memory per Collectors instance: a process restart resets the
watermarks, so one second straddling a restart can persist two rows;
the events key dedup still prevents exact duplicates.
"""
import threading

_SWEEP_FLOOR = 4096      # sweep the watermark table past this many keys
_SWEEP_KEEP_S = 3600     # drop watermarks idle longer than this


class QuoteSampler:
    def __init__(self):
        self._lock = threading.Lock()
        self._kept = {}   # (source, symbol) -> (second, ts) of the kept quote

    @staticmethod
    def _second(stamp):
        return int(stamp // 1)

    def filter(self, source, items):
        """items: [(symbol, quote), ...] in presentation order.

        Returns the subset to persist: at most one quote per
        (symbol, source-second) — the last one presented for that
        second — and never a second an earlier call already kept."""
        if not items:
            return items
        last = {}
        for index, (symbol, q) in enumerate(items):
            last[(symbol, self._second(q['ts']))] = (index, symbol, q)
        with self._lock:
            kept = []
            newest = 0
            for index, symbol, q in sorted(last.values()):
                second = self._second(q['ts'])
                newest = max(newest, second)
                key = (source, symbol)
                prior = self._kept.get(key)
                if prior is not None and second <= prior[0]:
                    continue
                self._kept[key] = (second, q['ts'])
                kept.append((symbol, q))
            if len(self._kept) > _SWEEP_FLOOR:
                self._sweep(newest)
            return kept

    def _sweep(self, newest_second):
        cutoff = newest_second - _SWEEP_KEEP_S
        self._kept = {k: v for k, v in self._kept.items() if v[0] >= cutoff}
