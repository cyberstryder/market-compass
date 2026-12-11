"""Quote-capture fixes (2026-12-10): stale-quote re-poll at stamp time,
the resolved-pick entry-quote freeze, and the exit-quote retry.

The classes these close, from the week of 2026-12-07 trace:
- ASML / AXP: entry quotes stamped 5.09s / 5.11s old — a tenth of a
  second past the strict scorer's 5s freshness gate.
- MARA: the publication refresh re-stamped the entry quote at 09:41:50,
  after the monitor had captured the exit quote at 09:39:20; the pair
  then failed the scorer's time-ordering check.
- BABA: the first exit capture at the touch was 11.2s old and nothing
  retried it.
"""
import pandas as pd
from datetime import datetime, timezone
from sqlalchemy import select
from test_projects import db  # noqa: F401  (shared Store fixture)
from compass.native_smoothers import (
    VERSION, weekly, save, monitor, refresh_entry_quotes,
    _fresher_quote, _capture_exit_quote)

NOW = datetime(2026, 9, 21, 14, 30, tzinfo=timezone.utc).timestamp()
CONTRACT = {'symbol': 'DEMO260925C00100000', 'strike': 100,
            'expiration': '2026-09-25', 'multiplier': 100}


def _q(age, bid=1.9, ask=2.1, status='available'):
    return dict(status=status, bid=bid, ask=ask, midpoint=(bid + ask) / 2,
                quote_at_ms=int(NOW * 1000), quote_age_seconds=age,
                contract=dict(CONTRACT))


class _Single:
    """data.quote() fake recording calls."""
    def __init__(self, *results):
        self.results = list(results)
        self.calls = 0

    def quote(self, contract):
        self.calls += 1
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


# ------------------------------------------------------------- re-poll

def test_fresh_quote_is_not_repolled():
    data = _Single(_q(0.4))
    q = _q(1.5)
    assert _fresher_quote(data, CONTRACT, q) is q and data.calls == 0


def test_stale_quote_repolled_once_and_fresher_adopted():
    data = _Single(_q(0.4, bid=2.0, ask=2.2))
    out = _fresher_quote(data, CONTRACT, _q(5.09))
    assert data.calls == 1 and out['quote_age_seconds'] == 0.4


def test_staler_repoll_keeps_original():
    data = _Single(_q(9.0))
    q = _q(5.09)
    assert _fresher_quote(data, CONTRACT, q) is q and data.calls == 1


def test_batch_failure_quote_is_not_repolled():
    data = _Single(_q(0.4))
    q = {'status': 'unavailable', 'reason': 'TimeoutError'}
    assert _fresher_quote(data, CONTRACT, q) is q and data.calls == 0


def test_missing_batch_quote_is_repolled():
    data = _Single(_q(0.4))
    q = {'status': 'unavailable', 'reason': 'missing_batch_quote'}
    out = _fresher_quote(data, CONTRACT, q)
    assert data.calls == 1 and out['quote_age_seconds'] == 0.4


def test_repoll_failure_keeps_original():
    data = _Single(TimeoutError())
    q = _q(5.09)
    assert _fresher_quote(data, CONTRACT, q) is q


# ------------------------------------------------- refresh: freeze + re-poll

def _pub_signal(**over):
    p = dict(id='x', ticker='DEMO', status='OPEN',
             config={'backtest_wr': .75}, contract=dict(CONTRACT),
             direction='CALL', entry_price=100, target_price=102,
             target_atr_mult=.25, stats_at_entry={'wins': 2, 'losses': 1},
             quote=_q(1.0), entry_premium=2.0, est_return_pct=10)
    p.update(over)
    return p


class _Batch:
    def __init__(self, batch_quote, single=None):
        self.batch_quote = batch_quote
        self.single = single
        self.single_calls = 0

    def quotes(self, contracts):
        return {contracts[0]['symbol']: self.batch_quote}

    def quote(self, contract):
        self.single_calls += 1
        return self.single

    def stock_snapshots(self, tickers):
        return {}


def test_refresh_repolls_stale_entry_quote():
    p = _pub_signal()
    data = _Batch(_q(5.09, bid=1.9, ask=2.1), single=_q(0.3, bid=2.4, ask=2.6))
    refresh_entry_quotes([p], data, NOW)
    assert data.single_calls == 1
    assert p['quote']['quote_age_seconds'] == 0.3 and p['entry_premium'] == 2.5


def test_refresh_freezes_resolved_pick_entry_quote():
    original = _q(1.0, bid=1.9, ask=2.1)
    p = _pub_signal(status='WIN', quote=original,
                    exit_quote=_q(0.5, bid=2.2, ask=2.4),
                    resolution_time=NOW - 150)
    data = _Batch(_q(0.2, bid=9.9, ask=10.1), single=_q(0.2))
    refresh_entry_quotes([p], data, NOW)
    assert p['quote'] is original and 'entry_quote_refreshed_at' not in p
    assert data.single_calls == 0


def test_refresh_freezes_pick_with_exit_quote_even_if_open():
    original = _q(1.0)
    p = _pub_signal(quote=original, exit_quote=_q(0.5))
    data = _Batch(_q(0.2, bid=9.9, ask=10.1), single=_q(0.2))
    refresh_entry_quotes([p], data, NOW)
    assert p['quote'] is original


# ------------------------------------------------------- exit capture

def test_exit_capture_scoreable_first_try_single_call():
    data = _Single(_q(1.0, bid=0.4, ask=0.5))
    out = _capture_exit_quote(data, {'contract': CONTRACT})
    assert data.calls == 1 and out['bid'] == 0.4


def test_exit_capture_retries_stale_and_adopts_fresh():
    data = _Single(_q(11.2, bid=1.83, ask=1.95), _q(0.5, bid=1.85, ask=1.97))
    out = _capture_exit_quote(data, {'contract': CONTRACT})
    assert data.calls == 2 and out['quote_age_seconds'] == 0.5


def test_exit_capture_keeps_bid_carrying_quote_when_neither_scoreable():
    wide = _q(1.0, bid=1.83, ask=2.60, status='wide_spread')
    data = _Single(wide, {'status': 'unavailable', 'reason': 'quote_missing'})
    out = _capture_exit_quote(data, {'contract': CONTRACT})
    assert out is wide


def test_exit_capture_provider_error_is_unavailable_not_raised():
    data = _Single(TimeoutError())
    out = _capture_exit_quote(data, {'contract': CONTRACT})
    assert out == {'status': 'unavailable', 'reason': 'TimeoutError'}


def test_exit_capture_no_contract():
    out = _capture_exit_quote(_Single(_q(1.0)), {'contract': None})
    assert out == {'status': 'unavailable', 'reason': 'no_contract'}


def test_monitor_touch_capture_retries_stale_quote(db):
    start = NOW
    stamps = list(range(int(start), int(start + 600), 60))

    class Data:
        def __init__(self):
            self.quotes = _Single(_q(11.2, bid=2.4, ask=2.6),
                                  _q(0.5, bid=2.5, ask=2.7))

        def bar_batch(self, symbols, frame, begin, end):
            return {'DEMO': pd.DataFrame(
                dict(open=100, high=103, low=99, close=101),
                index=pd.to_datetime(stamps, unit='s', utc=True))}

        def quote(self, contract):
            return self.quotes.quote(contract)

    data = Data()
    with db.tx() as c:
        db.put(c, VERSION + ':week:2026-09-21',
               {'sessions': [dict(date='2026-09-21', open=start - 3600,
                                  close=start + 3600)]})
        save(db, c, dict(id='x', week='2026-09-21', ticker='DEMO',
                         status='OPEN', direction='CALL', target_price=102,
                         entry_price=100, model_entry_time=start,
                         contract=dict(CONTRACT), quote=_q(1.0)))
    monitor(db, data, start + 615)
    with db.tx() as c:
        p = c.execute(select(weekly.c.payload)).scalar_one()
    assert p['status'] == 'WIN'
    assert data.quotes.calls == 2
    assert p['exit_quote']['quote_age_seconds'] == 0.5
