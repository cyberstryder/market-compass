"""Predictive Zones C2 LIVE sends (2026-12-22, Josh's explicit
override of the never-live verdict gate for arm C2 only):
files/predictive-zones-c2-live-send-override-2026-12-22.md.

Pins:
1. Flag OFF (the shipped default): zero sends, zero outbox rows,
   zero record stamps, zero live-send events — the shadow book is
   byte-identical to the pre-override build, and dispatch is inert.
2. Flag ON: sends fire ONLY for arm C2 positions — arms A and C
   never queue — at 2 micros, in the established TradersPost
   payload shape (root ticker, market entry, absolute initial
   stop, far trailer target in place of a take-profit, exit +
   cancel close), even though BOTH master-gate flags
   (TRADERSPOST_ENABLED / TRADERSPOST_SENDS_ENABLED) are off:
   PREDICTIVE_ZONES_C2_SENDS_ENABLED is an independent gate.
3. The $1,500 kill switch: trips on drawdown from the high-water
   mark, blocks new entries (recorded as skips), and still sends
   exits for already-open sent positions. The guard runs on the
   arm's modeled P&L at the send size — this book's shadow already
   models 2 micros, so the factor is 1 (the sweep's is qty,
   because its shadow models 1 contract).
4. Every send / skipped send is recorded in the book's event
   stream (kind predictive_zones, live_send marker) and stamped
   on the record.
5. Dispatch outcomes stamped on the stored record row survive
   later scan persists (the feed-copy refresh).
"""
import json
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

import compass.app  # noqa: F401  (registers every table in store meta)
from compass import predictive_zones as pz
from compass import traderspost
from compass.config import Config
from compass.store import (Store, events,
                           predictive_zones_push_outbox)

CT = ZoneInfo("America/Chicago")
HOOK = 'https://example.invalid/hook'


def ts(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=CT).timestamp()


FRI = ts(2026, 12, 4, 10, 0)          # Friday 10:00 CT
SUN = ts(2026, 12, 6, 17, 0)          # Sunday Globex open 17:00 CT
PDH, PDL = 7322.0, 7278.25            # Friday full-day extremes


class Resp:
    def __init__(self, body=b'{"success":true,"id":"tp-test-1"}'):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


@pytest.fixture
def posts(monkeypatch):
    """Capture urlopen calls as (url, payload-dict) pairs."""
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append((req.full_url, json.loads(req.data)))
        return Resp()

    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    return calls


@pytest.fixture
def db(tmp_path):
    store = Store('sqlite:///' + str(tmp_path / 'pz_live.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def _cfg(armed=False):
    c = Config(local=True, stocks=('AMD',), watchlist=(),
               sector_etfs=(), swing_ideas=False,
               morning_enabled=False, discovery=False)
    # Both master-gate flags OFF: the arm's own flag is the gate.
    c.traderspost_enabled = False
    c.traderspost_sends_enabled = False
    c.traderspost_webhook_url = HOOK
    c.traderspost_webhook_url_2 = ''
    c.predictive_zones = True
    c.ict_push_enabled = False
    c.predictive_zones_c2_sends_enabled = armed
    return c


def _outbox(db):
    with db.tx() as c:
        return db.prefix(c, pz.SEND_OUTBOX_PREFIX)


def _live_events(db):
    with db.tx() as c:
        rows = c.execute(select(events.c.payload).where(
            events.c.kind == 'predictive_zones')).scalars().all()
    return [p for p in rows if isinstance(p, dict) and p.get('live_send')]


def _events_of(db, kind):
    return [p for p in _live_events(db) if p.get('event') == kind]


def _records(db):
    with db.tx() as c:
        return db.prefix(c, pz.PREFIX)


# ------------------------------------------------------------ scan drive --

def _bar(t, o, h, l, c, v=100):
    return {"ts": t, "o": o, "h": h, "l": l, "c": c, "v": v}


def _minute_bars(start, specs):
    out = []
    for i, s in enumerate(specs):
        v = s[4] if len(s) > 4 else 100
        out.append(_bar(start + 60 * i, s[0], s[1], s[2], s[3], v))
    return out


def _flat_bucket(start, px=7300.0, rng=2.0):
    return _minute_bars(start, [(px, px + rng, px - rng, px, 100)] * 15)


def _sweep_short_bucket(start):
    specs = [(7324.0, 7326.0, 7323.0, 7325.0, 100)] * 15
    specs[7] = (7325.0, 7331.0, 7324.0, 7326.0, 100)
    specs[14] = (7324.0, 7326.0, 7319.0, 7320.0, 100)
    return _minute_bars(start, specs)


def _seed_window(db, bars):
    rows = [[b["ts"], b["o"], b["h"], b["l"], b["c"], b["v"]]
            for b in bars]
    with db.tx() as c:
        db.put(c, "bar_window:MES.c.0", rows)


def _open_scan_bars():
    """Friday extremes + 16 flat buckets (enough 15-min history for
    the Wilder ATR to seed, so arm C2 is live at entry) + the sweep
    bucket + its trigger bar."""
    bars = [_bar(FRI, 7300.0, PDH, PDL, 7300.0, 500)]
    for i in range(16):
        bars += _flat_bucket(SUN + i * 900)
    sweep_start = SUN + 16 * 900
    bars += _sweep_short_bucket(sweep_start)
    bars.append(_bar(sweep_start + 900, 7320.0, 7321.0, 7318.0, 7319.0))
    return bars, sweep_start


def _scan(db, cfg, now):
    with db.tx() as c:
        return pz.scan(db, c, cfg, now=now)


def _open_record_via_scan(db, cfg):
    bars, sweep_start = _open_scan_bars()
    _scan(db, cfg, SUN - 3600)                    # arm the book
    _seed_window(db, bars)
    out = _scan(db, cfg, sweep_start + 960)
    assert out["opened"] == 1
    recs = _records(db)
    assert len(recs) == 1
    return next(iter(recs.values())), bars, sweep_start


# ---------------------------------------------------------------------------
# 1. Flag OFF: nothing happens anywhere

def test_flag_off_zero_sends_zero_trace(db, posts):
    cfg = _cfg(armed=False)
    assert pz.sends_armed(cfg) is False
    rec, _, _ = _open_record_via_scan(db, cfg)
    assert rec["direction"] == "short"
    assert rec["arms"]["C2"]["status"] == "open"
    assert _outbox(db) == {}
    assert 'live_send' not in rec
    assert _live_events(db) == []
    assert pz.dispatch_live_sends(cfg, db) == 0
    assert posts == []


def test_flag_default_off_on_plain_config(db):
    """The Config field itself defaults OFF (env unset)."""
    c = Config(local=True, stocks=('AMD',), watchlist=(),
               sector_etfs=(), swing_ideas=False,
               morning_enabled=False, discovery=False)
    assert c.predictive_zones_c2_sends_enabled is False
    assert pz.sends_armed(c) is False
    assert pz.sends_armed(object()) is False


# ---------------------------------------------------------------------------
# 2. Flag ON: the full lifecycle sends, C2 only

def test_flag_on_scan_lifecycle_entry_then_exit(db, posts):
    cfg = _cfg(armed=True)
    assert cfg.traderspost_sends_enabled is False  # independence pin
    rec, bars, sweep_start = _open_record_via_scan(db, cfg)
    rid = rec["id"]
    stop = rec["stop_initial"]
    entry = rec["entry"]

    # Entry queued in the opening scan's transaction; nothing else.
    rows = _outbox(db)
    assert len(rows) == 1
    row = next(iter(rows.values()))
    assert row['kind'] == 'entry' and row['status'] == 'queued'
    assert row['record_id'] == rid
    assert rec['live_send']['status'] == 'queued'

    # A later bar takes out the initial stop: every arm exits, and
    # the C2 close queues the exit send.
    bars = bars + [_bar(sweep_start + 960, 7325.0, stop + 5.0,
                        7324.0, stop + 4.0)]
    _seed_window(db, bars)
    _scan(db, cfg, sweep_start + 960 + 3600)
    recs = _records(db)
    rec = recs[rid]
    assert rec["arms"]["C2"]["status"] == "closed"
    assert rec["arms"]["C2"]["exit_reason"] == "stop"
    rows = _outbox(db)
    assert len(rows) == 2
    assert {r['kind'] for r in rows.values()} == {'entry', 'close'}
    assert rec['live_send']['exit_status'] == 'queued'

    assert pz.dispatch_live_sends(cfg, db) == 2
    entries = [b for _, b in posts if b.get('action') in ('buy', 'sell')]
    exits = [b for _, b in posts if b.get('action') == 'exit']
    assert len(entries) == 1 and len(exits) == 1
    assert all(url == HOOK for url, _ in posts)
    body = entries[0]
    assert body['ticker'] == 'MES'
    assert body['quantity'] == 2
    assert body['orderType'] == 'market'
    assert body['timeInForce'] == 'day'
    assert body['strategy'] == 'predictive-zones'
    assert body['action'] == 'sell'                    # the short
    assert body['price'] == entry
    # The absolute initial stop, and the far trailer target in place
    # of a take-profit (C2 has none — the trail is the exit).
    assert body['stopLoss'] == {'type': 'stop', 'stopPrice': stop}
    assert body['takeProfit'] == {
        'limitPrice': entry - 10.0 * (stop - entry)}
    assert body['extras']['signal_id'] == 'entry:' + rid
    assert exits[0]['ticker'] == 'MES'
    assert exits[0]['cancel'] is True
    assert exits[0]['extras']['signal_id'] == 'close:' + rid

    rec = _records(db)[rid]
    assert rec['live_send']['status'] == 'sent'
    assert rec['live_send']['exit_status'] == 'sent'
    assert len(_events_of(db, 'live_send_entry')) == 1
    assert _events_of(db, 'live_send_entry')[0]['ok'] is True
    assert len(_events_of(db, 'live_send_exit')) == 1
    with db.tx() as c:
        st = db.get(c, pz.LIVE_STATE_KEY)
    assert st['sent_count'] == 1
    assert st['closed_count'] == 1
    assert st['stopped'] is False
    # The guard took the arm's modeled P&L at the send size (factor
    # 1: the shadow already models 2 micros).
    assert st['cum_pnl'] == rec["arms"]["C2"]["pnl"]


# ---------------------------------------------------------------------------
# 3. Scope: C2 only, roots, payload shape (direct hook level)

def _arm(status='open', pnl=None, reason=None, exited_at=None):
    a = {'status': status, 'exit': None, 'exited_at': exited_at,
         'exit_reason': reason, 'pnl': pnl, 'data_gap': False,
         'post_fav': 0.0, 'post_adv': 0.0, 'stop': 99.0,
         'activated': False, 'extreme': 100.0, 'excursion': 0.0,
         'pending_stop': None, 'atr_entry': 2.0, 'offset': 1.0,
         'activation': 2.0}
    if status == 'closed':
        a['exit'] = 101.0
    return a


def _rec(rid='shadow:predictive-zones-2026-12-15-MES.c.0-1000',
         alias='MES.c.0', root='MES', direction='long', entry=100.0,
         stop=99.0, c2=None, module='control'):
    return {'id': rid, 'kind': 'predictive_zones_shadow',
            'symbol': alias, 'root': root, 'direction': direction,
            'side': direction, 'qty': 2, 'multiplier': 5, 'fee': 1.5,
            'entry_module': module, 'families': ['sweep'],
            'components': ['sweep'], 'confluence': 1,
            'entry': entry, 'stop_initial': stop,
            'entry_time': 1000, 'entered_at': 1000,
            'flatten_at': 999999, 'session_date': '2026-12-15',
            'status': 'open', 'closed_at': None,
            'arms': {'A': _arm(), 'C': _arm(), 'C2': c2 or _arm()},
            'discord': {'status': 'not_posted'}, 'created_at': 1000}


def _put_rec(db, rec):
    with db.tx() as c:
        db.put(c, rec['id'], rec)


def test_c2_excluded_record_queues_nothing(db, posts):
    cfg = _cfg(armed=True)
    rec = _rec(c2=_arm(status='excluded'))
    _put_rec(db, rec)
    with db.tx() as c:
        pz._maybe_queue_entry_send(db, c, cfg, rec, 1_700_000_000)
    assert _outbox(db) == {}
    assert 'live_send' not in rec
    assert _live_events(db) == []
    assert posts == []


def test_live_trade_roots_qty_and_trailer_payload():
    for alias, root, tick in (('MES.c.0', 'MES', 0.25),
                              ('MNQ.c.0', 'MNQ', 0.25),
                              ('MGC.v.0', 'MGC', 0.1)):
        rec = _rec(alias=alias, root=root)
        trade = pz._live_trade(rec)
        assert trade['symbol'] == root
        assert trade['qty'] == 2
        assert trade['target'] is None
        payload = traderspost.build_payload(None, trade)
        assert payload['ticker'] == root
        assert payload['quantity'] == 2
        assert payload['price'] == 100.0
        assert payload['stopLoss'] == {'type': 'stop',
                                        'stopPrice': 99.0}
        # Far trailer target: entry + 10R for the long.
        assert payload['takeProfit'] == {'limitPrice': 110.0}
        # No relative-bracket form: the modeled fill is not a quote.
        assert 'signalPrice' not in payload
        assert 'amount' not in payload['stopLoss']
    short = pz._live_trade(_rec(direction='short', stop=101.0))
    payload = traderspost.build_payload(None, short)
    assert payload['action'] == 'sell'
    assert payload['takeProfit'] == {'limitPrice': 90.0}


def test_dispatch_inert_when_disarmed(db, posts):
    cfg = _cfg(armed=False)
    rec = _rec()
    rec['live_send'] = {'status': 'queued', 'signal_id': 'entry:x'}
    _put_rec(db, rec)
    with db.tx() as c:
        db.put(c, pz.SEND_OUTBOX_PREFIX + 'entry:' + rec['id'],
               {'signal_id': 'entry:' + rec['id'], 'kind': 'entry',
                'status': 'queued', 'queued_at': 1,
                'record_id': rec['id'], 'root': 'MES',
                'trade': pz._live_trade(rec)})
    assert pz.dispatch_live_sends(cfg, db) == 0
    assert posts == []
    full_key = pz.SEND_OUTBOX_PREFIX + 'entry:' + rec['id']
    assert _outbox(db)[full_key]['status'] == 'queued'


# ---------------------------------------------------------------------------
# 4. The kill switch

def test_guard_math_trips_at_1500_from_high_water():
    st = {'cum_pnl': 0.0, 'hwm': 0.0, 'stopped': False,
          'closed_count': 0}
    assert pz._guard_apply(st, 1500.0) is False    # at HWM, no DD
    assert st['cum_pnl'] == 1500.0 and st['hwm'] == 1500.0
    assert pz._guard_apply(st, -1499.0) is False   # DD 1499 < 1500
    assert pz._guard_apply(st, -1.0) is True       # DD exactly 1500
    assert st['cum_pnl'] == 0.0
    st['stopped'] = True
    # Already stopped: accounting continues, no second trip.
    assert pz._guard_apply(st, -100.0) is False
    assert st['cum_pnl'] == -100.0


def _sent_rec(rid='shadow:predictive-zones-2026-12-15-MES.c.0-2000',
              c2_pnl=-10.0, reason='trail_stop'):
    rec = _rec(rid=rid, c2=_arm(status='closed', pnl=c2_pnl,
                                reason=reason,
                                exited_at=1_700_000_050))
    rec['status'] = 'closed'
    rec['live_send'] = {'status': 'sent',
                        'signal_id': 'entry:' + rid}
    return rec


def test_kill_switch_blocks_entries_but_exits_still_send(db, posts):
    cfg = _cfg(armed=True)
    with db.tx() as c:
        db.put(c, pz.LIVE_STATE_KEY,
               {'cum_pnl': 0.0, 'hwm': 800.0, 'stopped': True,
                'sent_count': 1, 'closed_count': 1,
                'stopped_at': 1_700_000_000})
    # A position sent before the trip still gets its exit queued.
    rec = _sent_rec()
    _put_rec(db, rec)
    with db.tx() as c:
        pz._note_c2_close(db, c, cfg, rec, 1_700_000_100)
    # The guard tracked the close at send size: -10 modeled x 1
    # (this book's shadow already models the 2-micro send size).
    with db.tx() as c:
        st = db.get(c, pz.LIVE_STATE_KEY)
    assert st['cum_pnl'] == -10.0 and st['stopped'] is True
    assert st['closed_count'] == 2
    rows = _outbox(db)
    assert len(rows) == 1
    assert list(rows.values())[0]['kind'] == 'close'
    # A fresh in-scope entry is refused and the refusal is recorded.
    new = _rec(rid='shadow:predictive-zones-2026-12-15-MES.c.0-3000')
    _put_rec(db, new)
    with db.tx() as c:
        pz._maybe_queue_entry_send(db, c, cfg, new, 1_700_000_200)
    assert len(_outbox(db)) == 1                    # still just the exit
    assert new['live_send']['status'] == 'skipped'
    assert new['live_send']['reason'] == 'kill_switch_tripped'
    skips = _events_of(db, 'live_send_entry_skipped')
    assert len(skips) == 1
    assert skips[0]['reason'] == 'kill_switch_tripped'
    # Dispatch: the exit transmits even though the switch is tripped.
    assert pz.dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    assert posts[0][1]['action'] == 'exit'
    assert posts[0][1]['ticker'] == 'MES'


def test_kill_switch_trips_on_close_and_alerts(db, posts):
    cfg = _cfg(armed=True)
    with db.tx() as c:
        db.put(c, pz.LIVE_STATE_KEY,
               {'cum_pnl': 2000.0, 'hwm': 3400.0, 'stopped': False,
                'sent_count': 3, 'closed_count': 3})
    rec = _sent_rec(c2_pnl=-100.0)
    _put_rec(db, rec)
    # Modeled -100 at send size: cum 1900, drawdown from the 3400
    # high-water mark = 1500 >= 1500.
    with db.tx() as c:
        pz._note_c2_close(db, c, cfg, rec, 1_700_000_100)
    with db.tx() as c:
        st = db.get(c, pz.LIVE_STATE_KEY)
        health = db.get(c, 'health:predictive_zones_live')
        alerts = c.execute(select(
            predictive_zones_push_outbox.c.payload)).scalars().all()
    assert st['stopped'] is True
    assert st['cum_pnl'] == 1900.0 and st['hwm'] == 3400.0
    assert health['name'] == 'predictive_zones_live'
    assert health['status'] == 'tripped'
    assert health['checked_at'] == 1_700_000_100
    ks = [a for a in alerts if a.get('type') == 'kill_switch']
    assert len(ks) == 1
    assert ks[0]['drawdown'] == 1500.0
    assert ks[0]['limit'] == 1500.0
    trips = _events_of(db, 'live_kill_switch_tripped')
    assert len(trips) == 1 and trips[0]['drawdown'] == 1500.0
    # The tripping close's own exit is still queued.
    assert {r['kind'] for r in _outbox(db).values()} == {'close'}


def test_exit_skipped_when_entry_never_sent(db, posts):
    cfg = _cfg(armed=True)
    # Hook level: a failed entry's close records the skip and
    # queues nothing.
    rec = _sent_rec()
    rec['live_send'] = {'status': 'failed',
                        'signal_id': 'entry:' + rec['id']}
    _put_rec(db, rec)
    with db.tx() as c:
        pz._note_c2_close(db, c, cfg, rec, 1_700_000_100)
    assert _outbox(db) == {}
    assert rec['live_send']['exit_status'] == 'skipped'
    skips = _events_of(db, 'live_send_exit_skipped')
    assert len(skips) == 1
    assert skips[0]['reason'] == 'entry_not_sent'
    # Dispatch level: a close row queued behind a failed entry is
    # finished as skipped without transmitting.
    rec2 = _sent_rec(
        rid='shadow:predictive-zones-2026-12-15-MES.c.0-4000')
    rec2['live_send'] = {'status': 'failed',
                         'signal_id': 'entry:' + rec2['id']}
    _put_rec(db, rec2)
    with db.tx() as c:
        db.put(c, pz.SEND_OUTBOX_PREFIX + 'close:' + rec2['id'],
               {'signal_id': 'close:' + rec2['id'], 'kind': 'close',
                'status': 'queued', 'queued_at': 1,
                'record_id': rec2['id'], 'root': 'MES',
                'reason': 'stop'})
    assert pz.dispatch_live_sends(cfg, db) == 1
    assert posts == []
    stored = _records(db)[rec2['id']]
    assert stored['live_send']['exit_status'] == 'skipped'
    assert len(_events_of(db, 'live_send_exit_skipped')) == 2


# ---------------------------------------------------------------------------
# 5. Same-pass ordering + the row/feed refresh

def test_same_pass_entry_dispatches_before_close(db, posts):
    cfg = _cfg(armed=True)
    rec = _rec()
    _put_rec(db, rec)
    now = 1_700_000_000
    with db.tx() as c:
        pz._maybe_queue_entry_send(db, c, cfg, rec, now)
    # The C2 arm closes inside the same scan pass (same stamp).
    rec['arms']['C2'] = _arm(status='closed', pnl=50.0,
                             reason='trail_stop', exited_at=now)
    rec['status'] = 'closed'
    _put_rec(db, rec)
    with db.tx() as c:
        pz._note_c2_close(db, c, cfg, rec, now)
    rows = _outbox(db)
    assert len(rows) == 2
    assert {r['queued_at'] for r in rows.values()} == {now}
    assert pz.dispatch_live_sends(cfg, db) == 2
    assert [b['action'] for _, b in posts] == ['buy', 'exit']
    stored = _records(db)[rec['id']]
    assert stored['live_send']['status'] == 'sent'
    assert stored['live_send']['exit_status'] == 'sent'


def test_refresh_live_block_folds_dispatch_outcome(db):
    cfg = _cfg(armed=True)
    rec = _rec()
    rec['live_send'] = {'status': 'sent', 'dispatched_at': 5}
    _put_rec(db, rec)
    feed_copy = _rec()
    feed_copy['live_send'] = {'status': 'queued'}
    with db.tx() as c:
        pz._refresh_live_block(db, c, cfg, feed_copy)
    assert feed_copy['live_send']['status'] == 'sent'
    # Never-armed book, record without a block: no read, no change.
    plain = _rec(rid='shadow:predictive-zones-2026-12-15-MES.c.0-9')
    with db.tx() as c:
        pz._refresh_live_block(db, c, _cfg(armed=False), plain)
    assert 'live_send' not in plain


# ---------------------------------------------------------------------------
# 6. The live-order Discord cards (2026-12-23): a dispatched C2
#    send — and ONLY a dispatched send — queues one loud card on
#    the book's push outbox, so a reader can tell an actual order
#    from a TRACKING measurement. Skips get no card; a card-queue
#    failure changes nothing about the send.

def _push_payloads(db):
    with db.tx() as c:
        return c.execute(select(
            predictive_zones_push_outbox.c.payload)).scalars().all()


def _live_cards(db, card_type):
    return [a for a in _push_payloads(db) if a.get('type') == card_type]


def test_live_entry_card_queued_on_successful_send(db, posts):
    cfg = _cfg(armed=True)
    rec = _rec()
    _put_rec(db, rec)
    with db.tx() as c:
        pz._maybe_queue_entry_send(db, c, cfg, rec, 1_700_000_000)
    assert pz.dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    # Exactly one card in the whole push outbox: the live entry.
    assert len(_push_payloads(db)) == 1
    cards = _live_cards(db, 'live_entry')
    assert len(cards) == 1
    card = cards[0]
    assert card['record_id'] == rec['id']
    assert card['arm'] == 'C2'
    assert card['ok'] is True
    msg = pz.ALERT_FORMATTERS['live_entry'](card)
    assert msg['username'] == 'Predictive Zones Live'
    assert 'REAL ORDER SENT' in msg['content']
    assert 'LONG MES' in msg['content']
    assert 'arm C2' in msg['content']
    assert '2 micros' in msg['content']
    assert '100.00' in msg['content']      # modeled entry
    assert '99.00' in msg['content']       # initial stop


def test_live_entry_card_on_failed_send(db, posts, monkeypatch):
    cfg = _cfg(armed=True)
    monkeypatch.setattr(traderspost, 'send_signal',
                        lambda *a, **k: (False, 'boom failure'))
    rec = _rec(rid='shadow:predictive-zones-2026-12-15-MNQ.c.0-1000',
               alias='MNQ.c.0', root='MNQ', direction='short',
               stop=101.0)
    _put_rec(db, rec)
    with db.tx() as c:
        pz._maybe_queue_entry_send(db, c, cfg, rec, 1_700_000_000)
    assert pz.dispatch_live_sends(cfg, db) == 1
    stored = _records(db)[rec['id']]
    assert stored['live_send']['status'] == 'failed'
    cards = _live_cards(db, 'live_entry')
    assert len(cards) == 1
    assert cards[0]['ok'] is False
    content = pz.ALERT_FORMATTERS['live_entry'](cards[0])['content']
    assert 'REAL ORDER FAILED' in content
    assert 'Failure: boom failure' in content
    assert 'SHORT MNQ' in content
    # A failed send must never read as a placed order.
    assert 'nothing was placed' in content


def test_live_exit_card_queued_on_successful_close(db, posts):
    cfg = _cfg(armed=True)
    rec = _sent_rec(c2_pnl=-10.0, reason='trail_stop')
    _put_rec(db, rec)
    with db.tx() as c:
        pz._note_c2_close(db, c, cfg, rec, 1_700_000_100)
    assert pz.dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    assert posts[0][1]['action'] == 'exit'
    # Exactly one card: the live exit (no kill-switch trip here).
    assert len(_push_payloads(db)) == 1
    cards = _live_cards(db, 'live_exit')
    assert len(cards) == 1
    card = cards[0]
    assert card['record_id'] == rec['id']
    assert card['ok'] is True
    assert card['reason'] == 'trail_stop'  # the row's raw reason
    msg = pz.ALERT_FORMATTERS['live_exit'](card)
    assert msg['username'] == 'Predictive Zones Live'
    assert 'REAL ORDER SENT' in msg['content']
    assert 'MES · arm C2 · reason: ATR trail stop' in msg['content']
    assert '101.00' in msg['content']      # modeled exit
    # Modeled P&L at send size: the book already models 2 micros.
    assert '-$10.00' in msg['content']


def test_live_exit_card_on_failed_close(db, posts, monkeypatch):
    cfg = _cfg(armed=True)
    monkeypatch.setattr(traderspost, 'send_close_signal',
                        lambda *a, **k: (False, 'close boom'))
    rec = _sent_rec(c2_pnl=-10.0, reason='trail_stop')
    _put_rec(db, rec)
    with db.tx() as c:
        pz._note_c2_close(db, c, cfg, rec, 1_700_000_100)
    assert pz.dispatch_live_sends(cfg, db) == 1
    stored = _records(db)[rec['id']]
    assert stored['live_send']['exit_status'] == 'failed'
    cards = _live_cards(db, 'live_exit')
    assert len(cards) == 1
    assert cards[0]['ok'] is False
    content = pz.ALERT_FORMATTERS['live_exit'](cards[0])['content']
    assert 'REAL ORDER FAILED' in content
    assert 'Failure: close boom' in content
    # A failed exit warns the position may still be open.
    assert 'may still be open at the broker' in content


def test_no_live_card_when_exit_skipped(db, posts):
    cfg = _cfg(armed=True)
    rec = _sent_rec(
        rid='shadow:predictive-zones-2026-12-15-MES.c.0-5000')
    rec['live_send'] = {'status': 'failed',
                        'signal_id': 'entry:' + rec['id']}
    _put_rec(db, rec)
    with db.tx() as c:
        db.put(c, pz.SEND_OUTBOX_PREFIX + 'close:' + rec['id'],
               {'signal_id': 'close:' + rec['id'], 'kind': 'close',
                'status': 'queued', 'queued_at': 1,
                'record_id': rec['id'], 'root': 'MES',
                'reason': 'stop'})
    assert pz.dispatch_live_sends(cfg, db) == 1
    assert posts == []
    # The skip is recorded in the event stream but sends nothing —
    # and queues NO live-order card of either kind.
    assert len(_events_of(db, 'live_send_exit_skipped')) == 1
    assert _push_payloads(db) == []


def test_live_card_queue_failure_leaves_dispatch_unchanged(
        db, posts, monkeypatch):
    cfg = _cfg(armed=True)

    def boom(c, db_, payload):
        raise RuntimeError('outbox unavailable')

    monkeypatch.setattr(pz, '_queue_alert_row', boom)
    rec = _rec()
    _put_rec(db, rec)
    with db.tx() as c:
        pz._maybe_queue_entry_send(db, c, cfg, rec, 1_700_000_000)
    assert pz.dispatch_live_sends(cfg, db) == 1
    # The send itself went out and was recorded exactly as before.
    assert len(posts) == 1
    stored = _records(db)[rec['id']]
    assert stored['live_send']['status'] == 'sent'
    rows = _outbox(db)
    assert len(rows) == 1
    row = list(rows.values())[0]
    assert row['status'] == 'done' and row['ok'] is True
    assert len(_events_of(db, 'live_send_entry')) == 1
    # And no card landed (the queue was down) — silently.
    assert _push_payloads(db) == []
