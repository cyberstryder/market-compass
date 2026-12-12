"""Storage-audit cut 2 (2026-12-11): QUOTE_SAMPLE_1HZ_ENABLED thins the
kind='quote' events copy to one row per (source, symbol, source-second).

Pins the three contract points:
(a) flag OFF (the default) — write behavior identical to before the
    sampler existed: every accepted sample persists.
(b) flag ON — at most one persisted quote per contract per second, and
    the kept one is the last presented for that second.
(c) the reader contract — quote_path.recorded_path replays a sampled
    stream correctly: per second it resolves exactly the quote the
    unsampled path's last-in-second observation carries.
"""
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from compass.config import Config
from compass.providers import Collectors
from compass.quote_path import recorded_path
from compass.quote_sampling import QuoteSampler
from compass.store import Store, events


@pytest.fixture
def db(tmp_path):
    store = Store('sqlite:///' + str(tmp_path / 'quotes.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def collector(db, enabled):
    # A Collectors with only the attributes the quote writers touch —
    # __init__ (HTTP client, iceberg) is not needed on this path.
    c = object.__new__(Collectors)
    c.db = db
    c.cfg = SimpleNamespace(quote_sample_1hz=enabled)
    return c


def q(stamp, price):
    return dict(ts=stamp, bid=price, ask=price + 0.05, bid_size=10, ask_size=10,
                socket_read_at=stamp + 0.05)


def persisted(db, symbol=None):
    with db.tx() as c:
        rows = c.execute(select(events.c.symbol, events.c.ts, events.c.payload)
                         .where(events.c.kind == 'quote')
                         .order_by(events.c.ts, events.c.id)).all()
    return [(r.symbol, r.ts, r.payload) for r in rows
            if symbol is None or r.symbol == symbol]


BASE = 1_700_000_000.0
DENSE = [('AAA', q(BASE + 0.10, 100.0), True), ('AAA', q(BASE + 0.30, 100.3), True),
         ('AAA', q(BASE + 0.55, 100.5), True), ('AAA', q(BASE + 0.90, 100.9), True),
         ('AAA', q(BASE + 1.20, 101.2), True), ('AAA', q(BASE + 1.80, 101.8), True),
         ('BBB', q(BASE + 0.25, 50.2), True), ('BBB', q(BASE + 0.75, 50.7), True),
         ('BBB', q(BASE + 2.05, 52.0), True)]


# --- the flag itself -------------------------------------------------------

def test_flag_defaults_off_and_env_enables(monkeypatch):
    monkeypatch.delenv('QUOTE_SAMPLE_1HZ_ENABLED', raising=False)
    assert Config().quote_sample_1hz is False
    monkeypatch.setenv('QUOTE_SAMPLE_1HZ_ENABLED', 'true')
    assert Config().quote_sample_1hz is True


# --- (a) flag off: byte-identical write behavior ---------------------------

def test_flag_off_persists_every_sample(db):
    Collectors.quote_batch(collector(db, False), 'alpaca', list(DENSE))
    got = [(s, ts) for s, ts, _ in persisted(db)]
    assert got == [(s, qq['ts']) for s, qq, _ in
                   sorted(DENSE, key=lambda r: r[1]['ts'])]


def test_flag_off_single_quote_path_persists(db):
    c = collector(db, False)
    Collectors.quote(c, 'alpaca', 'AAA', q(BASE + 0.10, 100.0))
    Collectors.quote(c, 'alpaca', 'AAA', q(BASE + 0.40, 100.4))
    assert [ts for _, ts, _ in persisted(db, 'AAA')] == [BASE + 0.10, BASE + 0.40]


# --- (b) flag on: one per contract per second, last presented --------------

def test_flag_on_keeps_last_in_second(db):
    Collectors.quote_batch(collector(db, True), 'alpaca', list(DENSE))
    got = persisted(db)
    assert [(s, ts) for s, ts, _ in got] == [
        ('BBB', BASE + 0.75), ('AAA', BASE + 0.90),
        ('AAA', BASE + 1.80), ('BBB', BASE + 2.05)]
    by_ts = {ts: p for _, ts, p in got}
    assert by_ts[BASE + 0.90]['bid'] == 100.9   # last of four in that second
    assert by_ts[BASE + 1.80]['bid'] == 101.8


def test_flag_on_watermark_drops_later_batch_same_second(db):
    c = collector(db, True)
    Collectors.quote_batch(c, 'alpaca', [('AAA', q(BASE + 0.90, 100.9), True)])
    # A later batch presenting another quote inside the same second must
    # not add a second row for it; the next second persists normally.
    Collectors.quote_batch(c, 'alpaca', [('AAA', q(BASE + 0.95, 100.95), True),
                                         ('AAA', q(BASE + 1.05, 101.0), True)])
    assert [ts for _, ts, _ in persisted(db, 'AAA')] == [BASE + 0.90, BASE + 1.05]


def test_flag_on_databento_branch_sampled(db):
    items = [('MNQZ6@1', q(BASE + 0.05, 10.0), True), ('MNQZ6@1', q(BASE + 0.30, 10.3), True),
             ('MNQZ6@1', q(BASE + 0.60, 10.6), True), ('MNQZ6@1', q(BASE + 0.95, 10.9), True),
             ('MNQZ6@1', q(BASE + 1.10, 11.1), True)]
    Collectors.quote_batch(collector(db, True), 'databento', items)
    got = persisted(db, 'MNQZ6@1')
    assert [ts for _, ts, _ in got] == [BASE + 0.95, BASE + 1.10]
    assert got[0][2]['bid'] == 10.9


def test_flag_on_single_quote_path_sampled(db):
    c = collector(db, True)
    Collectors.quote(c, 'alpaca', 'AAA', q(BASE + 0.10, 100.0))
    Collectors.quote(c, 'alpaca', 'AAA', q(BASE + 0.40, 100.4))  # same second: dropped
    Collectors.quote(c, 'alpaca', 'AAA', q(BASE + 1.05, 101.0))
    assert [ts for _, ts, _ in persisted(db, 'AAA')] == [BASE + 0.10, BASE + 1.05]
    with db.tx() as conn:  # latest state still tracks every sample
        assert db.get(conn, 'quote:AAA')['ts'] == BASE + 1.05


def test_flag_on_record_false_still_persists_nothing(db):
    Collectors.quote_batch(collector(db, True), 'alpaca',
                           [('AAA', q(BASE + 0.10, 100.0), False)])
    assert persisted(db) == []


def test_sampler_sources_are_independent():
    s = QuoteSampler()
    items = [('AAA', q(BASE + 0.10, 1.0)), ('AAA', q(BASE + 0.90, 2.0))]
    assert len(s.filter('alpaca', items)) == 1
    # Same symbol+second under a different source is a different stream.
    assert len(s.filter('databento', items)) == 1
    assert s.filter('alpaca', items) == []


# --- (c) reader replay against a sampled stream ----------------------------

def _replay(db, symbol, after, until):
    with db.tx() as c:
        observations, truncated, check = recorded_path(db, c, symbol, after, until)
    assert not truncated
    return observations, check


def test_recorded_path_resolves_sampled_stream(db, tmp_path):
    now = time.time()
    base = int(now) - 8
    items = []
    for sec in range(6):
        for frac, price in ((0.05, 200.0), (0.30, 200.3), (0.60, 200.6), (0.90, 200.9)):
            items.append(('SPY', q(base + sec + frac, price + sec), True))
    Collectors.quote_batch(collector(db, True), 'alpaca', items)
    until = time.time() + 5
    sampled, check = _replay(db, 'SPY', base - 1, until)
    assert check['usable_rows'] == 6
    assert [o['ts'] for o in sampled] == [base + sec + 0.90 for sec in range(6)]

    full = Store('sqlite:///' + str(tmp_path / 'full.db'))
    full.initialize()
    try:
        Collectors.quote_batch(collector(full, False), 'alpaca', items)
        with full.tx() as c:
            dense, _, dense_check = recorded_path(full, c, 'SPY', base - 1, until)
    finally:
        full.engine.dispose()
    assert dense_check['usable_rows'] == 24
    last_per_second = {}
    for o in dense:
        last_per_second[int(o['ts'] // 1)] = o
    # The sampled replay's observation for each second IS the dense
    # replay's last observation in that second — same quote, same price.
    assert [(o['ts'], o['bid']) for o in sampled] == \
           [(last_per_second[int(o['ts'] // 1)]['ts'],
             last_per_second[int(o['ts'] // 1)]['bid']) for o in sampled]
