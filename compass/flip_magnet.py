"""Flip/Magnet multi-name paper book (2026-12-18, Josh).

TRACKING / measurement ONLY: no orders, no live sends, no Discord
posts, nothing to any broker. This module stamps selections and
trigger/invalidation events intraday; fills and exits are priced
from OPRA tape in arrears by the book's own scorer
(hidden_files/flip-magnet-multiname-2026-12-18/score.py).

Registered in files/flip-magnet-multiname-registration-2026-12-18.md
(approved by Josh 2026-12-18). The book ports the Daily Spread
recipe (files/daily-spread-paper-registration-2026-12-13.md) from
SPY to the structural 0DTE name list, and it IS the new
registration the 2026-12-13 flip+magnet test required before any
re-run: here flip and magnet are the entry signal itself, tested
per name, forward.

Recipe (frozen; restatements vs the SPY text are listed in the
registration SS5): per name-day, selection from 09:35 CT (cutoff
11:00 CT) — direction from spot vs the TraderMatrix gamma flip
(above -> bull call spread, below -> bear put spread; spot within
0.15% of the flip is a no-trade dead zone; the flip is frozen at
selection). Structure: SHORT leg at the magnet strike (the listed
strike nearest the strongest apex score magnet on the trade side),
LONG leg 3 strikes inside it on the name's own strike grid,
same-day expiry, modeled 2 contracts. Trigger: a completed 5-min
close through the long strike by 14:00 CT. Invalidation: a
completed 5-min close back through the frozen flip against the
position (stamped here; the scorer prices the exit).

Population and sources (registration SS2-SS3): QQQ, NVDA, AMZN,
AMD, TSLA, MSFT read native tmgex:<SYM> flips and apex:<SYM>
magnets. NDX is a PROXY arm: QQQ's flip/magnet mapped through the
morning NDX/QQQ ratio from the structural book's OPRA-statistics
capture (structural_0dte:ndx_capture:<date>, reused — this book
adds no capture), QQQ bars x ratio for triggers, every record
stamped proxy. PLTR is NOT APPLICABLE — no TM GEX or apex source
exists for it; it is never proxied and never silently dropped
(it stands in the state summary with its reason).

Staleness is a data gap, never a silent zero (the 2026-12-16
Magnet-0 lesson, applied book-wide): an input that should exist
but is stale/missing at the 11:00 CT cutoff makes the name-day a
counted data gap, not a selection outcome. A fresh apex snapshot
with no magnet on the trade side is a no-trade (magnet_missing).

Gate: FLIP_MAGNET_ENABLED (default OFF), armed on the engine only.
With the flag off, scan() is a no-op. Wiring: an engine pre-ICT
unit (its own transaction via Engine._pre_ict_unit), exactly like
the structural shadow. Sample rule: episodes form only on counted
sessions — a name-day counts when the book was already
bootstrapped before that day's 09:35 CT selection; no backfill.
"""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .daily_spread import decide, first_crossing, five_min_bars
from .market import number, session as market_session
from .store import events, identity
from .store import flip_magnet_episodes as episodes
from .structural_0dte import NDX_CAPTURE_PREFIX, validate_capture

VERSION = 'flip-magnet-v1'
KIND = 'flip_magnet'
STATE_KEY = 'flip_magnet:state'
DAY_PREFIX = 'flip_magnet:day:'
SCANNED_KEY = 'flip_magnet:scanned_at'
CT = ZoneInfo('America/Chicago')

QTY = 2
STRIKES_INSIDE = 3
TP_FRAC = 0.75               # of the spread's actual width
STOP_FRAC = 0.50             # of the booked debit (SPY book's rule)
GEX_STALE_S = 900            # mirrors tm_gex.STALE_S
APEX_STALE_S = 1800          # the SPY book's apex standard
SCAN_THROTTLE = 20

SELECT_MIN = 9 * 60 + 35         # 09:35 CT
SELECT_CUTOFF_MIN = 11 * 60      # 11:00 CT
TRIGGER_CUTOFF_MIN = 14 * 60     # 14:00 CT
HARD_EXIT_MIN = 14 * 60 + 55     # 14:55 CT (scorer-side)

# name -> (eligible weekdays Mon=0..Fri=4, bar symbol, OCC root,
#          level source). PLTR is deliberately absent from the
# machinery and present in NOT_APPLICABLE below.
NAMES = {
    'QQQ':  ((0, 1, 2, 3, 4), 'QQQ', 'QQQ', 'native'),
    'NDX':  ((0, 1, 2, 3, 4), 'QQQ', 'NDXP', 'qqq_proxy'),
    'NVDA': ((0, 2, 4), 'NVDA', 'NVDA', 'native'),
    'AMZN': ((0, 2, 4), 'AMZN', 'AMZN', 'native'),
    'AMD':  ((0, 2, 4), 'AMD', 'AMD', 'native'),
    'TSLA': ((0, 2, 4), 'TSLA', 'TSLA', 'native'),
    'MSFT': ((0, 2, 4), 'MSFT', 'MSFT', 'native'),
}
NAME_ORDER = ['QQQ', 'NDX', 'NVDA', 'AMZN', 'AMD', 'TSLA', 'MSFT']
NOT_APPLICABLE = {
    'PLTR': 'no TM GEX flip or apex magnet source exists for PLTR; '
            'excluded by registration SS2, never proxied',
}


def _ct_day(now):
    return datetime.fromtimestamp(now, CT).date().isoformat()


def _ct_minutes(now):
    dt = datetime.fromtimestamp(now, CT)
    return dt.hour * 60 + dt.minute


def _ct_ts(date_str, minute):
    base = datetime.fromisoformat(date_str).replace(tzinfo=CT)
    return (base + timedelta(minutes=minute)).timestamp()


def _weekday(date_str):
    return datetime.fromisoformat(date_str).date().weekday()


def _calendar_eligible(name, date_str):
    """Session exists and the weekday is one of the name's — with
    the holiday shift: when a scheduled weekday later in the week
    is not a session and today is the week's last session, today
    carries the name's session (the Mon/Wed/Fri names' Christmas-
    week expiry lands Thu 2026-12-24)."""
    if market_session(date_str) is None:
        return False
    d = datetime.fromisoformat(date_str).date()
    wd = d.weekday()
    days = NAMES[name][0]
    if wd in days:
        return True
    later = [w for w in days if w > wd]
    if not later:
        return False
    if not any(market_session((d + timedelta(days=w - wd)).isoformat())
               is None for w in later):
        return False                    # no scheduled day was lost
    for w in range(wd + 1, 5):          # today must be the last one
        if market_session((d + timedelta(days=w - wd)).isoformat()) \
                is not None:
            return False
    return True


# ---------------------------------------------------------------------------
# Pure structure helpers (unit-tested directly).

def strongest_magnet(levels, spot, side):
    """Strongest apex score magnet on the trade side of spot
    (highest score; nearest wins ties) — the Daily Spread book's
    magnet rule verbatim. None when no apex level sits on the side."""
    best = None
    for r in levels or []:
        if not isinstance(r, dict) or r.get('kind') != 'apex':
            continue
        px, score = number(r.get('price')), number(r.get('score'))
        if px is None or score is None:
            continue
        if side == 'put' and px >= spot:
            continue
        if side == 'call' and px <= spot:
            continue
        rank = (score, -abs(px - spot))
        if best is None or rank > best[0]:
            best = (rank, {'price': px, 'score': score})
    return best[1] if best else None


def build_structure(strikes, side, magnet_level):
    """(structure, reason): short leg = the listed strike nearest
    the magnet level (ties go to the strike inside, toward spot);
    long leg = STRIKES_INSIDE listed strikes inside the short leg
    on the grid. Width is the pair's actual point distance."""
    grid = sorted({float(s) for s in (strikes or []) if s and s > 0})
    if not grid or magnet_level is None:
        return None, 'no_grid'
    if side == 'put':       # magnet below spot; inside is upward
        short = min(grid, key=lambda s: (abs(s - magnet_level), -s))
    else:                   # magnet above spot; inside is downward
        short = min(grid, key=lambda s: (abs(s - magnet_level), s))
    i = grid.index(short)
    if side == 'put':
        if i + STRIKES_INSIDE >= len(grid):
            return None, 'insufficient_strikes'
        long = grid[i + STRIKES_INSIDE]
    else:
        if i - STRIKES_INSIDE < 0:
            return None, 'insufficient_strikes'
        long = grid[i - STRIKES_INSIDE]
    width = abs(long - short)
    if width <= 0:
        return None, 'zero_width'
    return {'short': short, 'long': long, 'width': width,
            'tp_value': round(TP_FRAC * width, 4)}, None


def occ_symbol(root, date_str, side, strike):
    ymd = date_str[2:4] + date_str[5:7] + date_str[8:10]
    return '%s%s%s%08d' % (root, ymd, 'C' if side == 'call' else 'P',
                           int(round(strike * 1000)))


# ---------------------------------------------------------------------------
# Morning inputs.

def _chain_open_payload(db, c, name, date_str):
    key = 'chain_open:%s:%s' % (date_str, name)
    return c.execute(select(events.c.payload).where(
        events.c.key == key)).scalar_one_or_none()


def _strikes_from_chain(payload, date_str, side):
    strikes = []
    any_today = False
    for ct in (payload or {}).get('contracts') or []:
        if ct.get('expiry') != date_str:
            continue
        any_today = True
        typ = {'call': 'call', 'put': 'put',
               'C': 'call', 'P': 'put'}.get(ct.get('type'))
        if typ == side and ct.get('strike'):
            strikes.append(float(ct['strike']))
    return strikes, any_today


def _gex_row(db, c, sym, now):
    """(row, block_reason): the tmgex snapshot when fresh and
    usable, else the reason it cannot decide a selection."""
    row = db.get(c, 'tmgex:' + sym, {}) or {}
    received = number(row.get('received')) or 0
    if not row or now - received > GEX_STALE_S:
        return None, 'gex_stale'
    if number(row.get('spot')) is None \
            or number(row.get('flip_src')) is None:
        return None, 'gex_unusable'
    return row, None


def _apex_row(db, c, sym, now):
    row = db.get(c, 'apex:' + sym, {}) or {}
    received = number(row.get('received')) or 0
    if not row or now - received > APEX_STALE_S:
        return None, 'apex_stale'
    return row, None


def _build_day_state(db, c, name, date_str, counted, now):
    """Decide one name-day from the morning inputs. Returns
    (record, definitive, block_reason). While an input is stale or
    missing the attempt is not definitive — the caller retries on
    later passes inside the selection window and, at the cutoff,
    books the day as a data gap with the blocking reason (never a
    selection outcome). Decided records carry status one of:
    selected / no_trade / data_gap / no_expiry."""
    _days, _barsym, root, source = NAMES[name]
    base = {'name': name, 'date': date_str, 'version': VERSION,
            'counted': counted, 'built_at': now, 'expiry': date_str,
            'proxy': source == 'qqq_proxy', 'level_source': source}
    proxy_block = {}
    if source == 'qqq_proxy':
        cap = db.get(c, NDX_CAPTURE_PREFIX + date_str)
        if cap is None:
            return None, False, 'ndx_capture_missing'
        ok, _err = validate_capture(cap)
        if not ok:
            return ({**base, 'status': 'data_gap', 'session': True,
                     'reason': 'ndx_capture_malformed'}, True, None)
        ratio = cap.get('ratio')
        proxy_block = {'ratio': ratio, 'oi_date': cap.get('oi_date'),
                       'ndx_close': cap.get('ndx_close'),
                       'qqq_close': cap.get('qqq_close'),
                       'capture_at': cap.get('captured_at')}
        grid = sorted(float(k) for k in (cap.get('oi') or {}))
        if not grid:
            return ({**base, 'status': 'data_gap', 'session': True,
                     'reason': 'ndx_capture_empty', **proxy_block},
                    True, None)
        level_sym = 'QQQ'
    else:
        level_sym = name
    gex, block = _gex_row(db, c, level_sym, now)
    if gex is None:
        return None, False, block
    apex, block = _apex_row(db, c, level_sym, now)
    if apex is None:
        return None, False, block
    spot_q = number(gex.get('spot'))
    flip_q = number(gex.get('flip_src'))
    ratio = proxy_block.get('ratio') or 1.0
    spot = spot_q * ratio
    flip = flip_q * ratio
    rec = {**base, 'session': True,
           'spot': spot, 'flip': flip,
           'total_gex': number(gex.get('total_gex')),
           'gex_bias': gex.get('bias'),
           'gex_received': number(gex.get('received')),
           'gex_source_ts': gex.get('source_ts'),
           'apex_received': number(apex.get('received')),
           'apex_age_s': round(now - (number(apex.get('received'))
                                      or now), 1),
           **proxy_block}
    if source == 'qqq_proxy':
        rec['qqq_spot'] = spot_q
        rec['qqq_flip'] = flip_q
    side, reason = decide(spot, flip)
    if side is None:
        return ({**rec, 'status': 'no_trade', 'reason': reason},
                True, None)
    rec['side'] = side
    magnet_q = strongest_magnet(apex.get('levels'), spot_q, side)
    if magnet_q is None:
        return ({**rec, 'status': 'no_trade',
                 'reason': 'magnet_missing'}, True, None)
    rec['magnet'] = {'price': magnet_q['price'] * ratio,
                     'score': magnet_q['score']}
    if source == 'qqq_proxy':
        rec['magnet']['qqq_price'] = magnet_q['price']
    if source != 'qqq_proxy':
        payload = _chain_open_payload(db, c, name, date_str)
        if payload is None:
            return None, False, 'chain_missing'
        grid, any_today = _strikes_from_chain(payload, date_str, side)
        if not any_today:
            return ({**rec, 'status': 'no_expiry', 'session': False,
                     'reason': 'no_same_day_expiry'}, True, None)
        if not grid:
            return None, False, 'chain_missing'
        rec['strikes_source'] = 'chain_open'
    else:
        rec['strikes_source'] = 'ndx_capture'
    structure, sreason = build_structure(grid, side,
                                         rec['magnet']['price'])
    if structure is None:
        return ({**rec, 'status': 'no_trade', 'reason': sreason},
                True, None)
    rec.update({'status': 'selected',
                'long_strike': structure['long'],
                'short_strike': structure['short'],
                'width': structure['width'],
                'tp_value': structure['tp_value'],
                'trigger': structure['long'],
                'long_symbol': occ_symbol(root, date_str, side,
                                          structure['long']),
                'short_symbol': occ_symbol(root, date_str, side,
                                           structure['short']),
                'bars_after': now})
    return rec, True, None


# ---------------------------------------------------------------------------
# Bars: the collectors' 1-minute bar_window (recent 'bar' events as
# fallback) aggregated by the Daily Spread book's own five-minute
# machinery — one aggregation stack for the house.

def _one_min_bars(db, c, symbol):
    out = []
    window = db.get(c, 'bar_window:' + symbol, []) or []
    for row in window:
        try:
            ts, o, h, l, cl = row[0], row[1], row[2], row[3], row[4]
        except (IndexError, TypeError):
            continue
        if None in (ts, o, h, l, cl):
            continue
        out.append({'ts': ts, 'o': o, 'h': h, 'l': l, 'c': cl})
    if out:
        return sorted(out, key=lambda b: b['ts'])
    for r in db.recent(c, 'bar', symbol, limit=800):
        p = r.get('payload') or {}
        if None in (r.get('ts'), p.get('o'), p.get('h'), p.get('l'),
                    p.get('c')):
            continue
        out.append({'ts': r['ts'], 'o': p['o'], 'h': p['h'],
                    'l': p['l'], 'c': p['c']})
    return sorted(out, key=lambda b: b['ts'])


def _bars5(db, c, rec, hours, now):
    bars = _one_min_bars(db, c, NAMES[rec['name']][1])
    if rec['name'] == 'NDX':
        ratio = rec.get('ratio') or 1.0
        bars = [{'ts': b['ts'], 'o': b['o'] * ratio,
                 'h': b['h'] * ratio, 'l': b['l'] * ratio,
                 'c': b['c'] * ratio} for b in bars]
    return five_min_bars(bars, hours[0], hours[1], now)


# ---------------------------------------------------------------------------
# Events + episodes.

_EVENT_FIELDS = ('name', 'date', 'status', 'reason', 'counted',
                 'session', 'side', 'spot', 'flip', 'magnet',
                 'long_strike', 'short_strike', 'width', 'tp_value',
                 'long_symbol', 'short_symbol', 'proxy', 'ratio',
                 'oi_date', 'total_gex', 'gex_bias', 'gex_received',
                 'gex_source_ts', 'apex_received', 'apex_age_s',
                 'strikes_source', 'selected_at', 'expiry')


def _event(db, c, name, kind, now, body):
    db.append(c, KIND, VERSION, name, now, body,
              key=identity(KIND, name, kind, body.get('date')))


def _day_state_event(db, c, rec, now):
    body = {'event': 'day_state'}
    for f in _EVENT_FIELDS:
        body[f] = rec.get(f)
    body['selected_at'] = rec.get('built_at')
    _event(db, c, rec['name'], 'day_state', now, body)


def _stamp_trigger(db, c, rec, bar, now):
    name, date_str = rec['name'], rec['date']
    trig = {'bar_end': bar['end'], 'close': bar['c'], 'at': now}
    rec['trigger'] = trig
    rec['status'] = 'triggered'
    p = {'id': identity('flip-magnet-episode-v1', name, date_str),
         'version': VERSION, 'strategy': 'flip-magnet-multiname',
         'symbol': name, 'underlying': name, 'status': 'triggered',
         'created_at': now, 'updated_at': now,
         'selection': {f: rec.get(f) for f in _EVENT_FIELDS},
         'trigger': trig}
    stmt = db.insert(episodes).values(
        id=p['id'], underlying=name, status='triggered',
        created=now, updated=now, payload=p)
    res = c.execute(stmt.on_conflict_do_nothing(index_elements=['id']))
    if res.rowcount == 0:
        return
    _event(db, c, name, 'trigger', now,
           {'event': 'trigger', 'date': date_str, 'name': name,
            'counted': rec['counted'], 'side': rec['side'],
            'long_strike': rec['long_strike'],
            'short_strike': rec['short_strike'],
            'width': rec['width'], 'tp_value': rec['tp_value'],
            'long_symbol': rec['long_symbol'],
            'short_symbol': rec['short_symbol'],
            'flip': rec['flip'], 'magnet': rec.get('magnet'),
            'spot': rec['spot'], 'proxy': rec['proxy'],
            'ratio': rec.get('ratio'), 'oi_date': rec.get('oi_date'),
            'episode_id': p['id'], 'trigger_ts': bar['end'],
            'trigger_close': bar['c']})


def _feed_day(db, c, rec, hours, now):
    """Trigger / invalidation / expiry stamping for one decided
    day. Mutates the record; the caller persists it. Feeding runs
    only on counted days (registration SS7 — no backfill)."""
    actions = []
    date_str = rec['date']
    if rec['status'] == 'selected':
        bars5 = _bars5(db, c, rec, hours, now)
        bar = first_crossing(bars5, rec['side'], rec['long_strike'],
                             rec.get('bars_after', rec['built_at']))
        if bar and bar['end'] <= _ct_ts(date_str, TRIGGER_CUTOFF_MIN):
            _stamp_trigger(db, c, rec, bar, now)
            actions.append('triggered')
        elif _ct_minutes(now) >= TRIGGER_CUTOFF_MIN:
            rec['status'] = 'expired_no_trigger'
            rec['ended_at'] = now
            _event(db, c, rec['name'], 'expired_no_trigger', now,
                   {'event': 'expired_no_trigger', 'date': date_str,
                    'name': rec['name'], 'counted': rec['counted'],
                    'side': rec['side'],
                    'long_strike': rec['long_strike']})
            actions.append('expired_no_trigger')
    if rec['status'] == 'triggered' and not rec.get('invalidation'):
        bars5 = _bars5(db, c, rec, hours, now)
        against = 'call' if rec['side'] == 'put' else 'put'
        bar = first_crossing(bars5, against, rec['flip'],
                             rec['trigger']['bar_end'])
        if bar:
            rec['invalidation'] = {'bar_end': bar['end'],
                                   'close': bar['c'], 'at': now}
            _event(db, c, rec['name'], 'invalidation', now,
                   {'event': 'invalidation', 'date': date_str,
                    'name': rec['name'], 'counted': rec['counted'],
                    'episode_id': identity('flip-magnet-episode-v1',
                                            rec['name'], date_str),
                    'invalidation_ts': bar['end'],
                    'invalidation_close': bar['c']})
            actions.append('invalidation')
    return actions


# ---------------------------------------------------------------------------
# State summary + the scan driver.

def _counted_for(book, date_str):
    """A name-day counts when the book was bootstrapped before that
    day's 09:35 CT selection (registration SS7 — no backfill)."""
    boot = book.get('bootstrap_at')
    if boot is None:
        return False
    return boot < _ct_ts(date_str, SELECT_MIN)


def _write_state(db, c, now, book):
    rows = c.execute(select(episodes.c.payload)).scalars().all()
    trig = {}
    for p in rows:
        trig[p['symbol']] = trig.get(p['symbol'], 0) + 1
    per_name = {}
    for name in NAME_ORDER:
        pn = book.get('per_name', {}).get(name, {})
        per_name[name] = {
            'applicable': True,
            'level_source': NAMES[name][3],
            'first_counted_session': pn.get('first_counted_session'),
            'counted_sessions': pn.get('counted_sessions', 0),
            'selections': pn.get('selections', 0),
            'no_trade': pn.get('no_trade', {}),
            'day_gaps': pn.get('day_gaps', 0),
            'triggers': trig.get(name, 0)}
    for name, reason in NOT_APPLICABLE.items():
        per_name[name] = {'applicable': False,
                          'status': 'not_applicable',
                          'reason': reason}
    state = {'version': VERSION, 'at': now,
             'bootstrap_at': book.get('bootstrap_at'),
             'counts': {'day_states': book.get('day_states', 0),
                        'day_gaps': book.get('day_gaps', 0),
                        'triggers': len(rows)},
             'per_name': per_name}
    db.put(c, STATE_KEY, state)
    return state


def _finalize_gaps(db, c, book, today, now):
    """For each past date not yet finalized: any calendar-eligible
    name with no decided day state is an engine-missed data gap
    (counted, reported — registration SS3); advances the
    watermark."""
    done = book.get('gap_finalized_through')
    end = datetime.fromisoformat(today).date()
    if done is None:
        book['gap_finalized_through'] = (end - timedelta(days=1)) \
            .isoformat()
        db.put(c, STATE_KEY + ':book', book)
        return
    d = datetime.fromisoformat(done).date() + timedelta(days=1)
    while d < end:
        date_str = d.isoformat()
        for name in NAME_ORDER:
            if not _calendar_eligible(name, date_str):
                continue
            if db.get(c, DAY_PREFIX + name + ':' + date_str) is None:
                _event(db, c, name, 'day_gap', now,
                       {'event': 'day_gap', 'date': date_str,
                        'name': name, 'reason': 'no_day_state',
                        'counted': _counted_for(book, date_str)})
                book['day_gaps'] = book.get('day_gaps', 0) + 1
                pn = book.setdefault('per_name', {}).setdefault(
                    name, {})
                pn['day_gaps'] = pn.get('day_gaps', 0) + 1
        book['gap_finalized_through'] = date_str
        d += timedelta(days=1)
    db.put(c, STATE_KEY + ':book', book)


def scan(db, c, cfg, now=None):
    """One live pass: decide today's name-days from the morning
    inputs, feed selected days' trigger/invalidation machines,
    finalize prior days' gap accounting, rewrite the state summary.
    Runs inside the caller's (engine unit) transaction. A no-op
    unless the book's own flag is on."""
    now = now or time.time()
    if not getattr(cfg, 'flip_magnet_enabled', False):
        return {'ran': False, 'reason': 'disabled'}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < SCAN_THROTTLE:
        return {'ran': False, 'reason': 'throttled'}
    db.put(c, SCANNED_KEY, now)
    book = db.get(c, STATE_KEY + ':book', {})
    if 'bootstrap_at' not in book:
        book['bootstrap_at'] = now
        book.setdefault('per_name', {})
        db.put(c, STATE_KEY + ':book', book)
    today = _ct_day(now)
    hours = market_session(today)
    summary = {'ran': True, 'date': today, 'actions': []}
    if not hours:
        db.put(c, STATE_KEY, {'version': VERSION, 'at': now,
                              'date': today, 'no_session': True,
                              'bootstrap_at': book.get('bootstrap_at'),
                              'per_name': {n: {'applicable': False,
                                               'status': 'not_applicable',
                                               'reason': r}
                                           for n, r in
                                           NOT_APPLICABLE.items()}})
        return summary
    mins = _ct_minutes(now)
    for name in NAME_ORDER:
        if not _calendar_eligible(name, today):
            continue
        dkey = DAY_PREFIX + name + ':' + today
        rec = db.get(c, dkey)
        if rec is None and mins >= SELECT_MIN:
            counted = _counted_for(book, today)
            rec, definitive, block = _build_day_state(
                db, c, name, today, counted, now)
            if not definitive:
                if mins >= SELECT_CUTOFF_MIN:
                    rec = {'name': name, 'date': today,
                           'version': VERSION, 'counted': counted,
                           'built_at': now, 'expiry': today,
                           'session': True, 'status': 'data_gap',
                           'reason': block,
                           'proxy': NAMES[name][3] == 'qqq_proxy',
                           'level_source': NAMES[name][3]}
                    definitive = True
                else:
                    summary['actions'].append(
                        '%s:waiting:%s' % (name, block))
                    rec = None
            if rec is not None:
                db.put(c, dkey, rec)
                book['day_states'] = book.get('day_states', 0) + 1
                _day_state_event(db, c, rec, now)
                pn = book.setdefault('per_name', {}).setdefault(
                    name, {})
                if rec['counted'] and rec.get('session'):
                    if not pn.get('first_counted_session'):
                        pn['first_counted_session'] = today
                    pn['counted_sessions'] = \
                        pn.get('counted_sessions', 0) + 1
                if rec['status'] == 'selected':
                    pn['selections'] = pn.get('selections', 0) + 1
                elif rec['status'] == 'no_trade':
                    nt = pn.setdefault('no_trade', {})
                    nt[rec['reason']] = nt.get(rec['reason'], 0) + 1
                elif rec['status'] == 'data_gap':
                    book['day_gaps'] = book.get('day_gaps', 0) + 1
                    pn['day_gaps'] = pn.get('day_gaps', 0) + 1
                db.put(c, STATE_KEY + ':book', book)
                summary['actions'].append(
                    '%s:%s' % (name, rec['status']))
        if rec is not None and rec.get('counted') \
                and rec.get('status') in ('selected', 'triggered'):
            acts = _feed_day(db, c, rec, hours, now)
            if acts:
                db.put(c, dkey, rec)
                summary['actions'].extend(
                    '%s:%s' % (name, a) for a in acts)
    _finalize_gaps(db, c, book, today, now)
    state = _write_state(db, c, now, book)
    summary['counts'] = state['counts']
    return summary
