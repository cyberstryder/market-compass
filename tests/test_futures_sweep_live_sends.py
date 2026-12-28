"""Futures Sweep LIVE sends (2026-12-16, Josh's explicit override
of the never-live verdict gate for this book only):
files/futures-sweep-live-send-override-2026-12-16.md.

Pins:
1. Flag OFF (the shipped default): zero sends, zero outbox rows,
   zero episode stamps, zero live-send events — the shadow book is
   byte-identical to the pre-override build, and dispatch is inert.
2. Flag ON: sends fire ONLY for the unlimited configuration on
   MES/MNQ/MYM — never for as_written, never for mgc_extended,
   never for another root — at 2 micros, in the established
   TradersPost payload shape (root ticker, market entry, absolute
   stop/target bracket, exit + cancel close), even though BOTH
   master-gate flags (TRADERSPOST_ENABLED / TRADERSPOST_SENDS_
   ENABLED) are off: FUTURES_SWEEP_SENDS_ENABLED is an independent
   gate.
3. The root -> TradersPost ticker mapping the send path uses (the
   root form TradersPost/Tradovate resolves to the current
   front-month contract).
4. The $1,500 kill switch: trips on drawdown from the high-water
   mark, blocks new entries (recorded as skips), and still sends
   exits for already-open sent positions.
5. Every send / skipped send is recorded in the book's event
   stream (kind futures_sweep, live_send marker) and stamped on
   the episode record.
"""
import json
import urllib.request
from pathlib import Path

import pytest
from sqlalchemy import select

import compass.app  # noqa: F401  (registers every table in store meta)
from compass import futures_sweep as fs
from compass import traderspost
from compass.config import Config
from compass.futures_sweep import (LIVE_STATE_KEY, SEND_OUTBOX_PREFIX,
                                   bucket_start_ts, dispatch_live_sends,
                                   episodes, scan)
from compass.store import Store, events, futures_sweep_push_outbox

FIXTURE = json.loads((Path(__file__).parent / 'fixtures'
                      / 'futures_sweep_parity.json').read_text())
HOOK = 'https://example.invalid/hook'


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
    store = Store('sqlite:///' + str(tmp_path / 'futures_sweep_live.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def _cfg(armed=False):
    c = Config(local=True, stocks=('AMD',), watchlist=(),
               sector_etfs=(), swing_ideas=False,
               morning_enabled=False, discovery=False)
    # Both master-gate flags OFF: the book's own flag is the gate.
    c.traderspost_enabled = False
    c.traderspost_sends_enabled = False
    c.traderspost_webhook_url = HOOK
    c.traderspost_webhook_url_2 = ''
    c.futures_sweep_sends_enabled = armed
    return c


def _seed_window_mes(db):
    rows = [[bucket_start_ts(b['date'], b['minute']), b['o'], b['h'],
             b['l'], b['c'], 1000.0] for b in FIXTURE['bars']]
    with db.tx() as c:
        db.put(c, 'bar_window:MES.c.0', rows)


def _run_fixture_lifecycle(db, cfg):
    t0 = bucket_start_ts(FIXTURE['dates'][0], 540)   # 09:00 ET, day one
    with db.tx() as c:
        scan(db, c, cfg, t0)
    _seed_window_mes(db)
    t1 = bucket_start_ts(FIXTURE['dates'][-1], 780)  # 13:00 ET, last day
    with db.tx() as c:
        return scan(db, c, cfg, t1)


def _episodes(db):
    with db.tx() as c:
        return c.execute(select(episodes.c.payload)).scalars().all()


def _outbox(db):
    with db.tx() as c:
        return db.prefix(c, SEND_OUTBOX_PREFIX)


def _live_events(db):
    with db.tx() as c:
        rows = c.execute(select(events.c.payload).where(
            events.c.kind == 'futures_sweep')).scalars().all()
    return [p for p in rows if isinstance(p, dict) and p.get('live_send')]


def _events_of(db, kind):
    return [p for p in _live_events(db) if p.get('event') == kind]


# ---------------------------------------------------------------------------
# 1. Flag OFF: nothing happens anywhere

def test_flag_off_zero_sends_zero_trace(db, posts):
    cfg = _cfg(armed=False)
    assert fs.sends_armed(cfg) is False
    summary = _run_fixture_lifecycle(db, cfg)
    assert summary['entries_unlimited'] == len(FIXTURE['unlimited'])
    assert _outbox(db) == {}
    assert all('live_send' not in p for p in _episodes(db))
    assert _live_events(db) == []
    assert dispatch_live_sends(cfg, db) == 0
    assert posts == []


def test_flag_default_off_on_plain_config(db):
    """The Config field itself defaults OFF (env unset)."""
    c = Config(local=True, stocks=('AMD',), watchlist=(),
               sector_etfs=(), swing_ideas=False,
               morning_enabled=False, discovery=False)
    assert c.futures_sweep_sends_enabled is False
    assert fs.sends_armed(c) is False
    assert fs.sends_armed(object()) is False


# ---------------------------------------------------------------------------
# 2. Flag ON: the full lifecycle sends, in scope only

def test_flag_on_sends_unlimited_mes_lifecycle(db, posts):
    cfg = _cfg(armed=True)
    assert cfg.traderspost_sends_enabled is False  # independence pin
    _run_fixture_lifecycle(db, cfg)
    n_un = len(FIXTURE['unlimited'])

    queued = _outbox(db)
    assert len(queued) == 2 * n_un
    assert all(r['status'] == 'queued' for r in queued.values())

    eps = {p['id']: p for p in _episodes(db)}
    un_ids = {p['id'] for p in eps.values()
              if p['config'] == 'unlimited'}
    assert len(un_ids) == n_un
    # Queue scope: unlimited episodes only — the as-written book
    # (same bars, same root) queued nothing.
    assert {r['episode_id'] for r in queued.values()} == un_ids
    for p in eps.values():
        if p['config'] == 'as_written':
            assert 'live_send' not in p
        else:
            assert p['live_send']['status'] == 'queued'

    assert dispatch_live_sends(cfg, db) == 2 * n_un
    entries = [body for _, body in posts if body.get('action')
               in ('buy', 'sell')]
    exits = [body for _, body in posts if body.get('action') == 'exit']
    assert len(entries) == n_un
    assert len(exits) == n_un
    assert all(url == HOOK for url, _ in posts)

    by_id = {}
    for body in entries:
        by_id.setdefault(body['extras']['signal_id'], body)
    for eid in un_ids:
        p = eps[eid]
        sig = p['signal']
        body = by_id['entry:' + eid]
        assert body['ticker'] == 'MES'
        assert body['quantity'] == 2
        assert body['orderType'] == 'market'
        assert body['timeInForce'] == 'day'
        assert body['strategy'] == 'futures-sweep'
        # The established absolute bracket, at the frozen levels.
        assert body['stopLoss'] == {'type': 'stop',
                                    'stopPrice': sig['stop']}
        assert body['takeProfit'] == {'limitPrice': sig['target']}
        assert body['action'] == ('buy' if p['side'] == 'long'
                                  else 'sell')
    exit_ids = {b['extras']['signal_id'] for b in exits}
    assert exit_ids == {'close:' + eid for eid in un_ids}
    for body in exits:
        assert body['ticker'] == 'MES'
        assert body['cancel'] is True

    eps = {p['id']: p for p in _episodes(db)}
    for eid in un_ids:
        live = eps[eid]['live_send']
        assert live['status'] == 'sent'
        assert live['exit_status'] == 'sent'
    assert len(_events_of(db, 'live_send_entry')) == n_un
    assert all(p['ok'] for p in _events_of(db, 'live_send_entry'))
    assert len(_events_of(db, 'live_send_exit')) == n_un
    with db.tx() as c:
        st = db.get(c, LIVE_STATE_KEY)
    assert st['sent_count'] == n_un
    assert st['closed_count'] == n_un
    assert st['stopped'] is False


# ---------------------------------------------------------------------------
# 3. Scope filter + symbol mapping (direct hook level)

def _episode(eid, root, config, side='long'):
    if side == 'long':
        sig = {'date': '2026-12-15', 'entry_close': 100.0,
               'entry_fill': 100.25, 'stop': 99.0, 'target': 101.5,
               'tick': 0.25, 'tickval': 1.25}
    else:
        sig = {'date': '2026-12-15', 'entry_close': 100.0,
               'entry_fill': 99.75, 'stop': 101.0, 'target': 98.5,
               'tick': 0.25, 'tickval': 1.25}
    return {'id': eid, 'symbol': root, 'config': config,
            'side': side, 'status': 'open', 'signal': sig,
            'result': None, 'pnl': None}


def _insert(db, p):
    with db.tx() as c:
        c.execute(db.insert(episodes).values(
            id=p['id'], underlying=p['symbol'],
            status=p.get('status', 'open'), created=1, updated=1,
            payload=p))


def test_scope_filter_roots_and_configs(db, posts):
    cfg = _cfg(armed=True)
    cases = [_episode('e-mgc', 'MGC', 'unlimited'),       # wrong root
             _episode('e-mcl', 'MCL', 'unlimited'),       # wrong root
             _episode('e-aw', 'MES', 'as_written'),       # wrong config
             _episode('e-ext', 'MGC', 'mgc_extended'),    # wrong config
             _episode('e-mnq', 'MNQ', 'unlimited'),       # in scope
             _episode('e-mym', 'MYM', 'unlimited', side='short')]
    for p in cases:
        _insert(db, p)
    with db.tx() as c:
        for p in cases:
            fs._maybe_queue_entry_send(db, c, cfg, p, 1_700_000_000)
    rows = _outbox(db)
    assert {r['episode_id'] for r in rows.values()} == {'e-mnq', 'e-mym'}
    assert dispatch_live_sends(cfg, db) == 2
    tickers = sorted(b['ticker'] for _, b in posts)
    assert tickers == ['MNQ', 'MYM']
    short = [b for _, b in posts if b['ticker'] == 'MYM'][0]
    assert short['action'] == 'sell'
    assert short['stopLoss'] == {'type': 'stop', 'stopPrice': 101.0}
    assert short['takeProfit'] == {'limitPrice': 98.5}


def test_root_ticker_mapping_is_front_month_form():
    """The established TradersPost mapping sends the ROOT ticker —
    the form TradersPost/Tradovate resolves to the current
    front-month contract (the same mapping the survivors/ICT sends
    have always used)."""
    for root in ('MES', 'MNQ', 'MYM'):
        assert traderspost.map_symbol(root) == root
        assert traderspost.map_symbol(root + '.c.0') == root
    trade = fs._live_trade(_episode('e1', 'MES', 'unlimited'))
    payload = traderspost.build_payload(None, trade)
    assert payload['ticker'] == 'MES'
    assert payload['quantity'] == 2
    assert payload['price'] == 100.0          # the signal close
    assert payload['stopLoss'] == {'type': 'stop', 'stopPrice': 99.0}
    assert payload['takeProfit'] == {'limitPrice': 101.5}
    # No relative-bracket form: the modeled fill is not a quote.
    assert 'signalPrice' not in payload
    assert 'amount' not in payload['stopLoss']


# ---------------------------------------------------------------------------
# 4. The kill switch

def test_guard_math_trips_at_1500_from_high_water():
    st = {'cum_pnl': 0.0, 'hwm': 0.0, 'stopped': False,
          'closed_count': 0}
    assert fs._guard_apply(st, 1500.0) is False    # at HWM, no DD
    assert st['cum_pnl'] == 1500.0 and st['hwm'] == 1500.0
    assert fs._guard_apply(st, -1499.0) is False   # DD 1499 < 1500
    assert fs._guard_apply(st, -1.0) is True       # DD exactly 1500
    assert st['cum_pnl'] == 0.0
    st['stopped'] = True
    # Already stopped: accounting continues, no second trip.
    assert fs._guard_apply(st, -100.0) is False
    assert st['cum_pnl'] == -100.0


def _sent_episode(eid='ep-open-1'):
    p = _episode(eid, 'MES', 'unlimited')
    p['live_send'] = {'status': 'sent', 'signal_id': 'entry:' + eid}
    return p


def _close_it(db, cfg, p, net, now=1_700_000_100):
    p['status'] = 'closed'
    p['result'] = {'net': net, 'stress_net': net, 'reason': 'flatten',
                   'entry_fill': 100.25, 'exit_fill': 100.0,
                   'exit_date': '2026-12-15', 'exit_minute': 690}
    bar = {'start_ts': 123, 'minute': 690}
    ev = {'type': 'close', 'reason': 'flatten', 'net': net}
    with db.tx() as c:
        fs._note_live_close(db, c, cfg, p, ev, bar, now)


def test_kill_switch_blocks_entries_but_exits_still_send(db, posts):
    cfg = _cfg(armed=True)
    with db.tx() as c:
        db.put(c, LIVE_STATE_KEY,
               {'cum_pnl': 0.0, 'hwm': 800.0, 'stopped': True,
                'sent_count': 1, 'closed_count': 1,
                'stopped_at': 1_700_000_000})
    # A position sent before the trip still gets its exit queued.
    p = _sent_episode()
    _insert(db, p)
    _close_it(db, cfg, p, -10.0)
    # The guard tracked the close at send size: -10 modeled x 2.
    with db.tx() as c:
        st = db.get(c, LIVE_STATE_KEY)
    assert st['cum_pnl'] == -20.0 and st['stopped'] is True
    rows = _outbox(db)
    assert len(rows) == 1
    assert list(rows.values())[0]['kind'] == 'close'
    # A fresh in-scope entry is refused and the refusal is recorded.
    new = _episode('ep-new-1', 'MES', 'unlimited')
    _insert(db, new)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, new, 1_700_000_200)
    assert len(_outbox(db)) == 1                    # still just the exit
    assert new['live_send']['status'] == 'skipped'
    assert new['live_send']['reason'] == 'kill_switch_tripped'
    skips = _events_of(db, 'live_send_entry_skipped')
    assert len(skips) == 1
    assert skips[0]['reason'] == 'kill_switch_tripped'
    # Dispatch: the exit transmits even though the switch is tripped.
    assert dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    assert posts[0][1]['action'] == 'exit'
    assert posts[0][1]['ticker'] == 'MES'


def test_kill_switch_trips_on_close_and_alerts(db, posts):
    cfg = _cfg(armed=True)
    with db.tx() as c:
        db.put(c, LIVE_STATE_KEY,
               {'cum_pnl': 2000.0, 'hwm': 3400.0, 'stopped': False,
                'sent_count': 3, 'closed_count': 3})
    p = _sent_episode()
    _insert(db, p)
    # Modeled -60 at send size 2 = -120 applied: cum 1880,
    # drawdown from the 3400 high-water mark = 1520 >= 1500.
    _close_it(db, cfg, p, -60.0)
    with db.tx() as c:
        st = db.get(c, LIVE_STATE_KEY)
        health = db.get(c, 'health:futures_sweep_live')
        alerts = c.execute(select(
            futures_sweep_push_outbox.c.payload)).scalars().all()
    assert st['stopped'] is True
    assert st['cum_pnl'] == 1880.0 and st['hwm'] == 3400.0
    assert health['status'] == 'tripped'
    ks = [a for a in alerts if a.get('type') == 'kill_switch']
    assert len(ks) == 1
    assert ks[0]['drawdown'] == 1520.0
    assert ks[0]['limit'] == 1500.0
    trips = _events_of(db, 'live_kill_switch_tripped')
    assert len(trips) == 1 and trips[0]['drawdown'] == 1520.0
    # The tripping close's own exit is still queued.
    assert {r['kind'] for r in _outbox(db).values()} == {'close'}


def test_exit_skipped_when_entry_never_sent(db, posts):
    cfg = _cfg(armed=True)
    p = _episode('ep-failed-1', 'MES', 'unlimited')
    p['live_send'] = {'status': 'failed',
                      'signal_id': 'entry:ep-failed-1'}
    _insert(db, p)
    # Entry queued, then failed at dispatch; a close row is waiting.
    with db.tx() as c:
        db.put(c, SEND_OUTBOX_PREFIX + 'close:ep-failed-1',
               {'signal_id': 'close:ep-failed-1', 'kind': 'close',
                'status': 'queued', 'queued_at': 1,
                'episode_id': 'ep-failed-1', 'root': 'MES',
                'reason': 'stop'})
    assert dispatch_live_sends(cfg, db) == 1
    assert posts == []
    eps = {e['id']: e for e in _episodes(db)}
    assert eps['ep-failed-1']['live_send']['exit_status'] == 'skipped'
    skips = _events_of(db, 'live_send_exit_skipped')
    assert len(skips) == 1
    assert skips[0]['reason'] == 'entry_not_sent'


# ---------------------------------------------------------------------------
# 5. The traderspost gate parameter itself

def _trade():
    return {'id': 'test-ep-1', 'detector': 'futures-sweep',
            'symbol': 'MES', 'side': 'long', 'signal_price': 100.0,
            'entry': 100.25, 'stop': 99.0, 'target': 101.5,
            'qty': 1, 'is_first_leg': True, 'tick': 0.25}


def test_gate_param_preserves_master_gate_default(db, posts):
    cfg = _cfg(armed=True)   # master flags OFF on this cfg
    ok, msg = traderspost.send_signal(cfg, db, _trade())
    assert ok is False and 'gated OFF' in msg
    ok, msg = traderspost.send_signal(cfg, db, _trade(), gate=False)
    assert ok is False and 'gated OFF' in msg
    ok, msg = traderspost.send_close_signal(cfg, db, 'MES', ref='r0')
    assert ok is False and 'gated OFF' in msg
    assert posts == []


def test_gate_param_book_gate_sends(db, posts):
    cfg = _cfg(armed=True)
    ok, msg = traderspost.send_signal(cfg, db, _trade(), gate=True)
    assert ok is True, msg
    ok, msg = traderspost.send_close_signal(
        cfg, db, 'MES', ref='test-ep-1', gate=True)
    assert ok is True, msg
    assert [b['action'] for _, b in posts] == ['buy', 'exit']
    # Send-once still applies under the book gate.
    ok, msg = traderspost.send_signal(cfg, db, _trade(), gate=True)
    assert ok is True and 'Duplicate suppressed' in msg
    assert len(posts) == 2


# ---------------------------------------------------------------------------
# 6. The live-order Discord cards (2026-12-23): a dispatched send —
#    and ONLY a dispatched send — queues one loud card on the push
#    outbox, so a reader can tell an actual order from a shadow
#    measurement. Skips get no card; a card-queue failure changes
#    nothing about the send.

def _push_payloads(db):
    with db.tx() as c:
        return c.execute(select(
            futures_sweep_push_outbox.c.payload)).scalars().all()


def _live_cards(db, card_type):
    return [a for a in _push_payloads(db) if a.get('type') == card_type]


def test_live_entry_card_queued_on_successful_send(db, posts):
    cfg = _cfg(armed=True)
    p = _episode('ep-card-1', 'MES', 'unlimited')
    _insert(db, p)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, p, 1_700_000_000)
    assert dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    # Exactly one card in the whole push outbox: the live entry.
    assert len(_push_payloads(db)) == 1
    cards = _live_cards(db, 'live_entry')
    assert len(cards) == 1
    card = cards[0]
    assert card['episode_id'] == 'ep-card-1'
    assert card['ok'] is True
    msg = fs.FORMATTERS['live_entry'](card)
    assert msg['username'] == 'Futures Sweep Live'
    assert 'LIVE ORDER SENT' in msg['content']
    assert 'LONG MES' in msg['content']
    assert '2 micros' in msg['content']
    assert '100.25' in msg['content']      # modeled entry fill
    assert '99.00' in msg['content']       # stop
    assert '101.50' in msg['content']      # target


def test_live_entry_card_on_failed_send(db, posts, monkeypatch):
    cfg = _cfg(armed=True)
    monkeypatch.setattr(traderspost, 'send_signal',
                        lambda *a, **k: (False, 'boom failure'))
    p = _episode('ep-card-2', 'MNQ', 'unlimited', side='short')
    _insert(db, p)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, p, 1_700_000_000)
    assert dispatch_live_sends(cfg, db) == 1
    eps = {e['id']: e for e in _episodes(db)}
    assert eps['ep-card-2']['live_send']['status'] == 'failed'
    cards = _live_cards(db, 'live_entry')
    assert len(cards) == 1
    assert cards[0]['ok'] is False
    content = fs.FORMATTERS['live_entry'](cards[0])['content']
    assert 'LIVE ORDER FAILED' in content
    assert 'Failure: boom failure' in content
    assert 'SHORT MNQ' in content


def test_live_exit_card_queued_on_successful_close(db, posts):
    cfg = _cfg(armed=True)
    p = _sent_episode('ep-card-3')
    _insert(db, p)
    _close_it(db, cfg, p, -10.0)           # reason 'flatten'
    assert dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    cards = _live_cards(db, 'live_exit')
    assert len(cards) == 1
    card = cards[0]
    assert card['episode_id'] == 'ep-card-3'
    assert card['ok'] is True
    assert card['reason'] == 'flatten'     # the row's raw reason
    msg = fs.FORMATTERS['live_exit'](card)
    assert msg['username'] == 'Futures Sweep Live'
    assert 'LIVE ORDER SENT' in msg['content']
    assert 'MES · reason: cutoff' in msg['content']
    assert '100.00' in msg['content']      # modeled exit fill
    # Modeled P&L at send size: -10 modeled x 2 micros.
    assert '-$20.00' in msg['content']


def test_no_live_card_when_exit_skipped(db, posts):
    cfg = _cfg(armed=True)
    p = _episode('ep-card-4', 'MES', 'unlimited')
    p['live_send'] = {'status': 'failed',
                      'signal_id': 'entry:ep-card-4'}
    _insert(db, p)
    with db.tx() as c:
        db.put(c, SEND_OUTBOX_PREFIX + 'close:ep-card-4',
               {'signal_id': 'close:ep-card-4', 'kind': 'close',
                'status': 'queued', 'queued_at': 1,
                'episode_id': 'ep-card-4', 'root': 'MES',
                'reason': 'stop'})
    assert dispatch_live_sends(cfg, db) == 1
    assert posts == []
    # The skip is recorded in the event stream but sends nothing —
    # and queues NO live-order card of either kind.
    assert len(_events_of(db, 'live_send_exit_skipped')) == 1
    assert _live_cards(db, 'live_entry') == []
    assert _live_cards(db, 'live_exit') == []


def test_live_card_queue_failure_leaves_dispatch_unchanged(
        db, posts, monkeypatch):
    cfg = _cfg(armed=True)

    def boom(db_, cfg_, payload):
        raise RuntimeError('outbox unavailable')

    monkeypatch.setattr(fs, 'queue_alert', boom)
    p = _episode('ep-card-5', 'MES', 'unlimited')
    _insert(db, p)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, p, 1_700_000_000)
    assert dispatch_live_sends(cfg, db) == 1
    # The send itself went out and was recorded exactly as before.
    assert len(posts) == 1
    eps = {e['id']: e for e in _episodes(db)}
    assert eps['ep-card-5']['live_send']['status'] == 'sent'
    rows = _outbox(db)
    assert len(rows) == 1
    row = list(rows.values())[0]
    assert row['status'] == 'done' and row['ok'] is True
    assert len(_events_of(db, 'live_send_entry')) == 1
    # And no card landed (the queue was down) — silently.
    assert _push_payloads(db) == []


def test_kill_switch_reset_rearms_with_fresh_baseline(db, posts):
    """Josh's 2026-12-28 re-arm: a FUTURES_SWEEP_KS_RESET_AT marker
    newer than the recorded one zeroes the guard baseline, clears
    the latched stop, and lets the next in-scope entry queue. The
    same marker never re-zeroes a book that has traded since."""
    cfg = _cfg(armed=True)
    cfg.futures_sweep_ks_reset_at = 1_700_000_500.0
    with db.tx() as c:
        db.put(c, LIVE_STATE_KEY,
               {'cum_pnl': -1087.78, 'hwm': 454.02, 'stopped': True,
                'sent_count': 9, 'closed_count': 9,
                'stopped_at': 1_700_000_000,
                'stop_reason': 'drawdown_from_high_water >= $1500'})
    new = _episode('ep-reset-1', 'MES', 'unlimited')
    _insert(db, new)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, new, 1_700_000_600)
    with db.tx() as c:
        st = db.get(c, LIVE_STATE_KEY)
        health = db.get(c, 'health:futures_sweep_live')
    assert st['stopped'] is False
    assert st['cum_pnl'] == 0.0 and st['hwm'] == 0.0
    assert st['ks_reset_applied'] == 1_700_000_500.0
    assert st['sent_count'] == 9 and st['closed_count'] == 9
    assert health['status'] == 'ok'
    assert new['live_send']['status'] == 'queued'
    # Same marker: a later close accrues onto the fresh baseline
    # and is NOT wiped back to zero.
    p = _sent_episode('ep-reset-2')
    _insert(db, p)
    _close_it(db, cfg, p, 25.0, now=1_700_000_700)
    with db.tx() as c:
        st = db.get(c, LIVE_STATE_KEY)
    assert st['cum_pnl'] == 50.0 and st['stopped'] is False


def test_kill_switch_reset_marker_unset_or_stale_is_inert(db, posts):
    """No marker (default cfg) or a marker older than the applied
    one leaves a tripped guard exactly as it was."""
    cfg = _cfg(armed=True)
    assert cfg.futures_sweep_ks_reset_at == 0.0
    with db.tx() as c:
        db.put(c, LIVE_STATE_KEY,
               {'cum_pnl': -1087.78, 'hwm': 454.02, 'stopped': True,
                'sent_count': 9, 'closed_count': 9,
                'ks_reset_applied': 1_700_000_500.0})
    new = _episode('ep-reset-3', 'MES', 'unlimited')
    _insert(db, new)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, new, 1_700_000_600)
    assert new['live_send']['status'] == 'skipped'
    assert new['live_send']['reason'] == 'kill_switch_tripped'
    cfg.futures_sweep_ks_reset_at = 1_700_000_400.0   # stale marker
    new2 = _episode('ep-reset-4', 'MES', 'unlimited')
    _insert(db, new2)
    with db.tx() as c:
        fs._maybe_queue_entry_send(db, c, cfg, new2, 1_700_000_700)
    assert new2['live_send']['status'] == 'skipped'
    with db.tx() as c:
        st = db.get(c, LIVE_STATE_KEY)
    assert st['cum_pnl'] == -1087.78 and st['stopped'] is True
