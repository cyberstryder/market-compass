"""Best Setups board: cache behavior + append-only board archive.

The archive tests mirror the darkpool_print set (2026-12-06): write
path, payload shape, re-serve dedupe, savepoint failure isolation,
caller-level isolation, kind-registration pin.
"""
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from compass.store import Store
from compass import best_setups as bs

CT = ZoneInfo('America/Chicago')
NOW = 1791000000.0


@pytest.fixture
def store_db(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'bs.db'))
    db.initialize()
    yield db
    db.engine.dispose()


def _row(ticker, side, rank, target=115.0, priced='2026-12-04T20:44:41.611Z'):
    return {'rank': rank, 'ticker': ticker, 'side': side,
            'sector': 'Technology', 'agree': 4, 'against': 1, 'net': 3,
            'boxes': {'flow': 'agree', 'chart': 'agree', 'events': 'none',
                      'insider': 'none', 'smart': 'agree',
                      'sector': 'agree', 'darkPool': 'info',
                      'dealers': 'conflict'},
            'plan': {'entryLow': 100.0, 'entryHigh': 102.0, 'stop': 95.0,
                     'target': target, 'ratio': 2.1, 'inZone': True,
                     'pricedAt': priced}}


def _boards_map(today_target=115.0):
    return {
        'today': {'bullish': [_row('AAPL', 'bullish', 1, today_target)],
                  'bearish': [_row('TSLA', 'bearish', 1)]},
        'swing': {'bullish': [_row('MSFT', 'bullish', 1)],
                  'bearish': []},
    }


# --- append-only board archive (2026-12-07) ---

def test_archive_boards_writes_events(store_db):
    with store_db.tx() as c:
        n = bs.archive_boards(store_db, c, _boards_map(), NOW)
    assert n == 2
    with store_db.tx() as c:
        rows = store_db.recent(c, 'tm_best_setups')
    assert len(rows) == 2
    by_horizon = {r['symbol']: r for r in rows}
    today = by_horizon['today']
    assert today['source'] == 'tradermatrix'
    assert today['ts'] == NOW
    payload = today['payload']
    assert payload['horizon'] == 'today'
    assert payload['fetched_at'] == NOW
    row = payload['bullish'][0]
    assert row['ticker'] == 'AAPL' and row['rank'] == 1
    assert row['agree'] == 4 and row['against'] == 1 and row['net'] == 3
    assert row['boxes']['dealers'] == 'conflict'
    plan = row['plan']
    assert plan['entryLow'] == 100.0 and plan['stop'] == 95.0
    assert plan['target'] == 115.0 and plan['ratio'] == 2.1
    assert plan['inZone'] is True
    assert plan['pricedAt'] == '2026-12-04T20:44:41.611Z'
    assert payload['bearish'][0]['ticker'] == 'TSLA'
    swing = by_horizon['swing']['payload']
    assert swing['bullish'][0]['ticker'] == 'MSFT'
    assert swing['bearish'] == []


def test_archive_boards_dedupes_reserved_board(store_db):
    with store_db.tx() as c:
        assert bs.archive_boards(store_db, c, _boards_map(), NOW) == 2
    # The same board re-served on the next refresh writes nothing.
    with store_db.tx() as c:
        assert bs.archive_boards(store_db, c, _boards_map(), NOW + 900) == 0
    with store_db.tx() as c:
        assert len(store_db.recent(c, 'tm_best_setups')) == 2
    # One repriced row on one horizon: only that horizon lands again.
    with store_db.tx() as c:
        assert bs.archive_boards(store_db, c, _boards_map(116.0),
                                 NOW + 1800) == 1
    with store_db.tx() as c:
        rows = store_db.recent(c, 'tm_best_setups')
    assert len(rows) == 3
    assert len([r for r in rows if r['symbol'] == 'today']) == 2
    assert len([r for r in rows if r['symbol'] == 'swing']) == 1


def test_archive_boards_failure_returns_none(store_db, monkeypatch):
    def boom(self, *a, **k):
        raise RuntimeError('db down')
    monkeypatch.setattr(Store, 'append', boom)
    with store_db.tx() as c:
        assert bs.archive_boards(store_db, c, _boards_map(), NOW) is None


def test_archive_boards_savepoint_isolates_failure(store_db, monkeypatch):
    real_append = Store.append

    def flaky(self, c, kind, source, symbol, *a, **k):
        if symbol == 'swing':
            raise RuntimeError('swing append down')
        return real_append(self, c, kind, source, symbol, *a, **k)
    monkeypatch.setattr(Store, 'append', flaky)
    with store_db.tx() as c:
        # 'today' appends, 'swing' raises: the savepoint must roll the
        # whole archive back and leave the caller's transaction usable.
        assert bs.archive_boards(store_db, c, _boards_map(), NOW) is None
        store_db.put(c, 'marker:after_archive_failure', {'ok': True})
    with store_db.tx() as c:
        assert store_db.get(c, 'marker:after_archive_failure') == {'ok': True}
        assert store_db.recent(c, 'tm_best_setups') == []


# --- boards() integration: fetch archives, failure never sinks the read ---

def _cfg():
    return SimpleNamespace(matrix='test-key')


def test_boards_archives_on_fresh_fetch(store_db, monkeypatch):
    monkeypatch.setattr(bs, '_fetch_boards', lambda key: _boards_map())
    with store_db.tx() as c:
        out = bs.boards(store_db, c, _cfg(), NOW)
    assert out is not None and out['fetched_at'] == NOW
    with store_db.tx() as c:
        assert store_db.get(c, bs.CACHE_KEY)['fetched_at'] == NOW
        assert len(store_db.recent(c, 'tm_best_setups')) == 2
    # Inside the TTL the cache serves: no refetch, no new events.
    monkeypatch.setattr(bs, '_fetch_boards',
                        lambda key: (_ for _ in ()).throw(
                            AssertionError('refetch inside TTL')))
    with store_db.tx() as c:
        out = bs.boards(store_db, c, _cfg(), NOW + 60)
    assert out is not None and out['fetched_at'] == NOW
    # Past the TTL an unchanged board refetches but dedupes to nothing.
    monkeypatch.setattr(bs, '_fetch_boards', lambda key: _boards_map())
    with store_db.tx() as c:
        out = bs.boards(store_db, c, _cfg(), NOW + bs.CACHE_TTL + 1)
    assert out is not None
    with store_db.tx() as c:
        assert len(store_db.recent(c, 'tm_best_setups')) == 2


def test_boards_archive_failure_does_not_fail_read(store_db, monkeypatch):
    monkeypatch.setattr(bs, '_fetch_boards', lambda key: _boards_map())

    def boom(*a, **k):
        raise RuntimeError('archive exploded')
    monkeypatch.setattr(bs, 'archive_boards', boom)
    with store_db.tx() as c:
        out = bs.boards(store_db, c, _cfg(), NOW)
    assert out is not None and out['boards']['today']
    with store_db.tx() as c:
        assert store_db.get(c, bs.CACHE_KEY)['fetched_at'] == NOW


# --- capture window + registration ---

def _ct_ts(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=CT).timestamp()


def test_capture_open_window():
    assert bs.capture_open(_ct_ts(2026, 12, 7, 10, 0)) is True   # Mon RTH
    assert bs.capture_open(_ct_ts(2026, 12, 7, 3, 0)) is True    # opens 03:00
    assert bs.capture_open(_ct_ts(2026, 12, 7, 16, 45)) is True  # closes 16:45
    assert bs.capture_open(_ct_ts(2026, 12, 7, 2, 59)) is False
    assert bs.capture_open(_ct_ts(2026, 12, 7, 16, 46)) is False
    assert bs.capture_open(_ct_ts(2026, 12, 12, 10, 0)) is False  # Saturday


def test_capture_kind_registered_in_archive_policies():
    from compass.archive_prune import EVENT_POLICY
    from compass import copy_archive
    kinds = {}
    for name, spec in EVENT_POLICY.items():
        for kind in spec['kinds']:
            kinds[kind] = (name, spec)
    assert 'tm_best_setups' in kinds
    # Permanence class, like chain_eod/darkpool_print: the events
    # archive is the only board history that exists.
    assert kinds['tm_best_setups'][1]['retention_days'] == 36500
    assert kinds['tm_best_setups'][1]['requires_archive'] is True
    assert copy_archive._retention_days('tm_best_setups') is not None
