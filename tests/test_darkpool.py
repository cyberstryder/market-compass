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


def test_confirmation_same_direction():
    now = 1791000000
    store = {"darkpool:latest": {
        "status": "ok", "at": now - 100,
        "prints": [
            {"symbol": "SPY", "direction": "bullish",
             "notional": 2000000, "ts": now - 3600},
            {"symbol": "SPY", "direction": "bearish",
             "notional": 3000000, "ts": now - 3600},
        ]}}
    db = _FakeDB(store)
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is True
    assert out["strong"] is True
    assert out["print_count"] == 1  # only the bullish one matches direction
    assert out["notional"] == 2000000


def test_confirmation_below_min_notional():
    now = 1791000000
    store = {"darkpool:latest": {
        "status": "ok", "at": now - 100,
        "prints": [{"symbol": "SPY", "direction": "bullish",
                    "notional": MIN_NOTIONAL - 1, "ts": now - 3600}]}}
    db = _FakeDB(store)
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is False


def test_confirmation_stale():
    now = 1791000000
    store = {"darkpool:latest": {
        "status": "ok", "at": now - 100000,
        "prints": [{"symbol": "SPY", "direction": "bullish",
                    "notional": 5000000, "ts": now - 100000}]}}
    db = _FakeDB(store)
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is False  # outside 24h window


def test_confirmation_no_data():
    db = _FakeDB({})
    out = confirmation_for("SPY", "bullish", db, None, 1791000000)
    assert out["confirmed"] is False
    assert out["reason"] == "no_data"


def test_confirmation_direction_agnostic_counts_weak():
    now = 1791000000
    store = {"darkpool:latest": {
        "status": "ok", "at": now - 100,
        "prints": [{"symbol": "SPY", "direction": None,
                    "notional": 1000000, "ts": now - 3600}]}}
    db = _FakeDB(store)
    out = confirmation_for("SPY", "bullish", db, None, now)
    assert out["confirmed"] is True
    assert out["strong"] is False


# --- append-only print archive (2026-12-06) ---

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


def _prints():
    raws = [
        {"symbol": "SPY", "side": "buy", "notional": 1500000, "shares": 2500,
         "price": 600.0, "timestamp": ANOW - 60},
        {"symbol": "QQQ", "side": "sell", "notional": 900000, "shares": 1800,
         "price": 500.0, "timestamp": ANOW - 30},
    ]
    return [_normalize_print(r) for r in raws]


def test_archive_prints_writes_events(store_db):
    with store_db.tx() as c:
        n = dp.archive_prints(store_db, c, _prints(), ANOW, 'get_dark_pool_flow')
    assert n == 2
    with store_db.tx() as c:
        rows = store_db.recent(c, 'darkpool_print')
    assert len(rows) == 2
    by_symbol = {r['symbol']: r for r in rows}
    spy = by_symbol['SPY']
    assert spy['ts'] == ANOW - 60
    assert spy['payload']['direction'] == 'bullish'
    assert spy['payload']['notional'] == 1500000.0
    assert spy['payload']['tool'] == 'get_dark_pool_flow'
    assert spy['payload']['scan_at'] == ANOW
    assert by_symbol['QQQ']['payload']['direction'] == 'bearish'


def test_archive_prints_dedupes_reserved_prints(store_db):
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, _prints(), ANOW, 't') == 2
    # The MCP tool re-serves the same recent window next scan: no dupes.
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, _prints(), ANOW + 300, 't') == 0
    with store_db.tx() as c:
        assert len(store_db.recent(c, 'darkpool_print')) == 2


def test_archive_prints_failure_returns_none(store_db, monkeypatch):
    def boom(self, *a, **k):
        raise RuntimeError('db down')
    monkeypatch.setattr(Store, 'append', boom)
    with store_db.tx() as c:
        assert dp.archive_prints(store_db, c, _prints(), ANOW, 't') is None


def _scan_ready(store_db, monkeypatch, payload):
    with store_db.tx() as c:
        store_db.put(c, 'darkpool:tool_name', 'get_dark_pool_flow')
    monkeypatch.setattr(dp, 'call_tool', lambda *a, **k: payload)
    # Store.health opens its own transaction; called from inside the scan
    # test's outer tx it deadlocks sqlite's file lock (on production
    # Postgres the sibling tx writes a different row and is fine). Stub
    # it, the same pattern as test_project_import_lifecycle.
    monkeypatch.setattr(store_db, 'health', lambda *a, **k: None)
    return SimpleNamespace(darkpool=True, matrix='test-key')


def test_scan_archives_prints(store_db, monkeypatch):
    payload = {"prints": [
        {"symbol": "SPY", "side": "buy", "notional": 1500000, "shares": 2500,
         "price": 600.0, "timestamp": ANOW - 60},
        {"symbol": "QQQ", "side": "sell", "notional": 900000, "shares": 1800,
         "price": 500.0, "timestamp": ANOW - 30}]}
    cfg = _scan_ready(store_db, monkeypatch, payload)
    with store_db.tx() as c:
        out = dp.scan(store_db, c, cfg, ANOW)
    assert out['ran'] is True and out['prints'] == 2 and out['archived'] == 2
    with store_db.tx() as c:
        assert store_db.get(c, 'darkpool:latest')['status'] == 'ok'
        assert len(store_db.recent(c, 'darkpool_print')) == 2


def test_scan_archive_failure_does_not_fail_scan(store_db, monkeypatch):
    payload = {"prints": [
        {"symbol": "SPY", "side": "buy", "notional": 1500000, "shares": 2500,
         "price": 600.0, "timestamp": ANOW - 60}]}
    cfg = _scan_ready(store_db, monkeypatch, payload)

    def boom(*a, **k):
        raise RuntimeError('archive exploded')
    monkeypatch.setattr(dp, 'archive_prints', boom)
    with store_db.tx() as c:
        out = dp.scan(store_db, c, cfg, ANOW)
    assert out['ran'] is True and out['prints'] == 1 and out['archived'] is None
    with store_db.tx() as c:
        latest = store_db.get(c, 'darkpool:latest')
    assert latest['status'] == 'ok' and latest['print_count'] == 1


def test_capture_kinds_registered_in_archive_policies():
    from compass.archive_prune import EVENT_POLICY
    from compass import copy_archive
    kinds = set()
    for spec in EVENT_POLICY.values():
        kinds.update(spec['kinds'])
    for kind in ('darkpool_print', 'flow_pulse_obs', 'flow_pulse'):
        assert kind in kinds, kind
        assert copy_archive._retention_days(kind) is not None, kind
