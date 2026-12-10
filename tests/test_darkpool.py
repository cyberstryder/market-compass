"""Tests for compass/darkpool.py (MCP dark pool discovery + confirmation)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from compass.darkpool import (find_darkpool_tool, _extract_prints,
                              _normalize_print, confirmation_for,
                              MIN_NOTIONAL)


def test_find_darkpool_tool():
    tools = [
        {"name": "get_unusual_activity", "description": "Options flow"},
        {"name": "get_dark_pool_flow", "description": "Dark pool prints"},
        {"name": "get_gex_ticker", "description": "GEX"},
    ]
    tool = find_darkpool_tool(tools)
    assert tool["name"] == "get_dark_pool_flow"


def test_find_darkpool_tool_prefers_name_match():
    tools = [
        {"name": "get_flow", "description": "dark pool prints here"},
        {"name": "dark_pool", "description": "prints"},
    ]
    assert find_darkpool_tool(tools)["name"] == "dark_pool"


def test_find_darkpool_tool_none():
    tools = [{"name": "get_gex", "description": "gamma"}]
    assert find_darkpool_tool(tools) is None
    assert find_darkpool_tool([]) is None
    assert find_darkpool_tool(None) is None


def test_extract_prints_content_envelope():
    import json
    result = {"content": [
        {"type": "text",
         "text": json.dumps([{"symbol": "SPY", "notional": 1000000}])},
    ]}
    prints = _extract_prints(result)
    assert len(prints) == 1
    assert prints[0]["symbol"] == "SPY"


def test_extract_prints_nested_key():
    result = {"prints": [{"symbol": "QQQ", "notional": 2000000}]}
    prints = _extract_prints(result)
    assert len(prints) == 1


def test_extract_prints_empty():
    assert _extract_prints(None) == []
    assert _extract_prints({}) == []
    assert _extract_prints({"content": [{"type": "text", "text": "not json"}]}) == []


def test_normalize_print():
    p = _normalize_print({"symbol": "spy", "side": "buy",
                          "notional": "1500000", "price": 745.5,
                          "timestamp": 1791000000})
    assert p["symbol"] == "SPY"
    assert p["direction"] == "bullish"
    assert p["notional"] == 1500000.0
    assert p["price"] == 745.5


def test_normalize_print_direction_variants():
    assert _normalize_print({"symbol": "A", "direction": "bearish"})["direction"] == "bearish"
    assert _normalize_print({"symbol": "A", "side": "s"})["direction"] == "bearish"
    assert _normalize_print({"symbol": "A"})["direction"] is None


class _FakeDB:
    def __init__(self, store):
        self._store = store
    def get(self, c, key, default=None):
        return self._store.get(key, default)


def _agg_store(now, total=4000000, net=2000000, prints=25, age=3600):
    return {"darkpool:latest": {
        "status": "ok", "at": now - 100,
        "aggregates": {"SPY": {
            "symbol": "SPY", "aggregate": True, "ts": now - age,
            "print_count": prints, "total_notional": total,
            "net_notional": net}}}}


def test_confirmation_same_direction():
    now = 1791000000
    db = _FakeDB(_agg_store(now))
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is True
    assert out["strong"] is True  # net is half of total
    assert out["print_count"] == 25
    assert out["notional"] == 4000000
    assert out["net_notional"] == 2000000


def test_confirmation_opposite_lean_does_not_confirm():
    now = 1791000000
    db = _FakeDB(_agg_store(now, net=-2000000))
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is False
    out = confirmation_for("SPY", "bearish", db, None, now)
    assert out["confirmed"] is True


def test_confirmation_below_min_notional():
    now = 1791000000
    db = _FakeDB(_agg_store(now, total=MIN_NOTIONAL - 1, net=100))
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is False


def test_confirmation_stale():
    now = 1791000000
    db = _FakeDB(_agg_store(now, age=100000))
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is False  # outside 24h window
    assert out["reason"] == "stale"


def test_confirmation_no_data():
    db = _FakeDB({})
    out = confirmation_for("SPY", "bullish", db, None, 1791000000)
    assert out["confirmed"] is False
    assert out["reason"] == "no_data"


def test_confirmation_legacy_prints_still_read():
    # A pre-aggregate-era latest row (tape prints) degrades gracefully.
    now = 1791000000
    store = {"darkpool:latest": {
        "status": "ok", "at": now - 100,
        "prints": [{"symbol": "SPY", "direction": None,
                    "notional": 1000000, "ts": now - 3600}]}}
    db = _FakeDB(store)
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is True
    assert out["strong"] is False


# --- append-only archive (2026-12-06 prints; 2026-12-10 aggregates) ---

import json

import pytest
from types import SimpleNamespace

from compass.store import Store
from compass import darkpool as dp

ANOW = 1791000000.0


@pytest.fixture
def store_db(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'dp.db'))
    db.initialize()
    yield db
    db.engine.dispose()


def _snapshots():
    base = {"aggregate": True, "window_days": 1, "day": "2026-12-10",
            "truncated": False, "ts": ANOW}
    return [
        dict(base, symbol="SPY", print_count=120, total_notional=900000000.0,
             net_notional=120000000.0, accumulation_notional=510000000.0,
             distribution_notional=390000000.0, largest_print=4000000.0),
        dict(base, symbol="QQQ", print_count=80, total_notional=500000000.0,
             net_notional=-60000000.0, accumulation_notional=220000000.0,
             distribution_notional=280000000.0, largest_print=3000000.0),
    ]


def test_archive_prints_writes_events(store_db):
    with store_db.tx() as c:
        n = dp.archive_prints(store_db, c, _snapshots(), ANOW, 'get_dark_pool')
    assert n == 2
    with store_db.tx() as c:
        rows = store_db.recent(c, 'darkpool_print')
    assert len(rows) == 2
    by_symbol = {r['symbol']: r for r in rows}
    spy = by_symbol['SPY']
    assert spy['payload']['aggregate'] is True
    assert spy['payload']['print_count'] == 120
    assert spy['payload']['net_notional'] == 120000000.0
    assert spy['payload']['tool'] == 'get_dark_pool'
    assert spy['payload']['scan_at'] == ANOW
    assert by_symbol['QQQ']['payload']['net_notional'] == -60000000.0


def test_archive_prints_dedupes_reserved_prints(store_db):
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, _snapshots(), ANOW, 't') == 2
    # The MCP tool re-serves the same window next scan: no dupes.
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, _snapshots(), ANOW + 300, 't') == 0
    # A changed summary is a new fact and lands.
    changed = _snapshots()
    changed[0] = dict(changed[0], print_count=121,
                      total_notional=905000000.0, net_notional=125000000.0)
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, changed, ANOW + 600, 't') == 1
    with store_db.tx() as c:
        assert len(store_db.recent(c, 'darkpool_print')) == 3


def test_archive_prints_failure_returns_none(store_db, monkeypatch):
    def boom(self, *a, **k):
        raise RuntimeError('db down')
    monkeypatch.setattr(Store, 'append', boom)
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, _snapshots(), ANOW, 't') is None


def _agg_result(symbol, print_count=120, total=900000000.0, net=120000000.0,
                failed=False):
    payload = {"ticker": symbol, "windowDays": 1,
               "summary": {"printCount": print_count,
                           "totalNotional": total,
                           "netNotional": net,
                           "accumulationNotional": (total + net) / 2,
                           "distributionNotional": (total - net) / 2,
                           "largestPrint": 4000000.0},
               "totalPrints": print_count, "truncated": False,
               "failed": failed}
    return {"content": [{"type": "text", "text": json.dumps(payload)}]}


def _scan_ready(store_db, monkeypatch, results):
    with store_db.tx() as c:
        store_db.put(c, 'darkpool:tool_name', 'get_dark_pool')
    monkeypatch.setattr(
        dp, 'call_tool',
        lambda key, name, arguments=None, **k: results[arguments["symbol"]])
    # Store.health opens its own transaction; called from inside the scan
    # test's outer tx it deadlocks sqlite's file lock (on production
    # Postgres the sibling tx writes a different row and is fine). Stub
    # it, the same pattern as test_project_import_lifecycle.
    monkeypatch.setattr(store_db, 'health', lambda *a, **k: None)
    return SimpleNamespace(darkpool=True, matrix='test-key',
                           watch_symbols=('SPY', 'QQQ'))


def test_scan_archives_snapshots(store_db, monkeypatch):
    results = {"SPY": _agg_result("SPY"), "QQQ": _agg_result("QQQ", net=-5e7)}
    cfg = _scan_ready(store_db, monkeypatch, results)
    with store_db.tx() as c:
        out = dp.scan(store_db, c, cfg, ANOW)
    assert out['ran'] is True and out['polled'] == 2 and out['archived'] == 2
    with store_db.tx() as c:
        latest = store_db.get(c, 'darkpool:latest')
        assert latest['status'] == 'ok'
        assert latest['aggregates']['SPY']['print_count'] == 120
        assert latest['print_count'] == 240
        assert len(store_db.recent(c, 'darkpool_print')) == 2
    # Second scan over an unchanged window archives nothing new.
    with store_db.tx() as c:
        out = dp.scan(store_db, c, cfg, ANOW + 300)
    assert out['archived'] == 0


def test_scan_failed_vendor_read_is_unavailable_not_zero(store_db, monkeypatch):
    results = {"SPY": _agg_result("SPY", failed=True),
               "QQQ": _agg_result("QQQ", failed=True)}
    cfg = _scan_ready(store_db, monkeypatch, results)
    with store_db.tx() as c:
        out = dp.scan(store_db, c, cfg, ANOW)
    assert out['polled'] == 0 and sorted(out['failed']) == ['QQQ', 'SPY']
    with store_db.tx() as c:
        latest = store_db.get(c, 'darkpool:latest')
        assert latest['status'] == 'unavailable'
        assert len(store_db.recent(c, 'darkpool_print')) == 0


def test_scan_archive_failure_does_not_fail_scan(store_db, monkeypatch):
    results = {"SPY": _agg_result("SPY"), "QQQ": _agg_result("QQQ")}
    cfg = _scan_ready(store_db, monkeypatch, results)

    def boom(*a, **k):
        raise RuntimeError('archive exploded')
    monkeypatch.setattr(dp, 'archive_prints', boom)
    with store_db.tx() as c:
        out = dp.scan(store_db, c, cfg, ANOW)
    assert out['ran'] is True and out['polled'] == 2 and out['archived'] is None
    with store_db.tx() as c:
        latest = store_db.get(c, 'darkpool:latest')
    assert latest['status'] == 'ok' and latest['print_count'] == 240


def test_call_tool_raises_on_is_error(monkeypatch):
    import httpx

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"result": {"isError": True, "content": [
                {"type": "text",
                 "text": "MCP error -32602: Required at symbol"}]}}

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(httpx, 'Client', _Client)
    with pytest.raises(RuntimeError, match='Required at symbol'):
        dp.call_tool('k', 'get_dark_pool', {})


def test_extract_aggregate():
    agg = dp._extract_aggregate(_agg_result("SPY"))
    assert agg['ticker'] == 'SPY'
    assert agg['summary']['print_count'] == 120
    assert agg['failed'] is False
    assert dp._extract_aggregate({"content": [{"type": "text",
                                               "text": "not json"}]}) is None
    assert dp._extract_aggregate(None) is None


def test_capture_kinds_registered_in_archive_policies():
    from compass.archive_prune import EVENT_POLICY
    from compass import copy_archive
    kinds = set()
    for spec in EVENT_POLICY.values():
        kinds.update(spec['kinds'])
    for kind in ('darkpool_print', 'flow_pulse_obs', 'flow_pulse'):
        assert kind in kinds, kind
        assert copy_archive._retention_days(kind) is not None, kind
