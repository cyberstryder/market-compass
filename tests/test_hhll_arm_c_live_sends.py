"""HH/LL Arm C LIVE sends (Stage 2, Override 3, 2026-12-29):
files/hhll-arm-c-live-spec-2026-12-29.md INCLUDING both addenda
(fenced start scope; guard/cap WAIVED by Josh — no guard, no cap,
no trip, no reset marker is built, and the live_send_state row is
reporting only).

Pins:
1. The TradersPost limit-order payload branch (exact dict shape)
   and byte-identical payloads for existing (market) callers.
2. The webhook-URL override: Arm C posts ONLY to its dedicated
   URL (a clearly fake placeholder on a non-routable host here);
   existing callers without the override use the shared URL.
3. The entry lifecycle with a fake transport: arm -> hold (no
   resend) -> replace on a >= 1-tick move (cancel, then fresh
   limit) -> void-cancel -> fill (no engine stop/target sends) ->
   invalidation exit -> flatten exit+cancel -> modeled stop close
   whose cleanup exit is rejected, recorded as an AUDIT event.
4. Flag OFF: would-be dispatches recorded as dry-run events/rows,
   zero transport calls, zero LIVE cards, dispatch inert.
5. Fence assertions: no MES/MNQ entry dispatch with a bar time in
   [08:25, 10:35) CT.
6. Cancel payload shape and quantity-scoped exits (quantity 1).

ISOLATION: every send in this file goes through a fake urlopen
transport; payloads never carry test URLs that could resolve —
the placeholder is on the non-routable .invalid TLD. The live
webhook env var is never set here, and no test restores a live
posting path with a real URL.
"""
import datetime as dt
import json
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

import compass.app  # noqa: F401  (registers every table in store meta)
from compass import hhll_arm_c_live as live
from compass import traderspost
from compass.config import Config
from compass.day_digest import assemble
from compass.store import Store, events, hhll_arm_c_push_outbox

CT = ZoneInfo("America/Chicago")
# Clearly fake placeholder on a non-routable host (.invalid TLD).
ARM_C_HOOK = 'https://example.invalid/arm-c-hook'
SHARED_HOOK = 'https://example.invalid/shared-hook'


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
    """Fake transport: capture urlopen calls as (url, payload)."""
    class Calls(list):
        pass

    calls = Calls()
    state = {'fail': False}

    def fake_urlopen(req, timeout=0):
        calls.append((req.full_url, json.loads(req.data)))
        if state['fail']:
            # A TradersPost rejection: HTTP 200 with an error body
            # (the bridge's _response_error path), e.g. a cleanup
            # exit for a position the bracket already closed.
            return Resp(b'{"success": false, "message": '
                        b'"nothing to exit"}')
        return Resp()

    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    calls.state = state
    return calls


@pytest.fixture
def db(tmp_path):
    store = Store('sqlite:///' + str(tmp_path / 'hhll_arm_c_live.db'))
    store.initialize()
    yield store
    store.engine.dispose()


def _cfg(armed=False, url=ARM_C_HOOK):
    c = Config(local=True, stocks=('AMD',), watchlist=(),
               sector_etfs=(), swing_ideas=False,
               morning_enabled=False, discovery=False)
    c.traderspost_enabled = False
    c.traderspost_sends_enabled = False
    c.traderspost_webhook_url = SHARED_HOOK
    c.traderspost_webhook_url_2 = ''
    c.hhll_arm_c_sends_enabled = armed
    c.traderspost_hhll_arm_c_webhook_url = url
    return c


def _ts(day, hh, mm):
    return dt.datetime(2026, 12, day, hh, mm, tzinfo=CT).timestamp()


def _armed_ev(root='MGC', bar_ts=None, entry=100.0, stop=99.0,
              target=102.0, side=1):
    return {'type': 'pending_armed', 'root': root,
            'tdate': '2026-12-15', 'bar': 10,
            'bar_ts': bar_ts if bar_ts is not None else _ts(15, 12, 0),
            'side': side, 'entry': entry, 'stop': stop,
            'target': target, 'origin': 98.0, 'origin_idx': 3}


def _changed_ev(**kw):
    ev = _armed_ev(**kw)
    ev['type'] = 'pending_changed'
    return ev


def _feed(db, cfg, evs, now=1_700_000_000):
    with db.tx() as c:
        return live.handle_events(db, c, cfg, evs, now)


def _outbox(db):
    with db.tx() as c:
        return db.prefix(c, live.SEND_OUTBOX_PREFIX)


def _audit_events(db, kind=None):
    with db.tx() as c:
        rows = c.execute(select(events.c.payload).where(
            events.c.kind == 'hhll_arm_c')).scalars().all()
    out = [p for p in rows if isinstance(p, dict) and p.get('live_send')]
    if kind:
        out = [p for p in out if p.get('event') == kind]
    return out


def _cards(db):
    with db.tx() as c:
        return c.execute(select(
            hhll_arm_c_push_outbox.c.payload)).scalars().all()


def _reporting(db):
    with db.tx() as c:
        return db.get(c, live.LIVE_STATE_KEY)


def _layer(db):
    with db.tx() as c:
        return db.get(c, live.SEND_LAYER_KEY)


def _cancel_rows(db):
    return [r for r in _outbox(db).values() if r.get('kind') == 'cancel']


# ---------------------------------------------------------------
# 1. Payload shapes: limit branch exact, existing callers unchanged

def test_limit_payload_exact_shape():
    trade = {'id': 't-limit-1', 'detector': 'hhll-arm-c',
             'symbol': 'MGC', 'side': 'long', 'entry': 100.0,
             'signal_price': 100.0, 'stop': 99.0, 'target': 102.0,
             'qty': 1, 'is_first_leg': True, 'limit_order': True,
             'extras': {'root': 'MGC', 'leg_origin': 98.0,
                        'origin_idx': 3, 'bar': 10}}
    payload = traderspost.build_payload(None, trade)
    assert payload == {
        'ticker': 'MGC', 'action': 'buy', 'quantity': 1,
        'limitPrice': 100.0,
        'stopLoss': {'type': 'stop', 'stopPrice': 99.0},
        'takeProfit': {'limitPrice': 102.0},
        'strategy': 'hhll-arm-c', 'orderType': 'limit',
        'timeInForce': 'day',
        'extras': {'root': 'MGC', 'leg_origin': 98.0,
                   'origin_idx': 3, 'bar': 10}}


def test_limit_payload_short_and_invalid():
    base = {'id': 't2', 'detector': 'hhll-arm-c', 'symbol': 'MES',
            'side': 'short', 'entry': 100.0, 'stop': 101.0,
            'target': 98.0, 'qty': 1, 'limit_order': True}
    p = traderspost.build_payload(None, base)
    assert p['action'] == 'sell'
    assert p['stopLoss'] == {'type': 'stop', 'stopPrice': 101.0}
    assert p['takeProfit'] == {'limitPrice': 98.0}
    bad = dict(base, stop=99.0)   # stop on the wrong side for a short
    assert traderspost.build_payload(None, bad) is None
    assert traderspost.build_payload(None, dict(base, target=None)) is None


def test_existing_market_payload_byte_identical():
    """A pre-existing caller shape (the Futures Sweep trade) builds
    exactly the payload it built before the limit branch existed."""
    trade = {'id': 'ep-1', 'detector': 'futures-sweep',
             'symbol': 'MES', 'side': 'long', 'signal_price': 100.0,
             'entry': 100.25, 'stop': 99.0, 'target': 101.5,
             'qty': 2, 'is_first_leg': True, 'tick': 0.25}
    payload = traderspost.build_payload(None, trade)
    assert payload == {
        'ticker': 'MES', 'action': 'buy', 'quantity': 2,
        'price': 100.0,
        'stopLoss': {'type': 'stop', 'stopPrice': 99.0},
        'takeProfit': {'limitPrice': 101.5},
        'strategy': 'futures-sweep', 'orderType': 'market',
        'timeInForce': 'day'}


def test_cancel_payload_shape():
    assert traderspost.build_cancel_payload('MNQ.c.0') == {
        'ticker': 'MNQ', 'action': 'cancel',
        'strategy': 'compass-cancel'}


# ---------------------------------------------------------------
# 2. Webhook override: Arm C URL only; shared route untouched

def test_send_signal_override_posts_only_to_arm_c_url(db, posts):
    cfg = _cfg(armed=True)
    trade = {'id': 't-ov-1', 'detector': 'hhll-arm-c',
             'symbol': 'MGC', 'side': 'long', 'entry': 100.0,
             'stop': 99.0, 'target': 102.0, 'qty': 1,
             'limit_order': True,
             'extras': {'root': 'MGC', 'origin_idx': 3}}
    ok, msg = traderspost.send_signal(cfg, db, trade, gate=True,
                                      webhook_url=ARM_C_HOOK)
    assert ok is True, msg
    assert [u for u, _ in posts] == [ARM_C_HOOK]
    body = posts[0][1]
    assert body['orderType'] == 'limit'
    # The trade's own extras ride alongside the signal_id.
    assert body['extras']['root'] == 'MGC'
    assert body['extras']['signal_id'] == 'entry:t-ov-1'


def test_close_signal_quantity_and_override(db, posts):
    cfg = _cfg(armed=True)
    ok, msg = traderspost.send_close_signal(
        cfg, db, 'MGC', ref='close-1', gate=True,
        webhook_url=ARM_C_HOOK, quantity=1)
    assert ok is True, msg
    assert [u for u, _ in posts] == [ARM_C_HOOK]
    assert posts[0][1] == {
        'ticker': 'MGC', 'action': 'exit',
        'strategy': 'compass-flatten', 'cancel': True, 'quantity': 1,
        'extras': {'signal_id': 'close:close-1'}}


def test_close_signal_default_has_no_quantity(db, posts):
    """Existing callers (no quantity, no override) keep the exact
    legacy payload and the shared route."""
    cfg = _cfg(armed=True)
    cfg.traderspost_sends_enabled = True
    cfg.traderspost_enabled = True
    ok, msg = traderspost.send_close_signal(cfg, db, 'MES', ref='legacy-1')
    assert ok is True, msg
    assert [u for u, _ in posts] == [SHARED_HOOK]
    assert 'quantity' not in posts[0][1]


def test_cancel_signal_override_and_send_once(db, posts):
    cfg = _cfg(armed=True)
    ok, msg = traderspost.send_cancel_signal(
        cfg, db, 'MNQ', ref='cx-1', gate=True, webhook_url=ARM_C_HOOK)
    assert ok is True, msg
    assert posts[0][1]['action'] == 'cancel'
    assert posts[0][0] == ARM_C_HOOK
    ok, msg = traderspost.send_cancel_signal(
        cfg, db, 'MNQ', ref='cx-1', gate=True, webhook_url=ARM_C_HOOK)
    assert 'Duplicate suppressed' in msg
    assert len(posts) == 1


# ---------------------------------------------------------------
# 3. Lifecycle with a fake transport

def test_lifecycle_arm_hold_replace_void(db, posts):
    cfg = _cfg(armed=True)
    # Arm -> one limit entry dispatched to the Arm C URL only.
    _feed(db, cfg, [_armed_ev()])
    assert live.dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1
    url, body = posts[0]
    assert url == ARM_C_HOOK
    assert body['orderType'] == 'limit' and body['limitPrice'] == 100.0
    assert body['quantity'] == 1 and body['timeInForce'] == 'day'
    assert body['extras']['root'] == 'MGC'
    assert body['extras']['leg_origin'] == 98.0
    # Hold: same levels (within a tick — MGC tick is 0.1) -> no sends.
    hold = _changed_ev(entry=100.05, stop=99.05, bar_ts=_ts(15, 12, 15))
    hold['bar'] = 11
    _feed(db, cfg, [hold], now=1_700_000_100)
    assert live.dispatch_live_sends(cfg, db) == 0
    assert len(posts) == 1
    assert len(_audit_events(db, 'live_send_hold')) == 1
    # Replace: entry moved >= 1 tick -> cancel, then fresh limit.
    repl = _changed_ev(entry=100.25, stop=99.0, bar_ts=_ts(15, 12, 30))
    repl['bar'] = 12
    _feed(db, cfg, [repl], now=1_700_000_200)
    assert live.dispatch_live_sends(cfg, db) == 2
    assert [b['action'] for _, b in posts[1:]] == ['cancel', 'buy']
    assert posts[2][1]['limitPrice'] == 100.25
    # Void: cancel, arm nothing.
    _feed(db, cfg, [{'type': 'pending_voided', 'root': 'MGC',
                     'tdate': '2026-12-15', 'bar': 13,
                     'bar_ts': _ts(15, 12, 45), 'reason': 'superseded'}],
          now=1_700_000_300)
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[3][1]['action'] == 'cancel'
    assert len(posts) == 4
    # Cards: one per attempted dispatch (entry, cancel, entry, cancel).
    assert len(_cards(db)) == 4
    rep = _reporting(db)
    assert rep['sent_count'] == 4
    # Reporting only: no guard/blocking fields exist on the row.
    assert 'stopped' not in rep and 'hwm' not in rep


def test_lifecycle_fill_invalidation_flatten_and_cleanup(db, posts):
    cfg = _cfg(armed=True)
    _feed(db, cfg, [_armed_ev()])
    assert live.dispatch_live_sends(cfg, db) == 1
    # Fill (modeled): no engine sends at all — the bracket owns exits.
    _feed(db, cfg, [{'type': 'fill', 'root': 'MGC',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 11,
                     'fill': 100.0, 'stop': 99.0, 'target': 102.0,
                     'origin': 98.0, 'bar_ts': _ts(15, 12, 15)}],
          now=1_700_000_100)
    assert live.dispatch_live_sends(cfg, db) == 0
    assert len(posts) == 1
    # Invalidation close -> market exit, quantity 1, cancel: true.
    _feed(db, cfg, [{'type': 'close', 'root': 'MGC',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 11,
                     'exit_bar': 14, 'fill': 100.0, 'exit_fill': 99.5,
                     'stop': 99.0, 'target': 102.0,
                     'reason': 'invalidate', 'net': -51.24, 'r': -0.5}],
          now=1_700_000_200)
    assert live.dispatch_live_sends(cfg, db) == 1
    body = posts[-1][1]
    assert body['action'] == 'exit' and body['cancel'] is True
    assert body['quantity'] == 1
    rep = _reporting(db)
    assert rep['closed_count'] == 1 and rep['cum_pnl'] == -51.24

    # Flatten: arm + fill + flatten close -> exit+cancel dispatch.
    _feed(db, cfg, [_armed_ev(bar_ts=_ts(15, 13, 0))],
          now=1_700_000_300)
    _feed(db, cfg, [{'type': 'fill', 'root': 'MGC',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 20,
                     'fill': 100.0, 'stop': 99.0, 'target': 102.0,
                     'origin': 98.0, 'bar_ts': _ts(15, 13, 15)}],
          now=1_700_000_400)
    assert live.dispatch_live_sends(cfg, db) == 1   # the second entry
    _feed(db, cfg, [{'type': 'close', 'root': 'MGC',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 20,
                     'exit_bar': 30, 'fill': 100.0, 'exit_fill': 100.5,
                     'stop': 99.0, 'target': 102.0,
                     'reason': 'flatten', 'net': 48.76, 'r': 0.4}],
          now=1_700_000_500)
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[-1][1]['action'] == 'exit'
    assert posts[-1][1]['quantity'] == 1

    # Modeled stop close: cleanup exit dispatched; a rejection of
    # the cleanup is recorded as an AUDIT event, not an error.
    _feed(db, cfg, [_armed_ev(bar_ts=_ts(15, 14, 0))],
          now=1_700_000_600)
    _feed(db, cfg, [{'type': 'fill', 'root': 'MGC',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 40,
                     'fill': 100.0, 'stop': 99.0, 'target': 102.0,
                     'origin': 98.0, 'bar_ts': _ts(15, 14, 15)}],
          now=1_700_000_700)
    assert live.dispatch_live_sends(cfg, db) == 1   # the third entry
    posts.state['fail'] = True
    _feed(db, cfg, [{'type': 'close', 'root': 'MGC',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 40,
                     'exit_bar': 44, 'fill': 100.0, 'exit_fill': 98.75,
                     'stop': 99.0, 'target': 102.0,
                     'reason': 'stop', 'net': -126.24, 'r': -1.0}],
          now=1_700_000_800)
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[-1][1]['action'] == 'exit'   # the cleanup attempt
    rejected = _audit_events(db, 'cleanup_rejected')
    assert len(rejected) == 1
    assert rejected[0]['cleanup_rejected'] is True
    rows = [r for r in _outbox(db).values()
            if r.get('kind') == 'cleanup_close']
    assert len(rows) == 1
    assert rows[0]['status'] == 'done'
    assert rows[0]['cleanup_rejected'] is True
    rep = _reporting(db)
    assert rep['closed_count'] == 3
    assert rep['cum_pnl'] == round(-51.24 + 48.76 - 126.24, 2)


def test_dispatch_fails_closed_without_arm_c_url(db, posts):
    cfg = _cfg(armed=True, url='')
    _feed(db, cfg, [_armed_ev()])
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts == []   # never falls back to the shared route
    rows = list(_outbox(db).values())
    assert rows[0]['ok'] is False
    assert 'not configured' in rows[0]['detail']


# ---------------------------------------------------------------
# 4. Flag OFF: dry-run records, zero sends, zero cards

def test_flag_off_dry_run_only(db, posts):
    cfg = _cfg(armed=False)
    assert live.sends_armed(cfg) is False
    _feed(db, cfg, [_armed_ev()])
    _feed(db, cfg, [{'type': 'pending_voided', 'root': 'MGC',
                     'tdate': '2026-12-15', 'bar': 13,
                     'bar_ts': _ts(15, 12, 45), 'reason': 'superseded'}],
          now=1_700_000_100)
    rows = list(_outbox(db).values())
    assert rows and all(r['status'] == 'dry_run' for r in rows)
    assert len(_audit_events(db, 'live_send_dry_run')) == len(rows)
    assert live.dispatch_live_sends(cfg, db) == 0
    assert posts == []
    assert _cards(db) == []
    rep = _reporting(db)
    assert rep['sent_count'] == 0
    assert rep['would_be_count'] == len(rows)


def test_flag_defaults_off_on_plain_config():
    c = Config(local=True, stocks=('AMD',), watchlist=(),
               sector_etfs=(), swing_ideas=False,
               morning_enabled=False, discovery=False)
    assert c.hhll_arm_c_sends_enabled is False
    assert live.sends_armed(c) is False
    assert live.sends_armed(object()) is False
    assert c.traderspost_hhll_arm_c_webhook_url == ''


# ---------------------------------------------------------------
# 5. Fence assertions

def test_fence_blocks_mes_mnq_entries_in_window(db, posts):
    cfg = _cfg(armed=True)
    for root in ('MES', 'MNQ'):
        _feed(db, cfg, [_armed_ev(root=root, bar_ts=_ts(15, 9, 0))])
    assert _outbox(db) == {}
    assert live.dispatch_live_sends(cfg, db) == 0
    assert posts == []
    skips = _audit_events(db, 'live_send_entry_skipped')
    assert len(skips) == 2
    assert all(s['reason'] == 'fence_window' for s in skips)
    # Outside the window the same roots arm normally.
    _feed(db, cfg, [_armed_ev(root='MES', bar_ts=_ts(15, 11, 0))],
          now=1_700_000_100)
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[0][1]['ticker'] == 'MES'
    # MGC is never fenced, even inside the window.
    _feed(db, cfg, [_armed_ev(root='MGC', bar_ts=_ts(15, 9, 0))],
          now=1_700_000_200)
    assert live.dispatch_live_sends(cfg, db) == 1


def test_fence_window_boundaries():
    assert live.in_fence_window(_ts(15, 8, 25)) is True
    assert live.in_fence_window(_ts(15, 10, 34)) is True
    assert live.in_fence_window(_ts(15, 10, 35)) is False
    assert live.in_fence_window(_ts(15, 8, 24)) is False
    assert live.fence_blocks_entry('MCL', _ts(15, 9, 0)) is False


# ---------------------------------------------------------------
# 6. Scan smoke + health shape + digest line

def test_scan_runs_and_writes_full_health_shape(db, posts):
    cfg = _cfg(armed=False)
    with db.tx() as c:
        summary = live.scan(db, c, cfg, now=1_700_000_000)
    assert summary['ran'] is True
    assert summary['armed'] is False
    with db.tx() as c:
        assert db.get(c, live.STATE_KEY) is not None
        health = db.get(c, 'health:hhll_arm_c_live')
    # Store.health() full shape — never a bare dict.
    for key in ('name', 'status', 'detail', 'checked_at'):
        assert key in health
    assert health['name'] == 'hhll_arm_c_live'
    assert posts == []


def test_digest_line_is_its_own_section(db):
    day = dt.datetime.fromtimestamp(_ts(15, 16, 30),
                                    CT).date().isoformat()
    with db.tx() as c:
        db.put(c, live.LIVE_STATE_KEY,
               {'sent_count': 5, 'closed_count': 2, 'cum_pnl': 123.45,
                'per_root': {}, 'sends_by_date': {day: 3},
                'would_be_count': 0})
        out = assemble(db, c, _ts(15, 16, 30))
    sections = {s['key']: s for s in out['sections']}
    assert 'hhll_arm_c_live' in sections
    lines = sections['hhll_arm_c_live']['lines']
    assert len(lines) == 1
    assert lines[0].startswith('HH/LL Arm C live (modeled):')
    assert '3 sends today' in lines[0]
    assert 'modeled, not broker fills' in lines[0]
    # The bundled futures paper section does not carry this line.
    futures_lines = sections['futures']['lines']
    assert not any('Arm C live' in ln for ln in futures_lines)


# ---------------------------------------------------------------
# 7. Fence cancel leg (Stage 3 fix): pre-fence sweep, degraded
# path, void-path suppression. Cancels are ticker-scoped at
# TradersPost, so no Arm C cancel may fire inside [08:25, 10:35)
# CT on MES/MNQ except the degraded cancel of Arm C's OWN tracked
# resting record.

def test_pre_fence_sweep_cancels_resting_mes_then_void_suppressed(
        db, posts):
    cfg = _cfg(armed=True)
    assert live.is_pre_fence_bar(_ts(15, 8, 15)) is True
    assert live.is_pre_fence_bar(_ts(15, 8, 0)) is False
    assert live.is_pre_fence_bar(_ts(15, 8, 30)) is False
    # Arm MES before the window; the entry dispatches.
    _feed(db, cfg, [_armed_ev(root='MES', bar_ts=_ts(15, 7, 0))])
    assert live.dispatch_live_sends(cfg, db) == 1
    assert len(posts) == 1 and posts[0][1]['ticker'] == 'MES'
    # The 08:15 bar: levels unchanged (a hold, no fill) — after the
    # bar is handled the sweep pulls the still-resting order.
    hold = _changed_ev(root='MES', bar_ts=_ts(15, 8, 15))
    hold['bar'] = 20
    _feed(db, cfg, [hold], now=1_700_000_100)
    cancels = _cancel_rows(db)
    assert len(cancels) == 1
    assert cancels[0]['reason'] == 'fence_start'
    assert cancels[0]['status'] == 'queued'
    assert 'MES' not in _layer(db)['resting']
    swept = _audit_events(db, 'live_send_fence_cancel')
    assert len(swept) == 1 and swept[0]['reason'] == 'fence_start'
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[-1][1]['action'] == 'cancel'
    assert posts[-1][1]['ticker'] == 'MES'
    # A subsequent in-window void for that root: nothing rests, so
    # NO cancel is queued — the suppression is audited instead.
    _feed(db, cfg, [{'type': 'pending_voided', 'root': 'MES',
                     'tdate': '2026-12-15', 'bar': 24,
                     'bar_ts': _ts(15, 9, 0), 'reason': 'superseded'}],
          now=1_700_000_200)
    assert len(_cancel_rows(db)) == 1   # unchanged
    assert live.dispatch_live_sends(cfg, db) == 0
    suppressed = _audit_events(db, 'live_send_fence_cancel_suppressed')
    assert len(suppressed) == 1
    assert _audit_events(db, 'live_send_fence_cancel_degraded') == []


def test_degraded_cancel_when_first_bar_seen_is_in_window(db, posts):
    cfg = _cfg(armed=True)
    _feed(db, cfg, [_armed_ev(root='MNQ', bar_ts=_ts(15, 7, 0))])
    assert live.dispatch_live_sends(cfg, db) == 1
    # Engine was down across the fence start: the first bar the
    # layer processes is already in-window, with the order still
    # resting -> immediate degraded cancel on that bar.
    hold = _changed_ev(root='MNQ', bar_ts=_ts(15, 9, 0))
    hold['bar'] = 30
    _feed(db, cfg, [hold], now=1_700_000_100)
    cancels = _cancel_rows(db)
    assert len(cancels) == 1
    assert cancels[0]['reason'] == 'fence_start_degraded'
    assert 'MNQ' not in _layer(db)['resting']
    degraded = _audit_events(db, 'live_send_fence_cancel_degraded')
    assert len(degraded) == 1
    assert _audit_events(db, 'live_send_fence_cancel') == []
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[-1][1]['action'] == 'cancel'
    assert posts[-1][1]['ticker'] == 'MNQ'


def test_fill_on_pre_fence_bar_means_no_fence_cancel(db, posts):
    cfg = _cfg(armed=True)
    _feed(db, cfg, [_armed_ev(root='MES', bar_ts=_ts(15, 7, 45))])
    assert live.dispatch_live_sends(cfg, db) == 1
    # The pending fills ON the 08:15 bar: no resting record
    # remains, so the sweep queues nothing.
    _feed(db, cfg, [{'type': 'fill', 'root': 'MES',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 21,
                     'fill': 100.0, 'stop': 99.0, 'target': 102.0,
                     'origin': 98.0, 'bar_ts': _ts(15, 8, 15)}],
          now=1_700_000_100)
    assert _cancel_rows(db) == []
    assert _audit_events(db, 'live_send_fence_cancel') == []
    assert _audit_events(db, 'live_send_fence_cancel_degraded') == []
    assert 'MES' in _layer(db)['open']
    # The fence_flatten close at the window open still dispatches
    # its exit exactly as before (no separate cancel: the close
    # payload itself carries cancel: true).
    _feed(db, cfg, [{'type': 'close', 'root': 'MES',
                     'tdate': '2026-12-15', 'side': 1, 'entry_bar': 21,
                     'exit_bar': 22, 'fill': 100.0, 'exit_fill': 100.5,
                     'stop': 99.0, 'target': 102.0,
                     'reason': 'fence_flatten', 'net': 48.76,
                     'r': 0.4, 'bar_ts': _ts(15, 8, 30)}],
          now=1_700_000_200)
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[-1][1]['action'] == 'exit'
    assert posts[-1][1]['cancel'] is True
    assert not any(b['action'] == 'cancel' for _, b in posts)


def test_mgc_resting_across_0815_unaffected(db, posts):
    cfg = _cfg(armed=True)
    _feed(db, cfg, [_armed_ev(root='MGC', bar_ts=_ts(15, 8, 0))])
    assert live.dispatch_live_sends(cfg, db) == 1
    # 08:15 bar, levels unchanged: a plain hold — MGC is never
    # fenced, so no fence cancel and the record stays resting.
    hold = _changed_ev(root='MGC', bar_ts=_ts(15, 8, 15))
    hold['bar'] = 20
    _feed(db, cfg, [hold], now=1_700_000_100)
    assert _cancel_rows(db) == []
    assert _audit_events(db, 'live_send_fence_cancel') == []
    assert _audit_events(db, 'live_send_fence_cancel_degraded') == []
    assert _audit_events(db, 'live_send_fence_cancel_suppressed') == []
    assert 'MGC' in _layer(db)['resting']
    assert len(_audit_events(db, 'live_send_hold')) == 1
    # Normal replace behavior is unchanged after the window opens.
    repl = _changed_ev(root='MGC', entry=100.25,
                       bar_ts=_ts(15, 8, 30))
    repl['bar'] = 21
    _feed(db, cfg, [repl], now=1_700_000_200)
    assert live.dispatch_live_sends(cfg, db) == 2
    assert [b['action'] for _, b in posts[1:]] == ['cancel', 'buy']


def test_in_window_void_with_resting_record_is_degraded_cancel(
        db, posts):
    cfg = _cfg(armed=True)
    _feed(db, cfg, [_armed_ev(root='MES', bar_ts=_ts(15, 7, 0))])
    assert live.dispatch_live_sends(cfg, db) == 1
    # In-window void while a resting record is still present: the
    # degraded cancel (rule 2) wins — NOT suppression, and NOT the
    # void's own bare cancel.
    _feed(db, cfg, [{'type': 'pending_voided', 'root': 'MES',
                     'tdate': '2026-12-15', 'bar': 30,
                     'bar_ts': _ts(15, 9, 0), 'reason': 'superseded'}],
          now=1_700_000_100)
    cancels = _cancel_rows(db)
    assert len(cancels) == 1
    assert cancels[0]['reason'] == 'fence_start_degraded'
    assert 'MES' not in _layer(db)['resting']
    assert len(_audit_events(
        db, 'live_send_fence_cancel_degraded')) == 1
    assert _audit_events(db, 'live_send_fence_cancel_suppressed') == []
    assert live.dispatch_live_sends(cfg, db) == 1
    assert posts[-1][1]['action'] == 'cancel'
