"""Futures Sweep (ORB HUD) — forward shadow (2026-11-16, Josh).

Paper / measurement scope ONLY: no orders, no live sends, nothing to
TradersPost or any broker. The TradersPost subscription stays
disabled and the survivor live gate is untouched by this module.
The one outward surface is display-only shadow alerts to the futures
Discord channel (own outbox, own drainer, the stock_sweeps /
connors_ssc pattern).

LIVE-SEND OVERRIDE (2026-12-16, Josh — the paragraph above is
amended for ONE configuration of this book only): Josh explicitly
overrode the never-live verdict gate to send the UNLIMITED
configuration's MES/MNQ/MYM episodes to TradersPost (2 micros each)
before the frozen verdict is met. The send path is the "Live sends"
section at the end of this module, gated on its own flag
(FUTURES_SWEEP_SENDS_ENABLED, default OFF, independent of
TRADERSPOST_SENDS_ENABLED): with the flag off — the shipped state —
this module remains exactly the paper shadow described above, with
zero sends and zero behavioural change. The override record, its
terms, the $1,500 book-level kill switch, and the stated limitation
(no fill-confirmation loop; the guard runs on modeled P&L) live in
files/futures-sweep-live-send-override-2026-12-16.md. The shadow
book's scoring, semantics, and verdict clock are unchanged by the
send path.

This module shadow-fires Josh's Futures_ORB.txt ("Opening Range
Sweep & Reclaim [Manual Trading HUD v3.4]") on the 8 micro roots of
the 2026-11-12 futures sweep gauntlet, exactly as frozen in the
forward shadow registration
(files/futures-sweep-forward-shadow-registration-2026-11-16.md):

- Book (frozen): MES, MNQ, MYM, MGC, MCL, M2K, M6E, M6A — 1 contract
  each, scored per root, tick size / tick value / commissions as the
  Nov 12 gauntlet panel (panel columns govern).
- Semantics: the HUD as written, on 5-minute bars — OR 09:30-09:45
  ET; sweep & reclaim entries 09:45-11:30 ET under the shared core's
  frozen porting semantics (extension filter probe <= 1.0 x OR
  range; stop = signal-bar extreme -/+ 2 ticks; target = 1.5R); ONE
  trade per root per day (the first reclaim signal is the day's only
  trade); exits evaluated only on bars after the entry bar, TARGET
  checked before STOP (the HUD tracking blocks' order); flatten at
  the 11:30 bar's close. The state machine below (SweepMachine via
  new_state/on_bar) is an incremental port of the cutoff-extension
  harness (hidden_files/futures-orb-cutoff-extension-2026-11-16/
  engine_hud.py) at the 690 (11:30 ET) cell.
- Amendment (2026-11-16 16:00 CT, Josh): a SECOND configuration of
  the same detector is tracked in parallel — the identical HUD with
  the one-trade-per-day limit REMOVED (re-entry on later reclaim
  signals after any exit, unlimited per day, no loss lockout;
  everything else unchanged). It is a configuration flag
  (one_per_day) on this same machine, not a second detector: with
  the limit removed, sweep tracking runs on every trade-window bar
  (the HUD tracking block has no position gate, so the peak/trough
  keep updating while a position is open) and an entry consumes the
  taken side's swept flag only (the HUD's literal reset; the
  peak/trough persist). The as-written book remains the only
  alerting book; the unlimited configuration is scored silently in
  the same episode ledger (payload config = 'unlimited'), reported
  alongside per root, and the verdict clock/limbs apply to it
  independently per root.
- Amendment (2026-11-18, Josh — "unpause both as shadows"): a THIRD
  configuration, 'mgc_extended' — the identical HUD on MGC ONLY with
  the entry cutoff extended to 15:45 ET (EXT_CUTOFF), the one cell
  that passed all five limbs of the cutoff-extension test
  (files/futures-orb-cutoff-extension-2026-11-16.md: n=209, net
  +$2,106.84, PF 1.237, placebo 99.5, stress +$1,902.84). Frozen in
  files/futures-sweep-mgc-extended-forward-shadow-registration-
  2026-11-18.md. It differs from as_written ONLY in the machine's
  cutoff (a per-state field) and its root set; it alerts to the
  futures channel like the as-written book (labeled MGC EXTENDED),
  is scored in the same ledger (payload config = 'mgc_extended'),
  carries its own first-session record and verdict clock
  (>= 12 weeks AND >= 50 forward trades; net > 0, PF > 1.0,
  stress > 0), and — like everything in this module — places no
  orders and sends nothing anywhere. Parity gate: the machine at
  cutoff 945 reproduces the extension harness's MGC@945 trade list
  exactly (test_futures_sweep.py).
- Scoring: the gauntlet's accounting — entry fill = signal close
  +/- 1 tick adverse; stop fill = level -/+ 2 ticks adverse; target
  and flatten fills at the level / close exactly; $0.62 per contract
  per side. Alongside each trade's net, the -/+4-tick p90 stress
  repricing (an extra 2 ticks against every stop exit) is carried,
  so the forward book is judged on the same stress basis as the
  backtest.
- Parity gate (test_futures_sweep.py): the machine reproduces the
  extension harness's 11:30 HUD cells exactly for all 8 roots over
  the gauntlet panel (2025-10-27 -> 2026-10-26); the unlimited
  configuration is verified against its own baseline cell when
  available, and otherwise programmatically (every unlimited entry
  is a gauntlet signal; the unlimited trade set is a superset of
  the as-written book's).
- Sample rule: episodes form only from bars that complete after the
  deployed shadow's bootstrap watermark (the stock_sweeps / SH-SPY
  bootstrap pattern); the first eligible session is the first
  session whose 09:30 ET bar the shadow itself feeds, recorded in
  the state summary. No backfill.

Wiring: the driver is an engine pre-ICT unit (its own transaction
via Engine._pre_ict_unit, the 2026-11-15 isolation pattern); the
alert drainer is a standalone loop spawned in app.py. Neither can
throw into the engine tick. Bars come from the production futures
bar stores via futures_shadow_common.poll_bars (bar_window first,
bar-events backfill), aggregated to 5-minute ET buckets here.
"""
import asyncio
import logging
import time
import uuid
from datetime import date as _date, datetime, time as _time
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select, update

from .futures_shadow_common import book_stats, poll_bars
from .market import NY
from .store import identity, events
from .store import futures_sweep_episodes as episodes
from .store import futures_sweep_push_outbox

VERSION = 'futures-sweep-v1'
KIND = 'futures_sweep'
STATE_KEY = 'futures_sweep:state'
MACHINE_PREFIX = 'futures_sweep:machine:'

FEE_SIDE = 0.62       # per contract per side (the file's commission)
RR = 1.5              # target = 1.5 x risk from the signal close
EXT_MULT = 1.0        # trend-extension filter: probe <= 1.0 x OR range
OR_LO, OR_HI = 570, 585        # OR bars start 09:30 <= start < 09:45 ET
TW_LO = 585                    # trade-window bars start >= 09:45 ET
CUTOFF = 690                   # 11:30 ET: last entry bar starts < 690;
                               # the 690 bar is bracket-then-flatten
FEED_HI = 720                  # buckets fed up to 12:00 ET (the first
                               # bucket past the cutoff triggers the
                               # fallback flatten when 11:30 is missing)
EXT_CUTOFF = 945               # 15:45 ET: the MGC extended
                               # configuration's entry cutoff (the
                               # 945 bar is bracket-then-flatten)
EXT_FEED_HI = 975              # buckets fed up to 16:15 ET for the
                               # extended configuration (fallback
                               # trigger past the 15:45 cutoff)

# The frozen book: root -> (tick, tick value) as encoded in the
# gauntlet panel parquets (panel columns govern). Alias = root + '.c.0'.
PANEL = {
    'MES': (0.25, 1.25), 'MNQ': (0.25, 0.50), 'MYM': (1.0, 0.50),
    'MGC': (0.10, 1.00), 'MCL': (0.01, 1.00), 'M2K': (0.10, 0.50),
    'M6E': (0.0001, 1.25), 'M6A': (0.0001, 1.00),
}
ROOTS = ['MES', 'MNQ', 'MYM', 'MGC', 'MCL', 'M2K', 'M6E', 'M6A']

# The configurations of the same detector. CONFIGS keeps the
# original (name, one_per_day) pairs of the two book-wide
# configurations; CONFIG_DEFS is the full registry — each def carries
# its entry cutoff and its root set (None = the whole book).
# 'as_written' and 'mgc_extended' alert; 'unlimited' is scored
# silently in the same ledger.
CONFIGS = (('as_written', True), ('unlimited', False))
CONFIG_DEFS = (
    {'name': 'as_written', 'one_per_day': True, 'cutoff': CUTOFF,
     'roots': None},
    {'name': 'unlimited', 'one_per_day': False, 'cutoff': CUTOFF,
     'roots': None},
    {'name': 'mgc_extended', 'one_per_day': True, 'cutoff': EXT_CUTOFF,
     'roots': ('MGC',)},
)
CONFIG_NAMES = [d['name'] for d in CONFIG_DEFS]
ALERTING_CONFIGS = ('as_written', 'mgc_extended')


def _config_def(name):
    for d in CONFIG_DEFS:
        if d['name'] == name:
            return d
    return CONFIG_DEFS[0]


def _configs_for(root):
    return [d for d in CONFIG_DEFS
            if d['roots'] is None or root in d['roots']]


def _cutoff_label(cutoff):
    return '%d:%02d ET' % (cutoff // 60, cutoff % 60)


def alias_for(root):
    return root + '.c.0'


def stress_of(net, reason, tick, mult):
    """The gauntlet's p90 stress repricing: stop fills repriced a
    further 2 ticks adverse (level -/+ 4 ticks in total)."""
    return net - (2 * tick * mult if reason == 'stop' else 0.0)


# ---------------------------------------------------------------------------
# The strategy machine: an incremental port of the extension harness's
# first_signal + walk_trade (engine_hud.py) at cutoff 690. State is a
# plain JSON dict so it persists across ticks and restarts; bars must
# be fed strictly in (date, minute) order, each exactly once. Events
# returned per bar: entry / close dicts carrying the harness's own
# accounting (entry_fill / exit_fill / reason / net / stress_net).
# The state's one_per_day flag selects the configuration: True = the
# as-written book; False = the amendment's unlimited configuration
# (the same detector with the daily limit removed).

def new_state(root, one_per_day=True, cutoff=CUTOFF,
              or_lo=None, or_hi=None, tw_lo=None):
    tick, tickval = PANEL[root]
    return {
        'root': root, 'tick': tick, 'tickval': tickval,
        'one_per_day': one_per_day, 'cutoff': cutoff,
        # The session-window parameters ride in the state (the
        # futures_sweep_overnight transplant carries its own CT
        # window); states written before this field existed — and
        # every parent-book state — read back the module defaults
        # via on_bar's .get fallbacks, byte-identically.
        'or_lo': OR_LO if or_lo is None else or_lo,
        'or_hi': OR_HI if or_hi is None else or_hi,
        'tw_lo': TW_LO if tw_lo is None else tw_lo,
        'fed_any': False, 'cur_date': None, 'bar_index': -1,
        'or_high': None, 'or_low': None,
        'swept_high': False, 'swept_low': False,
        'peak': None, 'trough': None,
        'prev_high': None, 'prev_low': None,
        'trade_taken': False, 'pos': None,
        'last_le_close': None, 'last_le_idx': None,
    }


def _close(st, pos, exit_date, exit_idx, exit_fill, reason, events):
    mult = st['tickval'] / st['tick']
    net = pos['side'] * (exit_fill - pos['entry_fill']) * mult - 2 * FEE_SIDE
    ev = {'type': 'close', 'reason': reason,
          'entry_date': pos['entry_date'], 'exit_date': exit_date,
          'side': pos['side'], 'net': net,
          'stress_net': stress_of(net, reason, st['tick'], mult),
          'entry_idx': pos['entry_idx'], 'exit_idx': exit_idx,
          'entry_fill': pos['entry_fill'], 'exit_fill': exit_fill,
          'entry_close': pos['entry_close'], 'stop': pos['stop'],
          'target': pos['target'], 'entry_minute': pos['entry_minute']}
    events.append(ev)
    st['pos'] = None
    return ev


def _fallback_close(st, events):
    """The harness walk's fallback: no bracket hit and no usable
    cutoff bar — exit at the close of the last bar starting <= the
    cutoff (which may be the entry bar itself)."""
    pos = st['pos']
    if pos is None:
        return None
    return _close(st, pos, st['cur_date'], st['last_le_idx'],
                  st['last_le_close'], 'flatten_fallback', events)


def _reset_day(st, date):
    st['cur_date'] = date
    st['fed_any'] = True
    st['bar_index'] = -1
    st['or_high'] = st['or_low'] = None
    st['swept_high'] = st['swept_low'] = False
    st['peak'] = st['trough'] = None
    st['prev_high'] = st['prev_low'] = None
    st['trade_taken'] = False
    st['last_le_close'] = st['last_le_idx'] = None


def on_bar(st, date, minute, o, h, l, c):
    """Feed one completed 5-minute bar (ET session date + start
    minute); returns the bar's events. Mirrors engine_hud.py: OR
    capture, sweep tracking before signals on the same bar (the peak
    includes the signal bar), long block first on a both-side bar,
    one trade per day, bracket walk on bars strictly after the entry
    bar with TARGET checked before STOP, bracket-then-flatten on the
    cutoff bar, fallback at the last <= cutoff close."""
    events = []
    cutoff = st.get('cutoff') or CUTOFF
    or_lo = st.get('or_lo', OR_LO)
    or_hi = st.get('or_hi', OR_HI)
    tw_lo = st.get('tw_lo', TW_LO)
    if st['cur_date'] != date:
        # A new session's first bar resolves any position the prior
        # session left open (its fallback flatten), then resets.
        if st['pos'] is not None:
            _fallback_close(st, events)
        _reset_day(st, date)
    st['bar_index'] += 1
    i = st['bar_index']

    if minute > cutoff:
        # The walk never evaluates bars past the cutoff; the first
        # such bar settles an open position at the fallback close.
        if st['pos'] is not None:
            _fallback_close(st, events)
        return events

    st['last_le_close'] = c
    st['last_le_idx'] = i

    if or_lo <= minute < or_hi:
        if st['or_high'] is None:
            st['or_high'], st['or_low'] = h, l
        else:
            st['or_high'] = max(st['or_high'], h)
            st['or_low'] = min(st['or_low'], l)
    elif minute >= tw_lo:
        # Sweep tracking, before the signal check on the same bar
        # (the peak/trough include the signal bar). The as-written
        # book stops tracking once its trade is taken (the HUD's
        # tradeTakenToday gate); the unlimited configuration tracks
        # on every trade-window bar — the HUD tracking block has no
        # position gate, so the peak/trough keep updating while a
        # position is open.
        if st['or_high'] is not None \
                and (not st['one_per_day'] or not st['trade_taken']):
            if h > st['or_high']:
                st['swept_high'] = True
                st['peak'] = h if st['peak'] is None \
                    else max(st['peak'], h)
            if l < st['or_low']:
                st['swept_low'] = True
                st['trough'] = l if st['trough'] is None \
                    else min(st['trough'], l)
        pos = st['pos']
        if pos is None and minute < cutoff \
                and st['or_high'] is not None \
                and (not st['one_per_day'] or not st['trade_taken']):
            rng_range = st['or_high'] - st['or_low']
            bull = (st['swept_low'] and st['trough'] is not None
                    and st['trough'] >= st['or_low'] - EXT_MULT * rng_range
                    and c > st['or_low']
                    and (o <= st['or_low']
                         or (st['prev_low'] is not None
                             and st['prev_low'] < st['or_low'])))
            bear = (st['swept_high'] and st['peak'] is not None
                    and st['peak'] <= st['or_high'] + EXT_MULT * rng_range
                    and c < st['or_high']
                    and (o >= st['or_high']
                         or (st['prev_high'] is not None
                             and st['prev_high'] > st['or_high'])))
            if bull or bear:
                side = 1 if bull else -1
                tick = st['tick']
                if side > 0:
                    stop = l - 2 * tick
                    target = c + RR * (c - stop)
                    entry_fill = c + tick
                else:
                    stop = h + 2 * tick
                    target = c - RR * (stop - c)
                    entry_fill = c - tick
                st['pos'] = {
                    'side': side, 'entry_idx': i, 'entry_date': date,
                    'entry_minute': minute, 'entry_close': c,
                    'entry_fill': entry_fill, 'stop': stop,
                    'target': target}
                st['trade_taken'] = True
                # The HUD consumes the taken side's swept flag on
                # entry; the peak/trough persist. (Unobservable in
                # the as-written book, whose day is over; it is the
                # unlimited configuration's re-entry state.)
                if side > 0:
                    st['swept_low'] = False
                else:
                    st['swept_high'] = False
                events.append({
                    'type': 'entry', 'side': side, 'date': date,
                    'minute': minute, 'entry_idx': i,
                    'entry_close': c, 'entry_fill': entry_fill,
                    'stop': stop, 'target': target,
                    'or_high': st['or_high'], 'or_low': st['or_low']})
        elif pos is not None and i > pos['entry_idx']:
            # Bracket walk (HUD order: target before stop); on the
            # cutoff bar the bracket is evaluated first, then the
            # position flattens at that bar's close.
            side = pos['side']
            if side > 0:
                if h >= pos['target']:
                    _close(st, pos, date, i, pos['target'], 'target',
                           events)
                elif l <= pos['stop']:
                    _close(st, pos, date, i,
                           pos['stop'] - 2 * st['tick'], 'stop', events)
                elif minute == cutoff:
                    _close(st, pos, date, i, c, 'flatten', events)
            else:
                if l <= pos['target']:
                    _close(st, pos, date, i, pos['target'], 'target',
                           events)
                elif h >= pos['stop']:
                    _close(st, pos, date, i,
                           pos['stop'] + 2 * st['tick'], 'stop', events)
                elif minute == cutoff:
                    _close(st, pos, date, i, c, 'flatten', events)

    st['prev_high'], st['prev_low'] = h, l
    return events


def liquidate_window_end(st):
    """Batch/parity use only — live operation has no window end: a
    position still open after the final fed bar resolves at the
    harness walk's fallback (the last <= cutoff close). Returns the
    close event or None when flat."""
    if st['pos'] is None:
        return None
    events = []
    _fallback_close(st, events)
    return events[0] if events else None


def run_bars(bars, root, one_per_day=True, cutoff=CUTOFF):
    """Batch driver over an ascending bar sequence of dicts with
    date/minute/o/h/l/c — the parity harness shape (the panel day
    lists, bars starting 09:30 through the afternoon; the machine
    itself enforces the window). Returns (trades, events): trades
    are the close events in harness trade-tuple shape."""
    st = new_state(root, one_per_day, cutoff)
    trades, events = [], []
    for b in bars:
        evs = on_bar(st, b['date'], b['minute'], b['o'], b['h'],
                     b['l'], b['c'])
        events.extend(evs)
        trades.extend(e for e in evs if e['type'] == 'close')
    ev = liquidate_window_end(st)
    if ev is not None:
        events.append(ev)
        trades.append(ev)
    return trades, events


# ---------------------------------------------------------------------------
# Live 5-minute aggregation from the production 1-minute futures bar
# stores (futures_shadow_common.poll_bars). Mirrors the gauntlet
# panel aggregation: ET-clock buckets (bucket start = bar time),
# o/h/l/c = first/max/min/last of the minutes present; a bucket with
# no minutes does not exist. Only the morning window is kept: OR
# through the first buckets past the 11:30 cutoff (the fallback
# trigger).

def bucket_start_ts(date_str, minute, tz=NY):
    d = _date.fromisoformat(date_str)
    return datetime.combine(d, _time(minute // 60, minute % 60),
                            tzinfo=tz).timestamp()


def aggregate_buckets(bars, feed_hi=FEED_HI, tz=NY, lo=None):
    """bars: ascending 1-minute dicts {ts,o,h,l,c,v} (poll_bars
    shape). Returns ascending 5-min bucket dicts {date, minute, o,
    h, l, c, start_ts} for start minutes lo..feed_hi on the tz
    clock (defaults: ET start minutes 570..FEED_HI; a root running
    the extended configuration passes EXT_FEED_HI so its afternoon
    buckets exist; the overnight transplant passes its CT window
    and tz=CT)."""
    if lo is None:
        lo = OR_LO
    buckets = {}
    for b in bars:
        dt = datetime.fromtimestamp(b['ts'], tz)
        mins = dt.hour * 60 + dt.minute
        bmin = (mins // 5) * 5
        if not (lo <= bmin <= feed_hi):
            continue
        key = (dt.date().isoformat(), bmin)
        cur = buckets.get(key)
        if cur is None:
            buckets[key] = {'date': key[0], 'minute': bmin, 'o': b['o'],
                            'h': b['h'], 'l': b['l'], 'c': b['c'],
                            'first_ts': b['ts'], 'last_ts': b['ts']}
        else:
            if b['ts'] < cur['first_ts']:
                cur['o'] = b['o']
                cur['first_ts'] = b['ts']
            if b['ts'] > cur['last_ts']:
                cur['c'] = b['c']
                cur['last_ts'] = b['ts']
            cur['h'] = max(cur['h'], b['h'])
            cur['l'] = min(cur['l'], b['l'])
    out = []
    for b in buckets.values():
        b = dict(b)
        b['start_ts'] = bucket_start_ts(b['date'], b['minute'], tz)
        del b['first_ts'], b['last_ts']
        out.append(b)
    out.sort(key=lambda b: (b['date'], b['minute']))
    return out


# ---------------------------------------------------------------------------
# Display-only shadow alerts (own outbox + own drainer, the
# stock_sweeps / connors_ssc precedent): destination = the futures
# route's configured webhook via alert_routes.destination. These
# alerts never enter the general alert pipeline and never reach any
# order path. Scoring is byte-identical with the alert flag on or off.

PUSH_KIND = 'futures_sweep_push'
MAX_PUSH_ATTEMPTS = 10
REASON_TYPE = {'target': 'target', 'stop': 'stop',
               'flatten': 'cutoff', 'flatten_fallback': 'cutoff'}
REASON_LABEL = {'target': 'TP HIT', 'stop': 'SL HIT',
                'flatten': 'CUTOFF FLATTEN',
                'flatten_fallback': 'CUTOFF FLATTEN (fallback)'}


def _money(v):
    if v is None:
        return '—'
    return '+$%.2f' % v if v >= 0 else '-$%.2f' % abs(v)


def _fmt_num(v, digits=2):
    try:
        return '%.*f' % (digits, float(v))
    except (TypeError, ValueError):
        return '—'


def _side_label(side):
    return 'LONG' if side == 1 else 'SHORT'


def _shadow_tag(payload):
    """The header tag distinguishing the alerting configurations:
    the as-written book has no tag; the extended configuration
    carries its name so its MGC messages cannot be read as the
    as-written book's."""
    return ' — MGC EXTENDED' if payload.get('config') == 'mgc_extended' \
        else ''


def _chart_line(payload):
    """Alert-chart deep link line for a queued payload, or None.

    The event id was resolved at queue time (_annotate_chart); the
    link is the ONLY content this adds to a message (2026-12-10)."""
    eid = payload.get('chart_event_id')
    if not eid:
        return None
    from .alert_chart import chart_url
    return 'Chart: ' + chart_url(None, payload.get('symbol', ''), eid)


def format_entry_message(payload):
    lines = [
        '🧪 **FUTURES SWEEP SHADOW%s** — shadow forward test · '
        'display only' % _shadow_tag(payload),
        '🎯 **ENTRY %s** · %s · %s' % (
            _side_label(payload.get('side')), payload.get('symbol', '?'),
            payload.get('date', '?')),
        'Entry fill `$%s` (signal close `$%s`) · SL `$%s` · TP `$%s`' % (
            _fmt_num(payload.get('entry_fill')),
            _fmt_num(payload.get('entry_close')),
            _fmt_num(payload.get('stop')), _fmt_num(payload.get('target'))),
        'OR range `$%s – $%s` · 1 contract · %s cutoff (frozen)' % (
            _fmt_num(payload.get('or_low')), _fmt_num(payload.get('or_high')),
            payload.get('cutoff_label', '11:30 ET')),
        '_Shadow measurement only — no order was placed or sent anywhere._',
    ]
    link = _chart_line(payload)
    if link:
        lines.append(link)
    return {'content': '\n'.join(lines)[:1900],
            'username': 'Futures Sweep Shadow',
            'allowed_mentions': {'parse': []}}


def format_close_message(payload):
    label = REASON_LABEL.get(payload.get('reason'),
                             str(payload.get('reason', '?')).upper())
    icon = '🎯' if payload.get('reason') == 'target' else \
        '🛑' if payload.get('reason') == 'stop' else '⏰'
    lines = [
        '🧪 **FUTURES SWEEP SHADOW%s** — shadow forward test · '
        'display only' % _shadow_tag(payload),
        '%s **%s** · %s · %s' % (
            icon, label, payload.get('symbol', '?'),
            payload.get('exit_date', '?')),
        '%s · entry fill `$%s` → exit fill `$%s`' % (
            _side_label(payload.get('side')),
            _fmt_num(payload.get('entry_fill')),
            _fmt_num(payload.get('exit_fill'))),
        'Scored P&L **%s** · stress (p90) **%s** · 1 contract, net of '
        'panel commissions' % (
            _money(payload.get('net')), _money(payload.get('stress_net'))),
        '_Shadow measurement only — no order was placed or sent anywhere._',
    ]
    link = _chart_line(payload)
    if link:
        lines.append(link)
    return {'content': '\n'.join(lines)[:1900],
            'username': 'Futures Sweep Shadow',
            'allowed_mentions': {'parse': []}}


def format_kill_switch_message(payload):
    """The live-send kill switch tripping (2026-12-16 override): an
    OPERATIONAL alert on the futures route, not a shadow alert — it
    fires only when live sends were armed and the sent book's
    modeled drawdown from its high-water mark reached the $1,500
    limit. New entries stop; exits for open sent positions still
    send (see the live-send section)."""
    lines = [
        '🛑 **FUTURES SWEEP LIVE SENDS STOPPED — KILL SWITCH TRIPPED**',
        'Sent book (MES/MNQ/MYM, unlimited, 2 micros): cumulative '
        'modeled P&L at send size `%s`, high-water mark `%s` — '
        'drawdown `%s` reached the `$1,500` limit.' % (
            _money(payload.get('cum_pnl')), _money(payload.get('hwm')),
            _money(payload.get('drawdown'))),
        'New live entries are STOPPED. Exits for already-open sent '
        'positions still send. Re-arming is manual only.',
        '_Modeled P&L of sent episodes (no fill confirmation) — '
        'override record: futures-sweep-live-send-override-'
        '2026-12-16._',
    ]
    return {'content': '\n'.join(lines)[:1900],
            'username': 'Futures Sweep Live',
            'allowed_mentions': {'parse': []}}


_CT = ZoneInfo('America/Chicago')


def _ct_stamp(ts):
    """'Wed 08:57 CT' for a unix timestamp — the live-order cards
    carry their dispatch time so a reader can match the card to
    the send (and to the broker's own order timestamps)."""
    try:
        return datetime.fromtimestamp(float(ts), _CT).strftime(
            '%a %H:%M CT')
    except (TypeError, ValueError, OverflowError, OSError):
        return '?'


def format_live_entry_message(payload):
    """A REAL Futures Sweep entry send (2026-12-23): the loud
    counterpart to the shadow cards. Every shadow card says 'no
    order was placed' and the actual TradersPost sends had no card
    at all, so from Discord alone a reader could not tell which
    alerts were orders — this card is posted only when a live
    entry send is dispatched (sent or failed), in plain words."""
    ok = bool(payload.get('ok'))
    lines = [
        '🔴 **LIVE ORDER SENT — FUTURES SWEEP ENTRY**' if ok else
        '⚠️ **LIVE ORDER FAILED — FUTURES SWEEP ENTRY**',
        '%s %s · %d micros · unlimited' % (
            _side_label(payload.get('side')),
            payload.get('symbol', '?'), LIVE_SEND_QTY),
        'Entry (modeled) `$%s` · Stop `$%s` · Target `$%s`' % (
            _fmt_num(payload.get('entry_fill')),
            _fmt_num(payload.get('stop')),
            _fmt_num(payload.get('target'))),
        'Sent via TradersPost → Tradeify/Tradovate · %s' % _ct_stamp(
            payload.get('sent_at', payload.get('bar_ts'))),
    ]
    if not ok:
        lines.append('Failure: %s' % (payload.get('detail')
                                      or 'unknown'))
        lines.append('_Live order — the send FAILED, so nothing '
                     'was placed. Compass has no fill-confirmation '
                     'loop; fills show at Tradovate._')
    else:
        lines.append('_Live order — this one was placed with the '
                     'broker. Compass has no fill-confirmation '
                     'loop; fills show at Tradovate._')
    return {'content': '\n'.join(lines)[:1900],
            'username': 'Futures Sweep Live',
            'allowed_mentions': {'parse': []}}


def format_live_exit_message(payload):
    """A REAL Futures Sweep exit send (2026-12-23): the exit
    counterpart to format_live_entry_message — posted only when a
    live exit send is dispatched (sent or failed) for an episode
    whose entry actually sent. Prices and P&L are the book's
    modeled figures at the send size, not broker fills."""
    ok = bool(payload.get('ok'))
    reason = REASON_TYPE.get(payload.get('reason'),
                             str(payload.get('reason', '?')))
    lines = [
        '🔴 **LIVE ORDER SENT — FUTURES SWEEP EXIT**' if ok else
        '⚠️ **LIVE ORDER FAILED — FUTURES SWEEP EXIT**',
        '%s · reason: %s' % (payload.get('symbol', '?'), reason),
        'Modeled exit `$%s` · modeled P&L **%s** at send size '
        '(%d micros)' % (
            _fmt_num(payload.get('exit_fill')),
            _money(payload.get('net_live')), LIVE_SEND_QTY),
        'Sent via TradersPost → Tradeify/Tradovate · %s' % _ct_stamp(
            payload.get('sent_at', payload.get('bar_ts'))),
    ]
    if not ok:
        lines.append('Failure: %s' % (payload.get('detail')
                                      or 'unknown'))
        lines.append('_Live exit FAILED — the position may still '
                     'be open at the broker. Check Tradovate._')
    else:
        lines.append('_Live exit sent. Fills confirm at '
                     'Tradovate._')
    return {'content': '\n'.join(lines)[:1900],
            'username': 'Futures Sweep Live',
            'allowed_mentions': {'parse': []}}


FORMATTERS = {'entry': format_entry_message, 'target': format_close_message,
              'stop': format_close_message, 'cutoff': format_close_message,
              'kill_switch': format_kill_switch_message,
              'live_entry': format_live_entry_message,
              'live_exit': format_live_exit_message}


def _queue_alert_row(c, db, payload):
    """Insert one shadow alert into the module's own outbox on the
    caller's connection (the engine unit's transaction: the alert
    commits or rolls back with the episode write it describes)."""
    row_id = identity('futures-sweep-push-v1', payload.get('episode_id', ''),
                      payload.get('type', ''), payload.get('bar_ts', 0))
    c.execute(db.insert(futures_sweep_push_outbox).values(
        id=row_id, status='pending', created=time.time(),
        payload=payload, delivery={'attempts': 0})
        .on_conflict_do_nothing(index_elements=['id']))
    return row_id


def queue_alert(db, cfg, payload):
    """Queue one shadow alert in its own transaction (the connors
    pattern for callers outside a unit transaction). Returns True
    when queued (or when alerts are off)."""
    if not bool(getattr(cfg, 'futures_sweep_alerts', True)):
        return True
    try:
        with db.tx() as c:
            _queue_alert_row(c, db, payload)
        return True
    except Exception:
        try:
            db.health(PUSH_KIND, 'error', 'shadow alert queue failed')
        except Exception:
            pass
        logging.getLogger('uvicorn.error').exception(
            'futures_sweep: alert queue failed')
        return False


def push_destination(cfg):
    """The futures route destination (url, mode) via the routing
    layer's own resolver; url None when the route is unconfigured."""
    from .alert_routes import destination
    url, mode = destination(cfg, 'futures')
    return (url if url else None), mode


def deliver_one_push(db, client, url, now=None, max_attempts=MAX_PUSH_ATTEMPTS):
    """Attempt one pending shadow alert. Mirrors the fixed ict_push /
    connors drainer semantics: any local failure fails the row with
    the cause recorded — never strands a row in 'sending', never
    raises into the loop. Returns True if a row was attempted."""
    import re
    if not url or not re.fullmatch(
            r'https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_.-]+', url):
        return False
    now = time.time() if now is None else now
    with db.tx() as c:
        row = c.execute(select(futures_sweep_push_outbox)
                        .where(futures_sweep_push_outbox.c.status == 'pending')
                        .order_by(futures_sweep_push_outbox.c.created).limit(1)
                        ).mappings().first()
        if not row:
            return False
        d = dict(row['delivery'])
        if d.get('next_attempt') and now < d['next_attempt']:
            return False
        d['attempts'] = d.get('attempts', 0) + 1
        c.execute(update(futures_sweep_push_outbox)
                  .where(futures_sweep_push_outbox.c.id == row['id'])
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
                delay = max(1, min(3600, float(resp.json().get('retry_after', 30))))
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
        job['delivery']['error'] = '%s: %s' % (type(e).__name__, str(e)[:200])

    if status == 'pending' and job['delivery'].get('attempts', 0) >= max_attempts:
        status = 'failed'

    with db.tx() as c:
        c.execute(update(futures_sweep_push_outbox)
                  .where(futures_sweep_push_outbox.c.id == job['id'])
                  .values(status=status, delivery=job['delivery']))
    if status == 'delivered':
        db.health(PUSH_KIND, 'delivered',
                  'Futures Sweep shadow alert confirmed by Discord', now)
    elif status == 'failed':
        db.health(PUSH_KIND, 'error',
                  'shadow alert delivery failed: %s'
                  % job['delivery'].get('error', 'attempts exhausted'))
    return True


async def run_push(db, cfg):
    """Drainer loop for the shadow alerts (own outbox, futures route
    destination). Never raises out of the loop."""
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        while True:
            try:
                if bool(getattr(cfg, 'futures_sweep', True)) and \
                        bool(getattr(cfg, 'futures_sweep_alerts', True)):
                    url, mode = push_destination(cfg)
                    if url:
                        await asyncio.to_thread(deliver_one_push, db, client, url)
                    else:
                        db.health(PUSH_KIND, 'not_configured',
                                  'futures route has no webhook; '
                                  'shadow alerts stay queued')
            except asyncio.CancelledError:
                raise
            except Exception as e:
                try:
                    db.health(PUSH_KIND, 'error', type(e).__name__)
                except Exception:
                    pass
            await asyncio.sleep(2)


# ---------------------------------------------------------------------------
# Episode persistence + the live driver. scan() runs as an engine
# pre-ICT unit in the unit's own transaction: machine state, episode
# writes and outbox rows commit or roll back together.

def _save(db, c, p, now, status=None):
    p['updated_at'] = now
    c.execute(update(episodes).where(episodes.c.id == p['id']).values(
        status=status or p['status'], updated=now, payload=p))


def _event(db, c, p, kind, now, extra=None):
    body = {'episode_id': p['id'], 'symbol': p['symbol'], 'event': kind,
            'at': now, **(extra or {})}
    db.append(c, KIND, VERSION, p['symbol'], now, body,
              key=identity(KIND, p['id'], kind, body.get('date')))


def _machine_key(root, cfg_name):
    return MACHINE_PREFIX + root + ('' if cfg_name == 'as_written'
                                    else ':' + cfg_name)


def _open_episode(db, c, root, cfg_name, ev, bar, now, sample):
    tick, tickval = PANEL[root]
    p = {
        'id': identity('futures-sweep-episode-v1', root, cfg_name,
                       ev['date'], bar['start_ts'], ev['side']),
        'version': VERSION, 'strategy': 'futures-sweep-shadow',
        'config': cfg_name,
        'symbol': root, 'underlying': root,
        'side': 'long' if ev['side'] == 1 else 'short', 'dir': ev['side'],
        'status': 'open', 'stage': 'open', 'sample': sample,
        'created_at': now, 'updated_at': now,
        'signal': {'date': ev['date'], 'minute': ev['minute'],
                   'bar_ts': bar['start_ts'],
                   'cutoff': _config_def(cfg_name)['cutoff'],
                   'entry_close': ev['entry_close'],
                   'entry_fill': ev['entry_fill'], 'stop': ev['stop'],
                   'target': ev['target'], 'or_high': ev['or_high'],
                   'or_low': ev['or_low'], 'tick': tick,
                   'tickval': tickval},
        'result': None, 'pnl': None, 'outcome': None,
    }
    stmt = db.insert(episodes).values(
        id=p['id'], underlying=root, status='open', created=now,
        updated=now, payload=p)
    res = c.execute(stmt.on_conflict_do_nothing(index_elements=['id']))
    if res.rowcount == 0:
        row = c.execute(select(episodes.c.payload).where(
            episodes.c.id == p['id'])).scalars().first()
        return row, False
    _event(db, c, p, 'episode_created', now,
           {'date': ev['date'], 'side': ev['side'], 'config': cfg_name,
            'entry_fill': ev['entry_fill'], 'stop': ev['stop'],
            'target': ev['target']})
    return p, True


def _alert_payloads_for_event(p, ev, bar):
    """Alert payloads for one machine event on episode p: ENTRY on
    the entry event; TP HIT / SL HIT / CUTOFF on the close event
    (the registration's four alert types)."""
    cfg_name = p.get('config', 'as_written')
    base = {'episode_id': p['id'], 'symbol': p['symbol'],
            'bar_ts': bar['start_ts'], 'config': cfg_name,
            'cutoff_label': _cutoff_label(_config_def(cfg_name)['cutoff'])}
    if ev['type'] == 'entry':
        return [{**base, 'type': 'entry', 'side': ev['side'],
                 'entry_close': ev['entry_close'],
                 'entry_fill': ev['entry_fill'], 'stop': ev['stop'],
                 'target': ev['target'], 'or_high': ev['or_high'],
                 'or_low': ev['or_low'], 'date': ev['date']}]
    if ev['type'] == 'close':
        return [{**base, 'type': REASON_TYPE[ev['reason']],
                 'side': ev['side'], 'reason': ev['reason'],
                 'entry_fill': ev['entry_fill'],
                 'exit_fill': ev['exit_fill'], 'net': ev['net'],
                 'stress_net': ev['stress_net'],
                 'exit_date': ev['exit_date']}]
    return []


def _annotate_chart(db, c, payloads, p):
    """Attach the episode_created event id to alert payloads so the
    Discord formatters can append the alert-chart deep link (display
    only — scoring and the episode record are untouched; a lookup
    failure simply leaves the payloads unannotated)."""
    try:
        key = identity(KIND, p.get('id', ''), 'episode_created',
                       (p.get('signal') or {}).get('date'))
        eid = c.execute(select(events.c.id).where(
            events.c.key == key)).scalar_one_or_none()
        if eid:
            for payload in payloads:
                payload['chart_event_id'] = eid
    except Exception:
        pass
    return payloads


def _apply_event(db, c, cfg, root, cfg_name, ev, bar, now, sample,
                 open_eps, alerts_out):
    """Book one machine event: episode create/update + lifecycle
    event + alert payloads (queued by the caller on this same
    transaction). open_eps maps (root, config) -> its open episode
    payload. The alerting configurations (ALERTING_CONFIGS) produce
    alert payloads; the unlimited configuration is booked silently
    (amendment)."""
    key = (root, cfg_name)
    if ev['type'] == 'entry':
        p, created = _open_episode(db, c, root, cfg_name, ev, bar,
                                   now, sample)
        open_eps[key] = p
        if created and cfg_name in ALERTING_CONFIGS:
            alerts_out.extend(_annotate_chart(
                db, c, _alert_payloads_for_event(p, ev, bar), p))
        if created:
            # Live-send hook (2026-12-16 override): a no-op unless
            # the book is armed — see the live-send section.
            _maybe_queue_entry_send(db, c, cfg, p, now)
        return p
    p = open_eps.get(key)
    if p is None:
        # A close event with no open episode in this pass: reload
        # the (root, config)'s open episode (created in an earlier
        # tick). At most one open episode exists per (root, config).
        rows = c.execute(select(episodes.c.payload).where(
            episodes.c.underlying == root, episodes.c.status == 'open')
            .order_by(episodes.c.created.desc())).scalars().all()
        for row in rows:
            if row.get('config', 'as_written') == cfg_name:
                p = row
                break
        if p is None:
            return None
        open_eps[key] = p
    if ev['type'] == 'close':
        p['result'] = {
            'entry_fill': ev['entry_fill'], 'exit_fill': ev['exit_fill'],
            'exit_date': ev['exit_date'], 'exit_minute': bar['minute'],
            'reason': ev['reason'], 'net': ev['net'],
            'stress_net': ev['stress_net']}
        p['pnl'] = ev['net']
        p['outcome'] = ('win' if ev['net'] > 0 else
                        'loss' if ev['net'] < 0 else 'breakeven')
        p['stage'] = 'closed'
        p['status'] = 'closed'
        _event(db, c, p, 'closed', now,
               {'date': ev['exit_date'], 'reason': ev['reason'],
                'config': cfg_name,
                'net': ev['net'], 'stress_net': ev['stress_net']})
        _save(db, c, p, now, status='closed')
        # Live-send hook (2026-12-16 override): kill-switch
        # accounting + exit queueing for a live-sent episode; a
        # no-op for every episode that was never sent.
        _note_live_close(db, c, cfg, p, ev, bar, now)
        if cfg_name in ALERTING_CONFIGS:
            alerts_out.extend(_annotate_chart(
                db, c, _alert_payloads_for_event(p, ev, bar), p))
        if open_eps.get(key) is p:
            del open_eps[key]
        return p
    return p


def _write_state(db, c, now, extra=None):
    """Recompute the summary from the episode table: counts, per-root
    headline + stress stats (book_stats over the same forward
    trades) reported per configuration (as_written alongside
    unlimited, per the amendment; mgc_extended alongside them since
    the 2026-11-18 amendment — nonzero only on MGC), pooled totals
    per configuration, and the verdict clocks (weeks since each
    configuration's first eligible session; verdict at >= 12 weeks
    AND >= 50 trades per root per configuration — factual reporting
    only, no verdict logic)."""
    rows = c.execute(select(episodes.c.payload)).scalars().all()
    counts = {'created': 0, 'open': 0, 'closed': 0}
    cfg_names = list(CONFIG_NAMES)
    per_root = {}
    for p in rows:
        counts['created'] += 1
        if p['status'] in counts:
            counts[p['status']] += 1
        r = per_root.setdefault(
            p['symbol'],
            {name: {'nets': [], 'stress': []} for name in cfg_names})
        bucket = r.get(p.get('config', 'as_written'))
        if bucket is not None and p.get('result'):
            bucket['nets'].append(p['result']['net'])
            bucket['stress'].append(p['result']['stress_net'])

    def _sub(bucket):
        s = book_stats(bucket['nets'])
        s['stress_net'] = round(sum(bucket['stress']), 2)
        return s

    roots_out = {}
    pooled_buckets = {name: {'nets': [], 'stress': []}
                      for name in cfg_names}
    for root in ROOTS:
        # A root with no episodes gets a FRESH empty bucket — never
        # the pooled accumulator itself (that aliased the pooled
        # stats onto the empty root and then self-extended the
        # accumulator, doubling it per empty root).
        r = per_root.get(root) or {name: {'nets': [], 'stress': []}
                                   for name in cfg_names}
        roots_out[root] = {name: _sub(r[name]) for name in cfg_names}
        for name in cfg_names:
            pooled_buckets[name]['nets'].extend(r[name]['nets'])
            pooled_buckets[name]['stress'].extend(r[name]['stress'])
    pooled = {name: _sub(pooled_buckets[name]) for name in cfg_names}
    old = db.get(c, STATE_KEY, {})
    first_session = old.get('first_session')
    weeks = None
    if first_session:
        weeks = round((_date.today() - _date.fromisoformat(first_session)).days
                      / 7.0, 1)
    ext_first = old.get('mgc_extended_first_session')
    ext_weeks = None
    if ext_first:
        ext_weeks = round(
            (_date.today() - _date.fromisoformat(ext_first)).days / 7.0, 1)
    state = {'version': VERSION, 'at': now, 'counts': counts,
             'configs': cfg_names,
             'per_root': roots_out, 'pooled': pooled,
             'book': {r: {'tick': PANEL[r][0], 'tickval': PANEL[r][1]}
                      for r in ROOTS},
             'bootstrap_at': old.get('bootstrap_at'),
             'first_session': first_session,
             'weeks_since_first_session': weeks,
             'mgc_extended_first_session': ext_first,
             'mgc_extended_weeks_since_first_session': ext_weeks,
             'gap_polls': old.get('gap_polls', 0),
             **(extra or {})}
    db.put(c, STATE_KEY, state)
    return state


def scan(db, c, cfg, now):
    """One live pass over the frozen book: poll each root's newly
    arrived 1-minute bars, aggregate the completed 5-minute buckets,
    feed them into the root's persisted machines (the root's
    configurations — two book-wide, plus mgc_extended on MGC), and
    book the events as episodes + shadow alerts (alerts for the
    alerting configurations only). Runs inside the caller's (engine
    unit) transaction."""
    if not getattr(cfg, 'futures_sweep', True):
        return {'ran': False, 'reason': 'disabled'}
    # Shadow cards only (Discord cleanup, Josh, 2026-12-29): the
    # futures_sweep_alerts master switch AND the shadow-cards switch
    # (default off) — the kill-switch and live-send card paths do not
    # read this variable and are unaffected.
    alerts_on = bool(getattr(cfg, 'futures_sweep_alerts', True)) and \
        bool(getattr(cfg, 'futures_sweep_shadow_alerts', False))
    state = db.get(c, STATE_KEY, {})
    if 'bootstrap_at' not in state:
        state['bootstrap_at'] = now
        state['gap_polls'] = 0
        db.put(c, STATE_KEY, state)
    alerts_out = []
    open_eps = {}
    fed = 0
    tally = {name: {'entries': 0, 'closes': 0} for name in CONFIG_NAMES}
    for root in ROOTS:
        # One poll per root feeds the root's configurations'
        # machines (same bars, same buckets; the machines differ in
        # the one_per_day flag and the entry cutoff). Their cursors
        # advance in lockstep.
        machines = []
        for d in _configs_for(root):
            cfg_name = d['name']
            mkey = _machine_key(root, cfg_name)
            m = db.get(c, mkey)
            if m is None:
                m = {'state': new_state(root, d['one_per_day'],
                                        d['cutoff']),
                     'fed_bucket_ts': None, 'poll_after': None,
                     'bootstrapped_at': now}
            machines.append((cfg_name, mkey, m))
        bars, gap = poll_bars(db, c, alias_for(root), root,
                              machines[0][2].get('poll_after'))
        if gap:
            state['gap_polls'] = state.get('gap_polls', 0) + 1
            db.put(c, STATE_KEY, state)
        feed_hi = max(d['cutoff'] for d in _configs_for(root)) + 30
        buckets = aggregate_buckets(bars, feed_hi)
        if any(m.get('poll_after') is None for _, _, m in machines):
            # Bootstrap watermark (stock_sweeps / SH-SPY pattern):
            # episodes form only from bars that complete AFTER the
            # shadow is live — the cursor starts at the newest polled
            # bar and history is never fed. The first session whose
            # 09:30 ET bar the shadow itself feeds becomes the first
            # eligible session. (A newly added configuration's machine
            # bootstraps the same way on its first pass; the root's
            # other machines keep their cursors.)
            done = [b for b in buckets if b['start_ts'] + 300 <= now]
            for cfg_name, mkey, m in machines:
                if m.get('poll_after') is None:
                    m['poll_after'] = bars[-1]['ts'] if bars else now
                    m['fed_bucket_ts'] = done[-1]['start_ts'] \
                        if done else 0
                db.put(c, mkey, m)
            continue
        # Consume every polled minute except those belonging to a
        # morning bucket that has not completed yet — those are
        # re-polled next pass (poll_after stays before them).
        incomplete = [b['start_ts'] for b in buckets
                      if b['start_ts'] + 300 > now]
        horizon = min(incomplete) if incomplete else None
        for b in buckets:
            if b['start_ts'] + 300 > now:
                continue
            if b['minute'] == OR_LO and not state.get('first_session'):
                state['first_session'] = b['date']
                db.put(c, STATE_KEY, state)
            sample = bool(state.get('first_session')) \
                and b['date'] >= state['first_session']
            for cfg_name, mkey, m in machines:
                if b['start_ts'] <= (m.get('fed_bucket_ts') or 0):
                    continue
                if cfg_name == 'mgc_extended' and b['minute'] == OR_LO \
                        and not state.get('mgc_extended_first_session'):
                    # The extended configuration's own first eligible
                    # session: the first session whose 09:30 ET bar
                    # its machine itself feeds (bootstrap watermark).
                    state['mgc_extended_first_session'] = b['date']
                    db.put(c, STATE_KEY, state)
                evs = on_bar(m['state'], b['date'], b['minute'],
                             b['o'], b['h'], b['l'], b['c'])
                m['fed_bucket_ts'] = b['start_ts']
                fed += 1
                for ev in evs:
                    if ev['type'] == 'entry':
                        tally[cfg_name]['entries'] += 1
                    if ev['type'] == 'close':
                        tally[cfg_name]['closes'] += 1
                    _apply_event(db, c, cfg, root, cfg_name, ev, b, now,
                                 sample, open_eps, alerts_out)
        for cfg_name, mkey, m in machines:
            if bars:
                if horizon is None:
                    m['poll_after'] = bars[-1]['ts']
                else:
                    before = [b['ts'] for b in bars
                              if b['ts'] < horizon]
                    if before:
                        m['poll_after'] = max(before)
            db.put(c, mkey, m)
    if alerts_on:
        for payload in alerts_out:
            _queue_alert_row(c, db, payload)
    summary = _write_state(db, c, now)
    counts = summary['counts']
    return {'ran': True, 'roots': len(ROOTS), 'fed': fed,
            'entries': tally['as_written']['entries'],
            'closes': tally['as_written']['closes'],
            'entries_unlimited': tally['unlimited']['entries'],
            'closes_unlimited': tally['unlimited']['closes'],
            'entries_mgc_extended': tally['mgc_extended']['entries'],
            'closes_mgc_extended': tally['mgc_extended']['closes'],
            'open_episodes': counts['open'],
            'first_session': summary.get('first_session')}


class FuturesSweep:
    """Lease-guarded standalone driver (parity with the house shadow
    pattern) — the engine unit is the production path; this class
    exists for tests and manual passes."""

    def __init__(self, db, cfg, clock=None):
        self.db, self.cfg, self.clock = db, cfg, clock
        self.owner = uuid.uuid4().hex

    def now(self, fallback):
        return self.clock() if self.clock else fallback

    def process(self, now):
        with self.db.tx() as c:
            return scan(self.db, c, self.cfg, now)

    def cycle(self):
        with self.db.tx() as c:
            if not self.db.lease(c, 'futures-sweep', self.owner, 300):
                return
        self.process(self.now(time.time()))


# ---------------------------------------------------------------------------
# Live sends (2026-12-16, Josh's explicit override of the never-live
# verdict gate for this book only — the full record, terms, and
# limitations live in
# files/futures-sweep-live-send-override-2026-12-16.md).
#
# Scope, exactly: episodes of the UNLIMITED configuration on MES,
# MNQ and MYM, 2 micros each, sent to TradersPost (Tradeify/Tradovate)
# through the established compass/traderspost.py machinery — same
# payload builder (root ticker, market entry, the frozen absolute
# stop/target bracket), same send-once claim, same per-firm audit.
# The as-written and mgc_extended configurations send NOTHING, and
# no other root sends.
#
# Gate: FUTURES_SWEEP_SENDS_ENABLED (cfg.futures_sweep_sends_enabled,
# default OFF), independent of TRADERSPOST_SENDS_ENABLED. With the
# flag off, every function in this section is inert: nothing is
# queued, stamped, or recorded, and the shadow book above behaves
# byte-identically to the pre-override build.
#
# Mechanics mirror the house send pattern (audit #4): sends are
# QUEUED as state rows inside the scan transaction (no network I/O
# in the tick) and DISPATCHED after the tick commits by
# dispatch_live_sends(), which engine.py calls beside the existing
# TradersPost dispatch. This book keeps its OWN outbox prefix: the
# shared traderspost outbox is dispatched under the master gate,
# which would consume these rows without sending them. The send-once
# claim inside traderspost.send_signal / send_close_signal (keyed
# 'entry:<episode id>' / 'close:<episode id>') is the shared
# idempotency layer across both outboxes.
#
# Kill switch ($1,500, frozen by the override record): the sent
# episodes' cumulative MODELED P&L AT THE SEND SIZE (the shadow
# book models 1 contract; the guard accumulates net x qty, so the
# $1,500 is measured against the live book's own drawdown) is
# tracked against its high-water mark in LIVE_STATE_KEY. Josh set
# the threshold at $1,500 when he set the size to 2 micros
# (adjusted up from the $750 first approved at 1 micro): it sits
# just above the book's observed 2-micro max drawdown (~$1,402),
# at ~43% of the $3,500 prop trailing limit. When the drawdown
# from the high-water mark reaches $1,500 the state is persisted
# as stopped, an alert fires on
# the futures Discord route, and new entries stop being sent. EXITS
# FOR ALREADY-OPEN SENT POSITIONS STILL SEND — the choice is
# deliberate: a blocked exit would strand a live position past the
# strategy's own 11:30 ET flatten, while an exit only reduces risk.
# There is NO fill-confirmation loop: a send is recorded when
# TradersPost accepts the webhook, and the guard runs on the shadow
# book's modeled fills at the send size, not broker fills (the
# registration states this limitation in plain words).
#
# Audit: every send and every skipped send for an in-scope episode
# is recorded in the book's event stream (kind futures_sweep,
# payloads marked live_send=True) and stamped on the episode record
# itself (live_send block), so the sends are auditable from the
# events export and the episode ledger alike.

LIVE_SEND_CONFIG = 'unlimited'
LIVE_SEND_ROOTS = ('MES', 'MNQ', 'MYM')
LIVE_SEND_QTY = 2
KILL_SWITCH_DD = 1500.0
SEND_OUTBOX_PREFIX = 'futures_sweep_tp_outbox:'
LIVE_STATE_KEY = 'futures_sweep:live_send_state'
LIVE_DETECTOR = 'futures-sweep'


def sends_armed(cfg):
    """The book's own arming flag (FUTURES_SWEEP_SENDS_ENABLED).
    Default OFF for any cfg without the field, so an unset env can
    never send."""
    return bool(getattr(cfg, 'futures_sweep_sends_enabled', False))


def _live_state(db, c):
    st = db.get(c, LIVE_STATE_KEY)
    if not isinstance(st, dict):
        st = {}
    st.setdefault('cum_pnl', 0.0)
    st.setdefault('hwm', 0.0)
    st.setdefault('stopped', False)
    st.setdefault('sent_count', 0)
    st.setdefault('closed_count', 0)
    return st


def _maybe_apply_ks_reset(db, c, cfg, st, now):
    """Josh-directed kill-switch reset (2026-12-28): when the
    FUTURES_SWEEP_KS_RESET_AT marker (epoch seconds, cfg) is newer
    than the marker recorded in the guard state, zero the baseline
    (cum_pnl / hwm), clear the latched stop, and persist — a fresh
    $1,500 budget from this point. One-shot per marker: the applied
    marker is stored, so the same setting never re-zeroes a book
    that has traded since. Lifetime sent/closed counters are kept.
    """
    try:
        marker = float(getattr(cfg, 'futures_sweep_ks_reset_at', 0)
                       or 0)
    except (TypeError, ValueError):
        marker = 0.0
    if marker <= 0 or marker <= (st.get('ks_reset_applied') or 0):
        return st
    st.update({'cum_pnl': 0.0, 'hwm': 0.0, 'stopped': False,
               'stopped_at': None, 'stop_reason': None,
               'ks_reset_applied': marker, 'ks_reset_at': now})
    db.put(c, LIVE_STATE_KEY, st)
    prev = db.get(c, 'health:futures_sweep_live') or {}
    db.put(c, 'health:futures_sweep_live',
           {**prev, 'name': 'futures_sweep_live', 'status': 'ok',
            'detail': 'kill switch reset (Josh, 2026-12-28): '
                      'baseline zeroed, sends re-armed with a fresh '
                      '$1500 budget',
            'checked_at': now})
    logging.getLogger(__name__).info(
        'futures_sweep: kill switch reset applied (marker %s); '
        'baseline zeroed, sends re-armed', marker)
    return st


def _send_event(db, c, p, kind, now, extra=None):
    """A live-send record in the book's event stream: the standard
    lifecycle envelope plus the live_send marker the audit reads."""
    body = {'live_send': True, 'config': p.get('config'),
            'date': (p.get('signal') or {}).get('date')}
    body.update(extra or {})
    _event(db, c, p, kind, now, body)


def _live_trade(p):
    """The traderspost trade dict for an episode: the established
    build_payload input shape. signal_price is the signal bar's
    close (the reference the frozen geometry was approved against);
    entry is the modeled fill. entry_price_source is deliberately
    unset — the modeled fill is not a send-time quote, so the
    payload keeps the ABSOLUTE bracket form (the pre-quote-fix
    behaviour), never the relative form."""
    sig = p.get('signal') or {}
    return {'id': p['id'], 'detector': LIVE_DETECTOR,
            'symbol': p['symbol'], 'side': p.get('side'),
            'signal_price': sig.get('entry_close'),
            'entry': sig.get('entry_fill'),
            'stop': sig.get('stop'), 'target': sig.get('target'),
            'qty': LIVE_SEND_QTY, 'is_first_leg': True,
            'tick': sig.get('tick')}


def _stamp_live_send(db, c, p, now, **fields):
    live = dict(p.get('live_send') or {})
    live.update(fields)
    p['live_send'] = live
    _save(db, c, p, now, status=p.get('status') or 'open')
    return live


def _queue_send_row(db, c, row):
    db.put(c, SEND_OUTBOX_PREFIX + row['signal_id'], row)


def _maybe_queue_entry_send(db, c, cfg, p, now):
    """Entry hook, called from _apply_event for every freshly
    created episode. Inert unless armed AND the episode is in scope
    (unlimited configuration, live root). In scope, exactly one of
    three outcomes is recorded on the episode and in the event
    stream: queued for dispatch, or skipped with its reason
    (kill switch tripped / payload invalid)."""
    if not sends_armed(cfg):
        return
    if p.get('config') != LIVE_SEND_CONFIG \
            or p.get('symbol') not in LIVE_SEND_ROOTS:
        return
    from . import traderspost
    st = _maybe_apply_ks_reset(db, c, cfg, _live_state(db, c), now)
    if st.get('stopped'):
        _stamp_live_send(db, c, p, now, status='skipped',
                         reason='kill_switch_tripped', at=now)
        _send_event(db, c, p, 'live_send_entry_skipped', now,
                    {'send_kind': 'entry', 'ok': False,
                     'reason': 'kill_switch_tripped'})
        return
    trade = _live_trade(p)
    if not traderspost.build_payload(None, trade):
        _stamp_live_send(db, c, p, now, status='skipped',
                         reason='invalid_payload', at=now)
        _send_event(db, c, p, 'live_send_entry_skipped', now,
                    {'send_kind': 'entry', 'ok': False,
                     'reason': 'invalid_payload'})
        return
    key = traderspost.signal_key_for_trade(trade)
    _queue_send_row(db, c, {
        'signal_id': key, 'kind': 'entry', 'status': 'queued',
        'queued_at': now, 'episode_id': p['id'],
        'root': p['symbol'], 'trade': trade})
    _stamp_live_send(db, c, p, now, status='queued',
                     signal_id=key, at=now)
    _send_event(db, c, p, 'live_send_entry_queued', now,
                {'send_kind': 'entry', 'signal_id': key})


def _guard_apply(st, net):
    """Apply one sent episode's modeled net to the guard state:
    cumulative P&L, high-water mark, and the trip check. Returns
    True when this close trips the switch (drawdown from the
    high-water mark >= KILL_SWITCH_DD) and it was not already
    stopped. Pure state math — the caller persists and alerts."""
    st['cum_pnl'] = round((st.get('cum_pnl') or 0.0) + net, 2)
    st['hwm'] = max(st.get('hwm') or 0.0, st['cum_pnl'])
    st['closed_count'] = (st.get('closed_count') or 0) + 1
    if st.get('stopped'):
        return False
    return (st['hwm'] - st['cum_pnl']) >= KILL_SWITCH_DD


def _note_live_close(db, c, cfg, p, ev, bar, now):
    """Close hook, called from _apply_event for every closed
    episode. A no-op for episodes that were never live-sent. For a
    sent (or send-queued) episode: apply the modeled net to the
    kill-switch guard (tripping persists the stopped state, writes
    the health row, queues the Discord alert, and records the trip
    in the event stream), then queue the exit send — exits send
    even when the switch has tripped, by the frozen choice recorded
    in the override. For an episode whose entry never sent, the
    exit is recorded as skipped: there is nothing to close."""
    live = p.get('live_send') or {}
    status = live.get('status')
    if status is None:
        return
    if status in ('skipped', 'failed'):
        # The entry never reached the broker, so there is no exit
        # to send; the skip is recorded so the episode's audit trail
        # is complete at close.
        _send_event(db, c, p, 'live_send_exit_skipped', now,
                    {'send_kind': 'exit', 'ok': False,
                     'reason': 'entry_not_sent',
                     'entry_status': status})
        return
    from . import traderspost
    # The shadow book models 1 contract; the guard tracks the LIVE
    # book, so the modeled net is taken at the send size. The
    # $1,500 threshold is Josh's approved setting (see the section
    # header).
    net = ((p.get('result') or {}).get('net') or 0.0) * LIVE_SEND_QTY
    st = _maybe_apply_ks_reset(db, c, cfg, _live_state(db, c), now)
    tripped = _guard_apply(st, net)
    if tripped:
        st['stopped'] = True
        st['stopped_at'] = now
        st['stop_reason'] = 'drawdown_from_high_water >= $1500'
    db.put(c, LIVE_STATE_KEY, st)
    if tripped:
        drawdown = round(st['hwm'] - st['cum_pnl'], 2)
        prev = db.get(c, 'health:futures_sweep_live') or {}
        db.put(c, 'health:futures_sweep_live',
               {**prev, 'name': 'futures_sweep_live',
                'status': 'tripped',
                'detail': 'kill switch tripped: drawdown $%.2f from '
                          'high-water mark (cum $%.2f, hwm $%.2f)'
                          % (drawdown, st['cum_pnl'], st['hwm']),
                'checked_at': now})
        _queue_alert_row(c, db, {
            'episode_id': p['id'], 'type': 'kill_switch',
            'bar_ts': bar['start_ts'], 'config': p.get('config'),
            'cum_pnl': st['cum_pnl'], 'hwm': st['hwm'],
            'drawdown': drawdown, 'limit': KILL_SWITCH_DD})
        _send_event(db, c, p, 'live_kill_switch_tripped', now,
                    {'cum_pnl': st['cum_pnl'], 'hwm': st['hwm'],
                     'drawdown': drawdown, 'limit': KILL_SWITCH_DD})
    key = traderspost.close_key(p['id'])
    _queue_send_row(db, c, {
        'signal_id': key, 'kind': 'close', 'status': 'queued',
        'queued_at': now, 'episode_id': p['id'],
        'root': p['symbol'], 'reason': ev.get('reason')})
    _stamp_live_send(db, c, p, now, exit_status='queued',
                     exit_signal_id=key)
    _send_event(db, c, p, 'live_send_exit_queued', now,
                {'send_kind': 'exit', 'signal_id': key,
                 'reason': ev.get('reason')})


def _load_episode(db, c, episode_id):
    row = c.execute(select(episodes.c.payload).where(
        episodes.c.id == episode_id)).scalars().first()
    return row if isinstance(row, dict) else None


def _finish_send_row(db, row, ok, detail):
    try:
        with db.tx() as c:
            cur = db.get(c, SEND_OUTBOX_PREFIX + row['signal_id'])
            if isinstance(cur, dict):
                cur = dict(cur)
                cur.update(status='done', ok=bool(ok),
                           detail=str(detail)[:300],
                           dispatched_at=time.time())
                db.put(c, SEND_OUTBOX_PREFIX + row['signal_id'], cur)
    except Exception:
        pass


def dispatch_live_sends(cfg, db, limit=50):
    """Dispatch queued Futures Sweep live sends. Call OUTSIDE any DB
    transaction — engine.py calls this right after the tick commits,
    beside the existing TradersPost dispatch. Inert (returns 0,
    reads nothing) unless the book is armed.

    Entries go through traderspost.send_signal with the book's own
    gate (gate=True: FUTURES_SWEEP_SENDS_ENABLED replaces the master
    gate for this book only); closes through send_close_signal with
    ref = the episode id (send-once). A close whose entry never sent
    is NOT transmitted — the recorded entry outcome decides — and is
    recorded as skipped. Every outcome is written onto the episode
    record, the outbox row, and the book's event stream.
    """
    if not sends_armed(cfg):
        return 0
    try:
        with db.tx() as c:
            rows = db.prefix(c, SEND_OUTBOX_PREFIX)
    except Exception:
        return 0
    pending = [r for r in rows.values()
               if isinstance(r, dict) and r.get('status') == 'queued']
    # Entries before closes on a queued_at tie: an episode that
    # opened and closed inside one scan pass queues both rows with
    # the same timestamp, and its close may only dispatch after its
    # entry's outcome is recorded.
    pending.sort(key=lambda r: (r.get('queued_at') or 0,
                                0 if r.get('kind') == 'entry' else 1))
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


def _queue_live_card(db, cfg, card_type, p, row, ok, detail, now):
    """Queue the Discord live-order card for one dispatched send
    (2026-12-23): the shadow cards all say 'no order was placed'
    and the real sends had no card at all, so a reader could not
    tell an order from a measurement. This card is the loud marker
    for an actual TradersPost dispatch — queued for sends that
    were ATTEMPTED (sent or failed); skips never reach dispatch
    and get no card. bar_ts is the dispatch time, so the outbox
    identity dedupes per dispatch and can never collide with the
    episode's shadow rows. Strictly a notification: fully
    exception-isolated, so a queue failure can never change the
    send outcome, the episode stamps, or the send-row finish."""
    try:
        sig = p.get('signal') or {}
        result = p.get('result') or {}
        trade = row.get('trade') or {}
        side = p.get('dir')
        if side not in (1, -1):
            side = 1 if p.get('side') == 'long' else -1
        payload = {'type': card_type,
                   'episode_id': p.get('id')
                   or row.get('episode_id', ''),
                   'bar_ts': int(now), 'sent_at': now,
                   'ok': bool(ok), 'detail': str(detail)[:300],
                   'symbol': row.get('root') or p.get('symbol'),
                   'side': side, 'config': p.get('config')}
        if card_type == 'live_entry':
            payload['entry_fill'] = sig.get('entry_fill',
                                            trade.get('entry'))
            payload['stop'] = sig.get('stop', trade.get('stop'))
            payload['target'] = sig.get('target',
                                        trade.get('target'))
        else:
            net = result.get('net')
            payload['reason'] = row.get('reason') \
                or result.get('reason')
            payload['exit_fill'] = result.get('exit_fill')
            payload['net_live'] = (net * LIVE_SEND_QTY
                                   if net is not None else None)
        queue_alert(db, cfg, payload)
    except Exception:
        pass


def _dispatch_one_send(cfg, db, row):
    """Dispatch one queued send row (see dispatch_live_sends). A
    failure on one row never strands the others: the caller catches,
    finishes the row as failed, and moves on."""
    from . import traderspost
    episode_id = row.get('episode_id')
    try:
        with db.tx() as c:
            p = _load_episode(db, c, episode_id)
    except Exception:
        p = None
    if p is None:
        _finish_send_row(db, row, False, 'episode record missing')
        return
    now = time.time()
    if row.get('kind') == 'entry':
        ok, msg = traderspost.send_signal(
            cfg, db, row.get('trade') or {}, gate=True)
        with db.tx() as c:
            cur = _load_episode(db, c, episode_id)
            if cur is not None:
                _stamp_live_send(
                    db, c, cur, now,
                    status='sent' if ok else 'failed',
                    detail=str(msg)[:300], dispatched_at=now)
                _send_event(db, c, cur,
                            'live_send_entry', now,
                            {'send_kind': 'entry', 'ok': bool(ok),
                             'detail': str(msg)[:300],
                             'signal_id': row['signal_id']})
                if ok:
                    st = _live_state(db, c)
                    st['sent_count'] = (st.get('sent_count') or 0) + 1
                    db.put(c, LIVE_STATE_KEY, st)
        _finish_send_row(db, row, ok, msg)
        _queue_live_card(db, cfg, 'live_entry', p, row, ok, msg, now)
        return
    entry_status = (p.get('live_send') or {}).get('status')
    if entry_status != 'sent':
        msg = ('exit not sent: entry send status is %s'
               % entry_status)
        with db.tx() as c:
            cur = _load_episode(db, c, episode_id)
            if cur is not None:
                _stamp_live_send(
                    db, c, cur, now, exit_status='skipped',
                    exit_detail=msg)
                _send_event(db, c, cur,
                            'live_send_exit_skipped', now,
                            {'send_kind': 'exit', 'ok': False,
                             'reason': 'entry_not_sent',
                             'detail': msg})
        _finish_send_row(db, row, False, msg)
        return
    ok, msg = traderspost.send_close_signal(
        cfg, db, row.get('root', ''), ref=episode_id, gate=True)
    with db.tx() as c:
        cur = _load_episode(db, c, episode_id)
        if cur is not None:
            _stamp_live_send(
                db, c, cur, now,
                exit_status='sent' if ok else 'failed',
                exit_detail=str(msg)[:300],
                exit_dispatched_at=now)
            _send_event(db, c, cur,
                        'live_send_exit', now,
                        {'send_kind': 'exit', 'ok': bool(ok),
                         'detail': str(msg)[:300],
                         'signal_id': row['signal_id'],
                         'reason': row.get('reason')})
    _finish_send_row(db, row, ok, msg)
    _queue_live_card(db, cfg, 'live_exit', p, row, ok, msg, now)
