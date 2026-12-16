"""Pre-selection apex capture pass (2026-12-13).

The flip+magnet archive census found a fresh-at-selection (<=1800 s at
the 09:35 CT Daily Spread selection) apex snapshot on only 4 of 28
mornings: the research rotation starved the apex feeds around the
open. These tests pin the fix in compass/research.py:

- inside 09:05-09:35 CT on a trading day, an apex write still owed to
  any gamma-capture set symbol preempts the whole rotation;
- the pass works through the set oldest-attempt-first and stops
  preempting once every set symbol has a successful in-window write;
- a set symbol outside the focus rotation is still captured (its feed
  is built for the pass only);
- outside the window (or on a weekend) the pass does not exist and the
  rotation behaves exactly as before.
"""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from compass.store import Store
from compass import swing_ideas  # Register focused-position tables.
from compass.config import Config
from compass.providers import Collectors
from compass.research import (PRESELECTION_SET, _preselection_due,
                              collect, scheduled_feeds)

CT = ZoneInfo("America/Chicago")
MON_0907 = datetime(2026, 11, 2, 9, 7, tzinfo=CT).timestamp()
MON_0920 = datetime(2026, 11, 2, 9, 20, tzinfo=CT).timestamp()
MON_0930 = datetime(2026, 11, 2, 9, 30, tzinfo=CT).timestamp()
MON_1030 = datetime(2026, 11, 2, 10, 30, tzinfo=CT).timestamp()
SAT_0920 = datetime(2026, 11, 7, 9, 20, tzinfo=CT).timestamp()
WINDOW_START = datetime(2026, 11, 2, 9, 5, tzinfo=CT).timestamp()


@pytest.fixture
def db(tmp_path):
    store = Store('sqlite:///' + str(tmp_path / 'preselection.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def _apex_payload(symbol):
    return {'success': True, 'freshness': {},
            'data': {'symbol': symbol,
                     'snapshotTime': '2026-11-02T15:20:00Z',
                     'spotPrice': 100.0, 'gammaFlip': 99.0,
                     'levels': [{'strike': 101.0, 'score': 88,
                                 'netGEX': 1.0, 'totalOI': 100}]}}


def _worker(db, calls, now):
    cfg = Config(local=True, stocks=('SPY',), matrix='fixture')
    worker = Collectors(db, cfg)

    async def request(path, key):
        calls.append(key)
        if key.startswith('apex_'):
            return _apex_payload(key[5:]), now
        return {'data': []}, now

    worker.matrix_request = request
    return worker


def _seed_jobs(db, now, attempted_at):
    """Attempted-at rows for every scheduled NON-apex feed. Apex jobs
    are left absent (never attempted) unless a test satisfies them."""
    with db.tx() as c:
        for f in scheduled_feeds(db, c, Config(local=True, stocks=('SPY',),
                                               matrix='fixture'), now):
            if f.key.startswith('apex_'):
                continue
            db.put(c, 'research_job:' + f.key, {'attempted_at': attempted_at})


def _satisfy_set(db, except_=()):
    """Every set symbol landed a successful write just after the
    window opened, as the pass itself would have left the job rows."""
    with db.tx() as c:
        for symbol in PRESELECTION_SET:
            if symbol in except_:
                continue
            db.put(c, 'research_job:apex_' + symbol,
                   {'attempted_at': WINDOW_START + 60,
                    'succeeded_at': WINDOW_START + 60})


def test_pass_preempts_rotation_and_writes_state_and_event(db):
    async def run():
        calls = []
        worker = _worker(db, calls, MON_0920)
        # Everything is long overdue: without the pass the rotation
        # would pick a ranked feed, not necessarily an apex one.
        _seed_jobs(db, MON_0920, MON_0920 - 100000)
        await collect(worker, MON_0920)
        assert calls == ['apex_SPY']
        with db.tx() as c:
            apex = db.get(c, 'apex:SPY')
            assert apex and apex['received'] == MON_0920
            events = db.recent(c, 'research', 'apex_SPY')
            assert events and events[0]['ts'] == MON_0920
            job = db.get(c, 'research_job:apex_SPY')
            assert job['succeeded_at'] == MON_0920
        # Next turn works to the next owed symbol in the set.
        await collect(worker, MON_0920 + 5)
        assert calls == ['apex_SPY', 'apex_QQQ']
        await worker.close()
    asyncio.run(run())


def test_satisfied_set_falls_back_to_rotation(db):
    async def run():
        calls = []
        worker = _worker(db, calls, MON_0907)
        _seed_jobs(db, MON_0907, MON_0907)   # nothing due
        _satisfy_set(db)                     # every set symbol landed
        await collect(worker, MON_0907)
        assert calls == []
        await worker.close()
    asyncio.run(run())


def test_out_of_focus_symbol_is_still_captured(db):
    async def run():
        calls = []
        worker = _worker(db, calls, MON_0920)
        _seed_jobs(db, MON_0920, MON_0920)   # nothing due
        _satisfy_set(db, except_=('NVDA',))  # NVDA not in cfg focus
        await collect(worker, MON_0920)
        assert calls == ['apex_NVDA']
        with db.tx() as c:
            assert db.get(c, 'apex:NVDA')['received'] == MON_0920
        await worker.close()
    asyncio.run(run())


def test_late_window_reowes_spy_when_its_write_has_aged(db):
    """2026-12-16: the set landed at 09:06, but by 09:30 SPY's write is
    24 minutes old — inside the book's 1800 s limit only until 09:36.
    The late pass owes SPY once more, ahead of everything else."""
    async def run():
        calls = []
        worker = _worker(db, calls, MON_0930)
        _seed_jobs(db, MON_0930, MON_0930)   # nothing due
        _satisfy_set(db)                     # all landed at 09:06
        await collect(worker, MON_0930)
        assert calls == ['apex_SPY']
        with db.tx() as c:
            assert db.get(c, 'apex:SPY')['received'] == MON_0930
            job = db.get(c, 'research_job:apex_SPY')
            assert job['succeeded_at'] == MON_0930
        # The re-write satisfies the late pass: no third write.
        _seed_jobs(db, MON_0930 + 60, MON_0930 + 60)   # rotation quiet
        await collect(worker, MON_0930 + 60)
        assert calls == ['apex_SPY']
        await worker.close()
    asyncio.run(run())


def test_late_window_leaves_a_fresh_spy_write_alone(db):
    """A rotation write minutes before selection satisfies the late
    pass — no duplicate fetch."""
    async def run():
        calls = []
        worker = _worker(db, calls, MON_0930)
        _seed_jobs(db, MON_0930, MON_0930)   # nothing due
        _satisfy_set(db)
        with db.tx() as c:  # rotation refreshed SPY at 09:27
            db.put(c, 'research_job:apex_SPY',
                   {'attempted_at': MON_0930 - 180,
                    'succeeded_at': MON_0930 - 180})
        await collect(worker, MON_0930)
        assert calls == []
        await worker.close()
    asyncio.run(run())


def test_late_rewrite_is_spy_only_and_window_bound():
    """Other set symbols are never re-owed, and nothing is owed
    outside the window no matter how old SPY's write is."""
    jobs = {'research_job:apex_' + s: {'attempted_at': WINDOW_START + 60,
                                       'succeeded_at': WINDOW_START + 60}
            for s in PRESELECTION_SET}
    due = _preselection_due([], jobs, MON_0930)
    assert [f.key for f in due] == ['apex_SPY']
    fresh = dict(jobs)
    fresh['research_job:apex_SPY'] = {'attempted_at': MON_0930 - 60,
                                      'succeeded_at': MON_0930 - 60}
    assert _preselection_due([], fresh, MON_0930) == []
    assert _preselection_due([], jobs, MON_1030) == []
    # Before the late window opens, an aged SPY write is not re-owed.
    assert _preselection_due([], jobs, MON_0920) == []


def test_no_pass_outside_the_window(db):
    async def run():
        calls = []
        worker = _worker(db, calls, MON_1030)
        _seed_jobs(db, MON_1030, MON_1030)   # nothing due, set unsatisfied
        with db.tx() as c:  # apex_SPY attempted just now: not due either
            db.put(c, 'research_job:apex_SPY', {'attempted_at': MON_1030})
        await collect(worker, MON_1030)
        assert calls == []
        await worker.close()
    asyncio.run(run())
    assert _preselection_due([], {}, SAT_0920) == []
    assert _preselection_due([], {}, MON_1030) == []
