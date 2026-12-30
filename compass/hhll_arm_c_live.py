"""HH/LL Arm C — LIVE send layer + engine wiring (Override 3, Stage 2).

Spec: goals/market-compass-trading-improvements/files/
hhll-arm-c-live-spec-2026-12-29.md, INCLUDING both addenda:

  - Fence addendum: start scope is the FENCED book — MGC/MCL full
    session, MES/MNQ fenced out of [08:25, 10:35) CT. The Stage 1
    machine (compass/hhll_arm_c.py, parity-verified) guarantees no
    MES/MNQ fill inside the window and no MES/MNQ position held
    across it; this layer ASSERTS the same for its own dispatches
    (a fenced entry event inside the window is recorded as a skip,
    never sent).
  - Waiver addendum (2026-12-29 (2), Josh: "don't worry about the
    guard or cap, just implement the trading"): NO kill-switch
    guard, NO lifetime cap, NO trip, NO reset marker, NOTHING in
    this module blocks an entry or an exit. The state row
    `hhll_arm_c:live_send_state` is REPORTING ONLY (sent/closed
    counts, cumulative modeled P&L, per-root last activity) — it
    records, it never gates.

Anatomy (the house live-book pattern, futures_sweep /
predictive_zones): sends are QUEUED as state rows inside the tick
transaction (no network I/O in the tick) under this book's OWN
outbox prefix, and DISPATCHED after commit by
dispatch_live_sends(), which engine.py calls beside the existing
dispatches. The send-once claim inside traderspost.send_signal /
send_close_signal / send_cancel_signal is the shared idempotency
layer. Arm C posts ONLY to its dedicated TradersPost strategy:
the webhook URL comes from the TRADERSPOST_HHLL_ARM_C_WEBHOOK_URL
env var (cfg.traderspost_hhll_arm_c_webhook_url), threaded through
the bridge as its webhook_url override; the value never appears
in code, tests, fixtures, or logs, and when it is unset dispatch
fails closed rather than falling back to the shared route.

Gate: HHLL_ARM_C_SENDS_ENABLED (cfg.hhll_arm_c_sends_enabled,
default OFF). Flag OFF: the machine still runs, every would-be
dispatch is queued as a 'dry_run' row and recorded as a dry-run
audit event, dispatch_live_sends() is inert, zero transport calls
are made, and zero Discord LIVE cards post.

Entry lifecycle (per root; the machine guarantees at most one
resting order or one open position at any moment):

  pending_armed   -> queue a limit entry (send-once claimed at
                     dispatch). Payload: orderType 'limit',
                     limitPrice = modeled entry, quantity 1,
                     timeInForce 'day', ABSOLUTE stopLoss /
                     takeProfit from the same bar-close levels,
                     extras carrying root + leg origin + bar
                     identity for audit correlation.
  pending_changed -> entry or stop moved >= 1 tick vs the resting
                     order: queue cancel, then a fresh limit entry
                     (TradersPost has no modify/replace on the
                     webhook route). Same levels within a tick:
                     hold — audit event only, no sends.
  pending_voided  -> queue cancel for the ticker, arm nothing —
                     but ONLY when a resting record exists for the
                     root and the void's bar is outside the fence
                     window. (Trend lost, leg consumed, bar through
                     the stop level, the 14:45 cutoff — the machine
                     emits the void; this layer cancels whatever was
                     resting.) An MES/MNQ void INSIDE the fence
                     window never queues a bare ticker cancel:
                     cancels are ticker-scoped at TradersPost, so
                     an in-window Arm C cancel could kill a Futures
                     Sweep resting order. With no resting record the
                     void is audited as a suppression
                     ('live_send_fence_cancel_suppressed'); with a
                     record still present the post-bar degraded
                     fence cancel below owns the cancel.

Fence cancel leg (MES/MNQ only; MGC/MCL are never fenced, and
open positions are untouched — the machine's fence_flatten close
events drive their exits):

  pre-fence sweep -> after the last bar before the window (the
                     08:15 CT bar: starts before 08:25, ends at/
                     after 08:25) is handled, a root still holding
                     a resting record gets a cancel queued with
                     reason 'fence_start', the record is cleared,
                     and the cancel is audited
                     ('live_send_fence_cancel'). The machine emits
                     no fence-start void for a pending-only root,
                     so this sweep is what pulls the broker-side
                     resting limit order before the window opens.
                     The cancel queues inside the tick and
                     dispatches right after commit (~08:30 CT),
                     before the Futures Sweep can have any resting
                     order of its own (its entries start 08:45), so
                     the ticker-scoped cancel cannot touch one.
  degraded path   -> if an in-window bar is ever processed with a
                     resting record still present (the engine was
                     down across the fence start, so the sweep
                     never ran), the record is cancelled on that
                     bar and audited loudly
                     ('live_send_fence_cancel_degraded'). Leaving
                     a rogue live order is the worse failure; this
                     path is unreachable in normal operation.
  fill (modeled)  -> the position is treated as open; NO engine
                     stop/target sends (the broker bracket attached
                     to the entry owns those exits).
  close, reason 'invalidate'
                  -> queue a market exit (action 'exit',
                     cancel: true, explicit quantity 1).
  close, reason 'flatten' / 'fence_flatten'
                  -> queue exit + cancel:true (quantity 1); any
                     resting order on the root also gets a cancel.
  close, reason 'stop' / 'target'
                  -> book the modeled net (reporting state) and
                     queue a CLEANUP exit + cancel: if the broker
                     bracket already fired, TradersPost rejects it
                     (nothing to exit) and the rejection is recorded
                     as an AUDIT event ('cleanup_rejected'), not an
                     error; if the bracket somehow did not fire,
                     the cleanup closes the position for real.

Audit: every send, skip, replace, cancel, hold, and cleanup
rejection is recorded in the book's event stream (kind
'hhll_arm_c', payloads marked live_send=True) and stamped on the
send layer's per-root position records (the resting/open records
persisted under SEND_LAYER_KEY), mirroring the Sweep pattern of
stamping the episode record.

Discord: a loud LIVE card for every ATTEMPTED dispatch (entry,
replace-cancel, exit, flatten, cleanup — sent or failed), on this
book's own push outbox to the futures route, visually distinct
from every shadow card. Skips and dry-runs get no card.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, update

from .futures_shadow_common import poll_bars
from .hhll_arm_c import (ALIASES, FENCE_HI, FENCE_LO, FENCE_ROOTS,
                         ROOTS, HhllArmCBook)
from .store import identity

CT = ZoneInfo("America/Chicago")

VERSION = 'hhll-arm-c-live-v1'
KIND = 'hhll_arm_c'
STATE_KEY = 'hhll_arm_c:state'
CURSOR_KEY = 'hhll_arm_c:cursor'
SEND_LAYER_KEY = 'hhll_arm_c:send_layer'
LIVE_STATE_KEY = 'hhll_arm_c:live_send_state'
SEND_OUTBOX_PREFIX = 'hhll_arm_c_tp_outbox:'
PUSH_KIND = 'hhll_arm_c_push'
MAX_PUSH_ATTEMPTS = 10
LIVE_DETECTOR = 'hhll-arm-c'
SEND_QTY = 1


# ------------------------------------------------------------------ gate --

def sends_armed(cfg):
    """The book's own arming flag (HHLL_ARM_C_SENDS_ENABLED).
    Default OFF for any cfg without the field, so an unset env can
    never send."""
    return bool(getattr(cfg, 'hhll_arm_c_sends_enabled', False))


def webhook_url(cfg):
    """Arm C's dedicated TradersPost webhook URL, from the env-fed
    config field only. The value is a secret — never logged, never
    put on any record. Empty string when unconfigured."""
    return getattr(cfg, 'traderspost_hhll_arm_c_webhook_url', '') or ''


# ----------------------------------------------------------------- fence --

def in_fence_window(bar_ts):
    """True when a bar timestamp's CT time-of-day is inside the
    Futures Sweep fence window [08:25, 10:35) CT."""
    try:
        tod = datetime.fromtimestamp(float(bar_ts), CT).time()
    except (TypeError, ValueError, OverflowError, OSError):
        return False
    return FENCE_LO <= tod < FENCE_HI


def fence_blocks_entry(root, bar_ts):
    """The Stage 2 safety assertion: an MES/MNQ entry must never
    dispatch with a bar time inside the fence window."""
    return root in FENCE_ROOTS and in_fence_window(bar_ts)


def is_pre_fence_bar(bar_ts):
    """True for the last bar before the fence window: the bar
    starts before 08:25 CT and its end (start + 15 min) reaches or
    crosses 08:25 CT — the 08:15 bar on the clock-aligned grid."""
    try:
        start = datetime.fromtimestamp(float(bar_ts), CT)
    except (TypeError, ValueError, OverflowError, OSError):
        return False
    fence_start = datetime.combine(start.date(), FENCE_LO, CT)
    return start < fence_start <= start + timedelta(minutes=15)


# -------------------------------------------------------------- reporting --

def _reporting(db, c):
    st = db.get(c, LIVE_STATE_KEY)
    if not isinstance(st, dict):
        st = {}
    st.setdefault('sent_count', 0)
    st.setdefault('closed_count', 0)
    st.setdefault('cum_pnl', 0.0)
    st.setdefault('per_root', {})
    st.setdefault('sends_by_date', {})
    st.setdefault('would_be_count', 0)
    return st


def _note_activity(st, root, now, kind):
    per = st.setdefault('per_root', {})
    slot = per.setdefault(root, {})
    slot['last_activity'] = now
    slot['last_event'] = kind


def _layer_state(db, c):
    st = db.get(c, SEND_LAYER_KEY)
    if not isinstance(st, dict):
        st = {}
    st.setdefault('resting', {})
    st.setdefault('open', {})
    st.setdefault('seq', 0)
    return st


def _audit(db, c, kind, now, root=None, extra=None):
    """One record in the book's event stream (Sweep pattern: the
    standard envelope plus the live_send marker)."""
    body = {'live_send': True, 'event': kind, 'at': now, 'root': root}
    body.update(extra or {})
    symbol = ALIASES.get(root, root)
    db.append(c, KIND, VERSION, symbol, now, body,
              key=identity(KIND, kind, root, now,
                           (extra or {}).get('signal_id'),
                           (extra or {}).get('bar_ts')))


# --------------------------------------------------------------- queueing --

def _queue_send(db, c, layer, row, now):
    layer['seq'] = (layer.get('seq') or 0) + 1
    row['seq'] = layer['seq']
    row['queued_at'] = now
    db.put(c, SEND_OUTBOX_PREFIX + row['signal_id'], row)
    return row


def _entry_trade(root, ev):
    """The traderspost trade dict for a resting Arm C pending: the
    limit-order branch input. extras carry the pending's identity
    (root + leg origin + bar) for audit correlation."""
    side = ev.get('side')
    return {
        'id': 'hhll-arm-c:%s:%s:%s:%s' % (
            root, ev.get('tdate'), ev.get('origin_idx'),
            ev.get('bar_ts')),
        'detector': LIVE_DETECTOR,
        'symbol': root,
        'side': 'long' if side == 1 else 'short',
        'entry': ev.get('entry'), 'signal_price': ev.get('entry'),
        'stop': ev.get('stop'), 'target': ev.get('target'),
        'qty': SEND_QTY, 'is_first_leg': True,
        'limit_order': True,
        'tick': ROOTS[root][0],
        'extras': {'book': 'hhll_arm_c', 'root': root,
                   'leg_origin': ev.get('origin'),
                   'origin_idx': ev.get('origin_idx'),
                   'bar': ev.get('bar'), 'bar_ts': ev.get('bar_ts'),
                   'tdate': ev.get('tdate')},
    }


def _queue_entry(db, c, cfg, layer, rep, root, ev, now, replace=False):
    from . import traderspost
    trade = _entry_trade(root, ev)
    if not traderspost.build_payload(None, trade):
        _audit(db, c, 'live_send_entry_skipped', now, root,
               {'send_kind': 'entry', 'ok': False,
                'reason': 'invalid_payload', 'bar_ts': ev.get('bar_ts')})
        return None
    key = traderspost.signal_key_for_trade(trade)
    armed = sends_armed(cfg)
    row = {'signal_id': key, 'kind': 'entry',
           'status': 'queued' if armed else 'dry_run',
           'root': root, 'trade': trade, 'replace': bool(replace),
           'bar_ts': ev.get('bar_ts')}
    _queue_send(db, c, layer, row, now)
    layer.setdefault('resting', {})[root] = {
        'side': ev.get('side'), 'entry': ev.get('entry'),
        'stop': ev.get('stop'), 'target': ev.get('target'),
        'origin': ev.get('origin'), 'origin_idx': ev.get('origin_idx'),
        'bar': ev.get('bar'), 'bar_ts': ev.get('bar_ts'),
        'tdate': ev.get('tdate'), 'signal_id': key,
        'live_send': {'status': row['status'], 'signal_id': key,
                      'at': now}}
    if armed:
        _audit(db, c, 'live_send_entry_queued', now, root,
               {'send_kind': 'entry', 'signal_id': key,
                'bar_ts': ev.get('bar_ts'), 'replace': bool(replace)})
    else:
        rep['would_be_count'] = (rep.get('would_be_count') or 0) + 1
        _audit(db, c, 'live_send_dry_run', now, root,
               {'send_kind': 'entry', 'signal_id': key,
                'bar_ts': ev.get('bar_ts'), 'replace': bool(replace)})
    _note_activity(rep, root, now, 'entry_queued')
    return row


def _queue_cancel(db, c, cfg, layer, rep, root, now, reason, bar_ts=None):
    from . import traderspost
    ref = 'hhll-arm-c:%s:%s:%s:%s' % (root, reason, bar_ts, layer.get('seq'))
    key = traderspost.cancel_key(ref)
    armed = sends_armed(cfg)
    row = {'signal_id': key, 'kind': 'cancel',
           'status': 'queued' if armed else 'dry_run',
           'root': root, 'ref': ref, 'reason': reason,
           'bar_ts': bar_ts}
    _queue_send(db, c, layer, row, now)
    if armed:
        _audit(db, c, 'live_send_cancel_queued', now, root,
               {'send_kind': 'cancel', 'signal_id': key,
                'reason': reason, 'bar_ts': bar_ts})
    else:
        rep['would_be_count'] = (rep.get('would_be_count') or 0) + 1
        _audit(db, c, 'live_send_dry_run', now, root,
               {'send_kind': 'cancel', 'signal_id': key,
                'reason': reason, 'bar_ts': bar_ts})
    _note_activity(rep, root, now, 'cancel_queued')
    return row


def _queue_exit(db, c, cfg, layer, rep, root, ev, now, cleanup=False):
    from . import traderspost
    ref = 'hhll-arm-c:%s:%s:%s:%s:%s' % (
        root, ev.get('tdate'), ev.get('entry_bar'), ev.get('exit_bar'),
        ev.get('reason'))
    key = traderspost.close_key(ref)
    armed = sends_armed(cfg)
    kind = 'cleanup_close' if cleanup else 'close'
    row = {'signal_id': key, 'kind': kind,
           'status': 'queued' if armed else 'dry_run',
           'root': root, 'ref': ref, 'reason': ev.get('reason'),
           'net': ev.get('net'), 'exit_fill': ev.get('exit_fill'),
           'bar_ts': ev.get('bar_ts')}
    _queue_send(db, c, layer, row, now)
    if armed:
        _audit(db, c, 'live_send_exit_queued', now, root,
               {'send_kind': 'exit', 'signal_id': key,
                'reason': ev.get('reason'), 'cleanup': bool(cleanup)})
    else:
        rep['would_be_count'] = (rep.get('would_be_count') or 0) + 1
        _audit(db, c, 'live_send_dry_run', now, root,
               {'send_kind': 'exit', 'signal_id': key,
                'reason': ev.get('reason'), 'cleanup': bool(cleanup)})
    _note_activity(rep, root, now, 'exit_queued')
    return row


# --------------------------------------------------------- event handling --

def _fence_cancel(db, c, cfg, layer, rep, root, bar_ts, now, degraded):
    """Cancel a resting MES/MNQ order at the fence boundary: queue
    the cancel, clear the resting record, and audit it under the
    fence-specific kind. Returns the queued rows (0 or 1)."""
    resting = layer.setdefault('resting', {})
    if root not in resting:
        return []
    reason = 'fence_start_degraded' if degraded else 'fence_start'
    row = _queue_cancel(db, c, cfg, layer, rep, root, now, reason,
                        bar_ts)
    del resting[root]
    _audit(db, c,
           'live_send_fence_cancel_degraded' if degraded
           else 'live_send_fence_cancel',
           now, root,
           {'send_kind': 'cancel', 'signal_id': row['signal_id'],
            'reason': reason, 'bar_ts': bar_ts})
    _note_activity(rep, root, now,
                   'fence_cancel_degraded' if degraded
                   else 'fence_cancel')
    return [row]


def _fence_bar_close(db, c, cfg, layer, rep, root, bar_ts, now):
    """Post-bar fence check: run after ALL of one bar's events for
    a root have been handled. MES/MNQ only — MGC/MCL are never
    fenced, and open positions are unaffected (the machine's
    fence_flatten close events drive their exits)."""
    if root not in FENCE_ROOTS or bar_ts is None:
        return []
    if is_pre_fence_bar(bar_ts):
        # Pre-fence sweep: pull any MES/MNQ order still resting
        # after the 08:15 bar, before the window opens — the
        # machine emits no fence-start void for a pending-only
        # root, so without this the broker-side resting limit
        # order would stay live through the window and could fill
        # at the broker while the modeled book is barred from
        # filling. The cancel queues inside this tick and
        # dispatches right after commit (~08:30 CT), before the
        # Futures Sweep can have any resting order of its own
        # (its entries start 08:45), so the ticker-scoped cancel
        # cannot touch a Sweep order.
        return _fence_cancel(db, c, cfg, layer, rep, root, bar_ts,
                             now, degraded=False)
    if in_fence_window(bar_ts):
        # Degraded path: a resting record surviving into the
        # window means the engine was down across the fence start
        # and the sweep above never ran. Cancel it immediately on
        # this bar — leaving a rogue live order is the worse
        # failure. Unreachable in normal operation.
        return _fence_cancel(db, c, cfg, layer, rep, root, bar_ts,
                             now, degraded=True)
    return []


def handle_event(db, c, cfg, layer, rep, ev, now):
    """Consume ONE HhllArmCBook event inside the caller's
    transaction: queue sends, record skips/holds, and update the
    reporting state. Returns the queued rows for this event."""
    rows = []
    etype = ev.get('type')
    root = ev.get('root')
    if root not in ROOTS:
        return rows
    tick = ROOTS[root][0]
    resting = layer.setdefault('resting', {})
    opened = layer.setdefault('open', {})

    if etype == 'pending_armed':
        if fence_blocks_entry(root, ev.get('bar_ts')):
            _audit(db, c, 'live_send_entry_skipped', now, root,
                   {'send_kind': 'entry', 'ok': False,
                    'reason': 'fence_window', 'bar_ts': ev.get('bar_ts')})
            _note_activity(rep, root, now, 'entry_skipped_fence')
            return rows
        row = _queue_entry(db, c, cfg, layer, rep, root, ev, now)
        if row:
            rows.append(row)
        return rows

    if etype == 'pending_changed':
        cur = resting.get(root)
        if cur is None:
            # Nothing resting (e.g. the arm was a dry-run the layer
            # never tracked, or a restart): treat as a fresh arm.
            if fence_blocks_entry(root, ev.get('bar_ts')):
                _audit(db, c, 'live_send_entry_skipped', now, root,
                       {'send_kind': 'entry', 'ok': False,
                        'reason': 'fence_window',
                        'bar_ts': ev.get('bar_ts')})
                return rows
            row = _queue_entry(db, c, cfg, layer, rep, root, ev, now)
            if row:
                rows.append(row)
            return rows
        moved = (abs((ev.get('entry') or 0) - (cur.get('entry') or 0))
                 >= tick - 1e-12) or \
            (abs((ev.get('stop') or 0) - (cur.get('stop') or 0))
             >= tick - 1e-12)
        if not moved:
            _audit(db, c, 'live_send_hold', now, root,
                   {'send_kind': 'entry', 'ok': True,
                    'reason': 'levels_within_a_tick',
                    'bar_ts': ev.get('bar_ts')})
            _note_activity(rep, root, now, 'hold')
            return rows
        if fence_blocks_entry(root, ev.get('bar_ts')):
            _audit(db, c, 'live_send_entry_skipped', now, root,
                   {'send_kind': 'entry', 'ok': False,
                    'reason': 'fence_window', 'bar_ts': ev.get('bar_ts')})
            return rows
        # Replace: cancel the resting order, then a fresh limit.
        rows.append(_queue_cancel(db, c, cfg, layer, rep, root, now,
                                  'replace', ev.get('bar_ts')))
        row = _queue_entry(db, c, cfg, layer, rep, root, ev, now,
                           replace=True)
        if row:
            rows.append(row)
        _audit(db, c, 'live_send_replace', now, root,
               {'send_kind': 'entry', 'bar_ts': ev.get('bar_ts')})
        return rows

    if etype == 'pending_voided':
        in_fence = root in FENCE_ROOTS \
            and in_fence_window(ev.get('bar_ts'))
        if root in resting:
            if in_fence:
                # Do NOT queue a cancel here: cancels are
                # ticker-scoped at TradersPost, so an in-window
                # cancel could kill a Futures Sweep resting order
                # on this ticker. The record stays in place so
                # the post-bar fence check cancels it as the
                # degraded path (a present record -> degraded
                # cancel wins over suppression).
                pass
            else:
                rows.append(_queue_cancel(
                    db, c, cfg, layer, rep, root, now,
                    ev.get('reason') or 'pending_voided',
                    ev.get('bar_ts')))
                del resting[root]
        elif in_fence:
            # No resting record (the pre-fence sweep already
            # pulled it, or it was never tracked): queueing a bare
            # ticker cancel inside the fence could kill a Futures
            # Sweep order — suppress it and audit the suppression.
            _audit(db, c, 'live_send_fence_cancel_suppressed', now,
                   root, {'send_kind': 'cancel',
                          'reason': ev.get('reason'),
                          'bar_ts': ev.get('bar_ts')})
        _audit(db, c, 'live_send_pending_voided', now, root,
               {'send_kind': 'cancel', 'reason': ev.get('reason'),
                'bar_ts': ev.get('bar_ts')})
        _note_activity(rep, root, now, 'pending_voided')
        return rows

    if etype == 'fill':
        # Modeled fill: the position is treated as open. NO engine
        # stop/target sends — the broker bracket owns those exits.
        resting.pop(root, None)
        opened[root] = {
            'side': ev.get('side'), 'fill': ev.get('fill'),
            'stop': ev.get('stop'), 'target': ev.get('target'),
            'origin': ev.get('origin'), 'entry_bar': ev.get('entry_bar'),
            'bar_ts': ev.get('bar_ts'), 'tdate': ev.get('tdate'),
            'live_send': {'status': 'open_modeled', 'at': now}}
        _audit(db, c, 'live_modeled_fill', now, root,
               {'send_kind': 'fill', 'fill': ev.get('fill'),
                'bar_ts': ev.get('bar_ts')})
        _note_activity(rep, root, now, 'fill')
        return rows

    if etype == 'close':
        reason = ev.get('reason')
        # Reporting only (waiver addendum): book the modeled net.
        rep['closed_count'] = (rep.get('closed_count') or 0) + 1
        rep['cum_pnl'] = round((rep.get('cum_pnl') or 0.0)
                               + (ev.get('net') or 0.0), 2)
        per = rep.setdefault('per_root', {}).setdefault(root, {})
        per['closed'] = (per.get('closed') or 0) + 1
        per['cum_net'] = round((per.get('cum_net') or 0.0)
                               + (ev.get('net') or 0.0), 2)
        was_open = opened.pop(root, None)
        if reason in ('stop', 'target'):
            # The broker bracket owns this exit; the cleanup send
            # covers the case where it somehow did not fire, and a
            # rejection of it is an audit event, not an error.
            rows.append(_queue_exit(db, c, cfg, layer, rep, root, ev,
                                    now, cleanup=True))
        elif reason in ('flatten', 'fence_flatten'):
            rows.append(_queue_exit(db, c, cfg, layer, rep, root, ev,
                                    now))
            if root in resting:
                rows.append(_queue_cancel(db, c, cfg, layer, rep, root,
                                          now, reason,
                                          ev.get('bar_ts')))
                del resting[root]
        elif reason == 'invalidate':
            rows.append(_queue_exit(db, c, cfg, layer, rep, root, ev,
                                    now))
        else:
            rows.append(_queue_exit(db, c, cfg, layer, rep, root, ev,
                                    now))
        _audit(db, c, 'live_modeled_close', now, root,
               {'send_kind': 'exit', 'reason': reason,
                'net': ev.get('net'), 'was_modeled_open': bool(was_open)})
        _note_activity(rep, root, now, 'close:%s' % reason)
        return rows

    return rows


def handle_events(db, c, cfg, events, now):
    """Consume a batch of book events in the caller's transaction,
    persisting the send-layer + reporting state. Returns the number
    of send rows queued. Events are consumed in (root, bar) groups
    so the post-bar fence check (_fence_bar_close) runs once per
    bar, after that bar's events for the root are handled."""
    layer = _layer_state(db, c)
    rep = _reporting(db, c)
    queued = 0
    evs = list(events)
    i = 0
    while i < len(evs):
        root = evs[i].get('root')
        bar_ts = evs[i].get('bar_ts')
        j = i
        while j < len(evs) and evs[j].get('root') == root \
                and evs[j].get('bar_ts') == bar_ts:
            queued += len(handle_event(db, c, cfg, layer, rep,
                                       evs[j], now))
            j += 1
        queued += len(_fence_bar_close(db, c, cfg, layer, rep, root,
                                       bar_ts, now))
        i = j
    rep['updated_at'] = now
    db.put(c, SEND_LAYER_KEY, layer)
    db.put(c, LIVE_STATE_KEY, rep)
    return queued


# ------------------------------------------------------------------- scan --

def scan(db, c, cfg, now=None):
    """One engine pass (the pre-ICT unit's transaction): load the
    book state, poll new 1-minute bars per root via
    futures_shadow_common.poll_bars, feed the book, persist state,
    and queue sends + audit from the returned events. Dispatch
    happens after commit (dispatch_live_sends)."""
    now = now or time.time()
    if not getattr(cfg, 'hhll_arm_c_enabled', True):
        return {'ran': False, 'reason': 'disabled'}
    book = HhllArmCBook.from_state(db.get(c, STATE_KEY))
    cursors = db.get(c, CURSOR_KEY, {})
    if not isinstance(cursors, dict):
        cursors = {}
    events = []
    fed = 0
    for root in ROOTS:
        alias = ALIASES[root]
        bars, _gap = poll_bars(db, c, alias, root, cursors.get(root))
        if bars:
            events.extend(book.on_bars1m(alias, bars))
            cursors[root] = bars[-1]['ts']
            fed += len(bars)
    db.put(c, STATE_KEY, book.to_state())
    db.put(c, CURSOR_KEY, cursors)
    queued = handle_events(db, c, cfg, events, now)
    rep = _reporting(db, c)
    db.put(c, 'health:hhll_arm_c_live', {
        'name': 'hhll_arm_c_live',
        'status': 'ok',
        'detail': 'Arm C %s: %d sends, %d closed, modeled cum $%.2f'
                  % ('ARMED' if sends_armed(cfg) else 'dry-run (flag off)',
                     rep.get('sent_count') or 0,
                     rep.get('closed_count') or 0,
                     rep.get('cum_pnl') or 0.0),
        'checked_at': now,
        'sent_count': rep.get('sent_count') or 0,
        'closed_count': rep.get('closed_count') or 0,
        'cum_pnl': rep.get('cum_pnl') or 0.0,
        'sends_enabled': sends_armed(cfg)})
    return {'ran': True, 'fed': fed, 'events': len(events),
            'queued': queued, 'armed': sends_armed(cfg)}


# --------------------------------------------------------------- dispatch --

def _finish_send_row(db, row, ok, detail, **extra):
    try:
        with db.tx() as c:
            cur = db.get(c, SEND_OUTBOX_PREFIX + row['signal_id'])
            if isinstance(cur, dict):
                cur = dict(cur)
                cur.update(status='done', ok=bool(ok),
                           detail=str(detail)[:300],
                           dispatched_at=time.time(), **extra)
                db.put(c, SEND_OUTBOX_PREFIX + row['signal_id'], cur)
    except Exception:
        pass


def _record_dispatch(db, row, ok, detail, now, cleanup_rejected=False):
    """Stamp the outcome on the send-layer position record, the
    reporting state, and the book's event stream (own transaction,
    post-commit dispatch bookkeeping)."""
    try:
        with db.tx() as c:
            layer = _layer_state(db, c)
            rep = _reporting(db, c)
            root = row.get('root')
            rec = (layer.get('resting') or {}).get(root) or \
                (layer.get('open') or {}).get(root)
            if isinstance(rec, dict):
                live = dict(rec.get('live_send') or {})
                live.update({'status': 'sent' if ok else 'failed',
                             'detail': str(detail)[:300],
                             'dispatched_at': now,
                             'kind': row.get('kind')})
                rec['live_send'] = live
            if ok:
                rep['sent_count'] = (rep.get('sent_count') or 0) + 1
                day = datetime.fromtimestamp(now, CT).date().isoformat()
                by_date = rep.setdefault('sends_by_date', {})
                by_date[day] = (by_date.get(day) or 0) + 1
            rep['updated_at'] = now
            db.put(c, SEND_LAYER_KEY, layer)
            db.put(c, LIVE_STATE_KEY, rep)
            kind = 'cleanup_rejected' if cleanup_rejected else \
                'live_send_%s' % row.get('kind')
            _audit(db, c, kind, now, root,
                   {'send_kind': row.get('kind'), 'ok': bool(ok),
                    'detail': str(detail)[:300],
                    'signal_id': row.get('signal_id'),
                    'reason': row.get('reason'),
                    'cleanup_rejected': bool(cleanup_rejected)})
    except Exception:
        pass


def dispatch_live_sends(cfg, db, limit=50):
    """Dispatch queued Arm C live sends. Call OUTSIDE any DB
    transaction — engine.py calls this right after the tick
    commits, beside the existing dispatches. Inert (returns 0,
    reads nothing) unless the book is armed: dry-run rows are
    never touched here."""
    if not sends_armed(cfg):
        return 0
    try:
        with db.tx() as c:
            rows = db.prefix(c, SEND_OUTBOX_PREFIX)
    except Exception:
        return 0
    pending = [r for r in rows.values()
               if isinstance(r, dict) and r.get('status') == 'queued']
    pending.sort(key=lambda r: (r.get('queued_at') or 0,
                                r.get('seq') or 0))
    done = 0
    for row in pending[:limit]:
        try:
            _dispatch_one_send(cfg, db, row)
        except Exception as e:
            _finish_send_row(db, row, False,
                             'dispatch error: %s: %s'
                             % (type(e).__name__, str(e)[:200]))
        done += 1
    return done


def _dispatch_one_send(cfg, db, row):
    from . import traderspost
    now = time.time()
    root = row.get('root', '')
    url = webhook_url(cfg)
    if not url:
        # Fail closed: Arm C must never fall back to the shared
        # route — its sends belong to its dedicated strategy only.
        msg = 'Arm C webhook URL not configured; not sending'
        _record_dispatch(db, row, False, msg, now)
        _finish_send_row(db, row, False, msg)
        _queue_live_card(db, cfg, row, False, msg, now)
        return
    kind = row.get('kind')
    if kind == 'entry':
        ok, msg = traderspost.send_signal(
            cfg, db, row.get('trade') or {}, gate=True, webhook_url=url)
        _record_dispatch(db, row, ok, msg, now)
        _finish_send_row(db, row, ok, msg)
        _queue_live_card(db, cfg, row, ok, msg, now)
        return
    if kind == 'cancel':
        ok, msg = traderspost.send_cancel_signal(
            cfg, db, ALIASES.get(root, root), ref=row.get('ref'),
            gate=True, webhook_url=url)
        _record_dispatch(db, row, ok, msg, now)
        _finish_send_row(db, row, ok, msg)
        _queue_live_card(db, cfg, row, ok, msg, now)
        return
    # close / cleanup_close: exit + cancel:true, explicit quantity 1.
    ok, msg = traderspost.send_close_signal(
        cfg, db, ALIASES.get(root, root), ref=row.get('ref'),
        gate=True, webhook_url=url, quantity=SEND_QTY)
    if kind == 'cleanup_close' and not ok:
        # A rejected cleanup almost certainly means the broker
        # bracket already fired (nothing to exit): an AUDIT event,
        # not an error (spec send-path step 9).
        _record_dispatch(db, row, False, msg, now, cleanup_rejected=True)
        _finish_send_row(db, row, False, msg, cleanup_rejected=True)
        _queue_live_card(db, cfg, row, False,
                         'cleanup rejected (audit): %s' % msg, now)
        return
    _record_dispatch(db, row, ok, msg, now)
    _finish_send_row(db, row, ok, msg)
    _queue_live_card(db, cfg, row, ok, msg, now)


# ------------------------------------------------------------------ cards --

def _money(v):
    if v is None:
        return '—'
    return '+$%.2f' % v if v >= 0 else '-$%.2f' % abs(v)


def _fmt_num(v, digits=2):
    try:
        return '%.*f' % (digits, float(v))
    except (TypeError, ValueError):
        return '—'


def _ct_stamp(ts):
    try:
        return datetime.fromtimestamp(float(ts), CT).strftime('%a %H:%M CT')
    except (TypeError, ValueError, OverflowError, OSError):
        return '?'


def _side_label(side):
    return 'LONG' if side in (1, 'long') else 'SHORT'


def format_live_entry_message(payload):
    ok = bool(payload.get('ok'))
    trade = payload.get('trade') or {}
    lines = [
        '🔴 **LIVE ORDER SENT — HH/LL ARM C ENTRY**' if ok else
        '⚠️ **LIVE ORDER FAILED — HH/LL ARM C ENTRY**',
        '%s %s · 1 micro · limit entry%s' % (
            _side_label(trade.get('side')), payload.get('root', '?'),
            ' (replace)' if payload.get('replace') else ''),
        'Limit `$%s` · Stop `$%s` · Target `$%s`' % (
            _fmt_num(trade.get('entry')), _fmt_num(trade.get('stop')),
            _fmt_num(trade.get('target'))),
        'Sent via TradersPost → Tradeify/Tradovate · %s'
        % _ct_stamp(payload.get('sent_at')),
    ]
    if not ok:
        lines.append('Failure: %s' % (payload.get('detail') or 'unknown'))
    lines.append('_Live order — HH/LL Arm C (fenced book). Compass '
                 'has no fill-confirmation loop; fills show at '
                 'Tradovate._')
    return {'content': '\n'.join(lines)[:1900],
            'username': 'HH/LL Arm C Live',
            'allowed_mentions': {'parse': []}}


def format_live_cancel_message(payload):
    ok = bool(payload.get('ok'))
    lines = [
        '🔴 **LIVE ORDER SENT — HH/LL ARM C CANCEL**' if ok else
        '⚠️ **LIVE ORDER FAILED — HH/LL ARM C CANCEL**',
        '%s · cancel all open orders · reason: %s' % (
            payload.get('root', '?'), payload.get('reason') or '?'),
        'Sent via TradersPost → Tradeify/Tradovate · %s'
        % _ct_stamp(payload.get('sent_at')),
    ]
    if not ok:
        lines.append('Failure: %s' % (payload.get('detail') or 'unknown'))
    return {'content': '\n'.join(lines)[:1900],
            'username': 'HH/LL Arm C Live',
            'allowed_mentions': {'parse': []}}


def format_live_exit_message(payload):
    ok = bool(payload.get('ok'))
    kind = payload.get('kind')
    title = 'FLATTEN' if payload.get('reason') in ('flatten',
                                                   'fence_flatten') \
        else 'EXIT'
    lines = [
        '🔴 **LIVE ORDER SENT — HH/LL ARM C %s**' % title if ok else
        '⚠️ **LIVE ORDER FAILED — HH/LL ARM C %s**' % title,
        '%s · reason: %s · quantity 1%s' % (
            payload.get('root', '?'), payload.get('reason') or '?',
            ' · cleanup' if kind == 'cleanup_close' else ''),
        'Modeled exit `$%s` · modeled P&L **%s**' % (
            _fmt_num(payload.get('exit_fill')), _money(payload.get('net'))),
        'Sent via TradersPost → Tradeify/Tradovate · %s'
        % _ct_stamp(payload.get('sent_at')),
    ]
    if not ok:
        lines.append('Failure: %s' % (payload.get('detail') or 'unknown'))
    lines.append('_Live exit — HH/LL Arm C (fenced book)._')
    return {'content': '\n'.join(lines)[:1900],
            'username': 'HH/LL Arm C Live',
            'allowed_mentions': {'parse': []}}


FORMATTERS = {'entry': format_live_entry_message,
              'cancel': format_live_cancel_message,
              'close': format_live_exit_message,
              'cleanup_close': format_live_exit_message}


def _queue_live_card(db, cfg, row, ok, detail, now):
    """Queue the loud LIVE card for one attempted dispatch (sent
    or failed). Strictly a notification: fully exception-isolated,
    so a queue failure can never change the send outcome."""
    try:
        from .store import hhll_arm_c_push_outbox
        payload = {'type': row.get('kind'), 'root': row.get('root'),
                   'bar_ts': int(now), 'sent_at': now,
                   'ok': bool(ok), 'detail': str(detail)[:300],
                   'reason': row.get('reason'),
                   'replace': row.get('replace'),
                   'kind': row.get('kind'),
                   'trade': row.get('trade'),
                   'net': row.get('net'),
                   'exit_fill': row.get('exit_fill')}
        row_id = identity('hhll-arm-c-push-v1', row.get('signal_id', ''),
                          row.get('kind', ''), int(now))
        with db.tx() as c:
            c.execute(db.insert(hhll_arm_c_push_outbox).values(
                id=row_id, status='pending', created=now,
                payload=payload, delivery={'attempts': 0})
                .on_conflict_do_nothing(index_elements=['id']))
    except Exception:
        pass


def push_destination(cfg):
    from .alert_routes import destination
    url, mode = destination(cfg, 'futures')
    return (url if url else None), mode


def deliver_one_push(db, client, url, now=None,
                     max_attempts=MAX_PUSH_ATTEMPTS):
    """Attempt one pending LIVE card (futures_sweep drainer
    semantics: never strands a row in 'sending', never raises)."""
    import re

    from .store import hhll_arm_c_push_outbox as outbox
    if not url or not re.fullmatch(
            r'https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_.-]+',
            url):
        return False
    now = time.time() if now is None else now
    with db.tx() as c:
        row = c.execute(select(outbox)
                        .where(outbox.c.status == 'pending')
                        .order_by(outbox.c.created).limit(1)
                        ).mappings().first()
        if not row:
            return False
        d = dict(row['delivery'])
        if d.get('next_attempt') and now < d['next_attempt']:
            return False
        d['attempts'] = d.get('attempts', 0) + 1
        c.execute(update(outbox)
                  .where(outbox.c.id == row['id'])
                  .values(status='sending', delivery=d))
        job = dict(row, delivery=d)
    status = 'failed'
    try:
        formatter = FORMATTERS[job['payload'].get('type')]
        resp = client.post(url, params={'wait': 'true'},
                           json=formatter(job['payload']))
        if 200 <= resp.status_code < 300:
            status = 'delivered'
        elif resp.status_code == 429:
            status = 'pending'
            try:
                delay = max(1, min(3600, float(
                    resp.json().get('retry_after', 30))))
            except Exception:
                delay = 30
            job['delivery']['next_attempt'] = now + delay
        elif resp.status_code >= 500:
            status = 'pending'
            job['delivery']['next_attempt'] = now + 30
    except httpx.HTTPError:
        status = 'pending'
        job['delivery']['next_attempt'] = now + 30
    except Exception as e:
        job['delivery']['error'] = '%s: %s' % (type(e).__name__,
                                               str(e)[:200])
    if status == 'pending' \
            and job['delivery'].get('attempts', 0) >= max_attempts:
        status = 'failed'
    with db.tx() as c:
        c.execute(update(outbox)
                  .where(outbox.c.id == job['id'])
                  .values(status=status, delivery=job['delivery']))
    if status == 'delivered':
        db.health(PUSH_KIND, 'delivered',
                  'HH/LL Arm C LIVE card confirmed by Discord', now)
    elif status == 'failed':
        db.health(PUSH_KIND, 'error',
                  'LIVE card delivery failed: %s'
                  % job['delivery'].get('error', 'attempts exhausted'))
    return True


async def run_push(db, cfg):
    """Drainer loop for the LIVE cards (own outbox, futures route
    destination). Never raises out of the loop."""
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        while True:
            try:
                if bool(getattr(cfg, 'hhll_arm_c_enabled', True)):
                    url, mode = push_destination(cfg)
                    if url:
                        await asyncio.to_thread(deliver_one_push, db,
                                                client, url)
                    else:
                        db.health(PUSH_KIND, 'not_configured',
                                  'futures route has no webhook; '
                                  'LIVE cards stay queued')
            except asyncio.CancelledError:
                raise
            except Exception as e:
                try:
                    db.health(PUSH_KIND, 'error', type(e).__name__)
                except Exception:
                    pass
                logging.getLogger('uvicorn.error').exception(
                    'hhll_arm_c: LIVE card drain failed')
            await asyncio.sleep(2)
