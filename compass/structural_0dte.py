"""Structural 0DTE — forward shadow (2026-12-17, Josh).

TRACKING / measurement ONLY: no orders, no live sends, no Discord
alerts, nothing to TradersPost or any broker. This module stamps
signals; fills and exits are simulated from OPRA tape in arrears by
the book's own scorer (hidden_files/structural-0dte-shadow-
2026-12-17/score.py) under the frozen execution terms.

Registered in files/structural-0dte-shadow-registration-2026-12-17.md
(approved by Josh 2026-12-17, exactly as drafted). The design: every
entry is based on FORCED FLOW, never prediction — dealer gamma
hedging around the day's large open-interest strikes, expiry-day
position unwind into the close, and pin/gravity behaviour near
high-OI strikes. No indicator, scanner, or vendor flip/magnet signal
triggers, gates, ranks, or vetoes an entry; TraderMatrix levels are
recorded as context stamps only.

Population: QQQ, NDX (traded as NDXP), NVDA, PLTR, AMZN, AMD, TSLA,
MSFT. A name-day is eligible only when a same-day-expiry contract
exists, morning open interest is in hand with vintage no older than
T-2 sessions, and a dominant strike K* exists (top-OI strike's share
of the expiry's total band OI >= 10%; band = strikes within +/-10%
of the prior close).

OI sources: the morning chain snapshot (chain_open events) for the
equity names; for NDX an OPRA statistics morning capture posted by
the book's capture cron to /api/admin/structural-0dte-ndx-capture
and stored at structural_0dte:ndx_capture:<date>. NDX trigger prices
use live QQQ x the morning NDX/QQQ ratio frozen at that capture from
the prior closes (Josh's decision at sign-off — no direct index
feed); the substitution is stamped on every NDX signal.

Setups (all times ET, underlying on 5-minute bars; entries only
14:30-15:45; NEAR = 0.35% index / 0.75% single, INNER = 0.15% /
0.35%, distances from spot to K*):
- S1 GRAVITY RIDE: at 14:30 spot is outside NEAR; the first 5-minute
  bar close inside NEAR fires toward K* (call if K* above, put if
  below). One per name-day. Build note (frozen in the registration):
  "at 14:30 spot" is the close of the last completed 5-minute bar
  before 14:30; if that close is already inside NEAR, S1 never arms.
- S2 STRIKE REJECTION: spot trades inside INNER during the window
  and the NEXT 5-minute bar closes back outside NEAR on the side it
  approached from; side away from K*. One per name-day; may fire
  even if S1 already fired (independent arms).
- S3 UNWIND BENCHMARK: fires at 15:00 on every eligible name-day,
  on the positioning side at K* (call if call OI >= put OI at K*).

Strike rule (frozen per class): first strike at or beyond the band
on the OTM side — index >= 0.50% OTM, single names >= 1.00% OTM.
Signal timestamp = the end of the firing 5-minute bar (S3: 15:00).

Gate: STRUCTURAL_0DTE_ENABLED (default OFF), armed on the engine
only. With the flag off, scan() is a no-op and this module changes
nothing anywhere. Wiring: an engine pre-ICT unit (its own
transaction via Engine._pre_ict_unit, the 2026-11-15 isolation
pattern), exactly like the futures sweep shadows. Sample rule:
episodes form only on counted sessions — a name-day counts when the
book was already bootstrapped before that day's entry window; no
backfill, ever.
"""
import time
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from .market import NY, day as et_day, session as market_session
from .store import events, identity
from .store import structural_0dte_episodes as episodes

VERSION = 'structural-0dte-v1'
KIND = 'structural_0dte'
STATE_KEY = 'structural_0dte:state'
DAY_PREFIX = 'structural_0dte:day:'
NDX_CAPTURE_PREFIX = 'structural_0dte:ndx_capture:'

# name -> (class, eligible weekdays Mon=0..Fri=4, bar symbol, OCC root)
NAMES = {
    'QQQ':  ('index',  (0, 1, 2, 3, 4), 'QQQ', 'QQQ'),
    'NDX':  ('index',  (0, 1, 2, 3, 4), 'QQQ', 'NDXP'),
    'NVDA': ('single', (0, 2, 4), 'NVDA', 'NVDA'),
    'AMZN': ('single', (0, 2, 4), 'AMZN', 'AMZN'),
    'AMD':  ('single', (0, 2, 4), 'AMD', 'AMD'),
    'TSLA': ('single', (0, 2, 4), 'TSLA', 'TSLA'),
    'MSFT': ('single', (0, 2, 4), 'MSFT', 'MSFT'),
    'PLTR': ('single', (4,), 'PLTR', 'PLTR'),
}
NAME_ORDER = ['QQQ', 'NDX', 'NVDA', 'PLTR', 'AMZN', 'AMD', 'TSLA', 'MSFT']

BANDS = {  # class -> (NEAR, INNER, OTM strike band), fractions of K*/spot
    'index': (0.0035, 0.0015, 0.0050),
    'single': (0.0075, 0.0035, 0.0100),
}
MIN_DOMINANT_SHARE = 0.10
OI_BAND_PCT = 0.10
MAX_OI_SESSIONS_BETWEEN = 1     # vintage no older than T-2 sessions

WIN_LO = 14 * 60 + 30           # 14:30 ET, minutes after midnight
WIN_HI = 15 * 60 + 45           # 15:45 ET: last firing bar starts < WIN_HI
REF_FROM = 14 * 60 + 20         # feed buckets from 14:20 ET (reference bar)
S3_MINUTE = 15 * 60             # 15:00 ET


def _et_ts(date_str, minute):
    base = datetime.fromisoformat(date_str).replace(tzinfo=NY)
    return (base + timedelta(minutes=minute)).timestamp()


def _et_minute(ts):
    dt = datetime.fromtimestamp(ts, NY)
    return dt.hour * 60 + dt.minute


def _weekday(date_str):
    return datetime.fromisoformat(date_str).date().weekday()


def _sessions_between(earlier, later):
    """Sessions strictly between two ISO dates (XNYS calendar)."""
    d = datetime.fromisoformat(earlier).date() + timedelta(days=1)
    end = datetime.fromisoformat(later).date()
    n = 0
    while d < end:
        if market_session(d.isoformat()):
            n += 1
        d += timedelta(days=1)
    return n


def _calendar_eligible(name, date_str):
    if _weekday(date_str) not in NAMES[name][1]:
        return False
    return market_session(date_str) is not None


# ---------------------------------------------------------------------------
# Dominant-strike computation (pure; unit-tested directly).

def dominant_strike(oi_by_strike, prior_close):
    """oi_by_strike: {strike: {'call': x, 'put': y}}. Band = strikes
    within +/-10% of prior_close. Returns None when the band carries
    no OI at all, else a dict with k_star, its call/put OI, the band
    total and the dominant share."""
    if not prior_close or prior_close <= 0:
        return None
    lo, hi = prior_close * (1 - OI_BAND_PCT), prior_close * (1 + OI_BAND_PCT)
    band = {k: v for k, v in oi_by_strike.items() if lo <= k <= hi}
    total = sum((v.get('call') or 0) + (v.get('put') or 0)
                for v in band.values())
    if total <= 0:
        return None
    k_star = max(band, key=lambda k: (band[k].get('call') or 0)
                 + (band[k].get('put') or 0))
    top = band[k_star]
    return {'k_star': k_star, 'k_call_oi': top.get('call') or 0,
            'k_put_oi': top.get('put') or 0,
            'band_oi_total': total,
            'k_share': ((top.get('call') or 0) + (top.get('put') or 0))
                       / total,
            'strikes': sorted(band)}


def pick_strike(strikes, spot, side, band_pct):
    """First listed strike at or beyond band_pct OTM from spot, or
    None. side: 'call' (strikes above) or 'put' (below)."""
    if spot is None or spot <= 0:
        return None
    if side == 'call':
        threshold = spot * (1 + band_pct)
        cands = [k for k in strikes if k >= threshold]
        return min(cands) if cands else None
    threshold = spot * (1 - band_pct)
    cands = [k for k in strikes if k <= threshold]
    return max(cands) if cands else None


def occ_symbol(root, date_str, side, strike):
    ymd = date_str[2:4] + date_str[5:7] + date_str[8:10]
    return '%s%s%s%08d' % (root, ymd, 'C' if side == 'call' else 'P',
                           int(round(strike * 1000)))


def validate_capture(payload):
    """Schema check for the NDXP morning capture POST. Returns
    (ok, error). The capture script is the only writer; a malformed
    payload must never reach the state the engine reads."""
    if not isinstance(payload, dict):
        return False, 'payload_not_object'
    date_str = payload.get('date')
    if not isinstance(date_str, str) or len(date_str) != 10:
        return False, 'missing_date'
    oi = payload.get('oi')
    if not isinstance(oi, dict) or not oi:
        return False, 'missing_oi'
    for k, v in oi.items():
        try:
            float(k)
        except (TypeError, ValueError):
            return False, 'bad_strike_key'
        if not isinstance(v, dict) or not all(
                isinstance(v.get(s), (int, float)) for s in ('call', 'put')):
            return False, 'bad_oi_row'
    for f in ('oi_date', 'ratio', 'ndx_close', 'qqq_close'):
        if not isinstance(payload.get(f), (int, float, str)):
            return False, 'missing_' + f
    if not isinstance(payload.get('expiries'), list) \
            or date_str not in payload['expiries']:
        return False, 'date_not_in_expiries'
    return True, None


# ---------------------------------------------------------------------------
# Morning inputs.

def _chain_open_payload(db, c, name, date_str):
    key = 'chain_open:%s:%s' % (date_str, name)
    row = c.execute(select(events.c.payload).where(
        events.c.key == key)).scalar_one_or_none()
    return row


def _oi_from_chain(payload, date_str):
    """({strike: {call, put}}, oi_date, strikes_all) from a chain_open
    payload's same-day-expiry contracts."""
    oi = {}
    oi_dates = []
    for ct in payload.get('contracts') or []:
        if ct.get('expiry') != date_str:
            continue
        strike, o = ct.get('strike'), ct.get('oi')
        if strike is None:
            continue
        side = {'call': 'call', 'put': 'put',
                'C': 'call', 'P': 'put'}.get(ct.get('type'))
        if side is None:
            continue
        row = oi.setdefault(float(strike), {'call': 0, 'put': 0})
        row[side] += o or 0
        if ct.get('oi_date'):
            oi_dates.append(ct['oi_date'])
    return oi, (max(oi_dates) if oi_dates else None)


def _oi_from_capture(cap):
    oi = {}
    for k, v in (cap.get('oi') or {}).items():
        oi[float(k)] = {'call': v.get('call') or 0,
                        'put': v.get('put') or 0}
    return oi


def _tm_context(db, c, name):
    """TraderMatrix flip/magnet for the name from the apex feed, when
    present. Context stamp ONLY — never a gate (registration §1)."""
    try:
        latest = db.get(c, 'apex_magnet:latest', {}) or {}
        for row in latest.get('rows') or []:
            if isinstance(row, dict) and row.get('symbol') == name:
                return {'flip': row.get('flip', row.get('gamma_flip')),
                        'magnet': row.get('magnet',
                                          row.get('magnet_target'))}
    except Exception:
        pass
    return None


def _vintage_gap(oi_date, date_str):
    """None when the OI vintage satisfies §2 (no older than T-2
    sessions), else the gap reason."""
    if not oi_date:
        return 'oi_vintage_unknown'
    if oi_date >= date_str:
        return 'oi_vintage_future'
    if _sessions_between(oi_date, date_str) > MAX_OI_SESSIONS_BETWEEN:
        return 'oi_vintage_stale'
    return None


def _build_day_state(db, c, cfg, name, date_str, counted, now):
    """Decide one name-day from the morning inputs. Returns the day
    state dict, or None when the deciding input has not landed yet
    (the caller retries on a later scan). Decided states — eligible,
    clean-ineligible, and data-gap — are all returned and persisted
    by the caller; gap states carry gap=True (§2)."""
    cls = NAMES[name][0]
    base = {'name': name, 'date': date_str, 'class': cls,
            'counted': counted, 'built_at': now}
    if name == 'NDX':
        cap = db.get(c, NDX_CAPTURE_PREFIX + date_str)
        if cap is None:
            return None                     # capture has not landed
        ok, _err = validate_capture(cap)
        if not ok:
            return {**base, 'eligible': False, 'gap': True,
                    'reason': 'ndx_capture_malformed'}
        oi = _oi_from_capture(cap)
        oi_date = cap.get('oi_date')
        prior_close = cap.get('ndx_close')
        extra = {'oi_source': 'opra_statistics_capture',
                 'ratio': cap.get('ratio'),
                 'ndx_close': cap.get('ndx_close'),
                 'qqq_close': cap.get('qqq_close'),
                 'capture_at': cap.get('captured_at')}
    else:
        payload = _chain_open_payload(db, c, name, date_str)
        if payload is None:
            return None                     # snapshot has not landed
        oi, oi_date = _oi_from_chain(payload, date_str)
        prior_close = payload.get('underlying_close')
        extra = {'oi_source': 'chain_open', 'ratio': None}
        if not oi:
            return {**base, 'eligible': False, 'gap': False,
                    'reason': 'no_same_day_expiry', **extra}
    if not prior_close:
        return {**base, 'eligible': False, 'gap': True,
                'reason': 'no_prior_close', **extra}
    dom = dominant_strike(oi, prior_close)
    if dom is None:
        return {**base, 'eligible': False, 'gap': True,
                'reason': 'oi_all_zero', 'oi_date': oi_date, **extra}
    gap = _vintage_gap(oi_date, date_str)
    if gap:
        return {**base, 'eligible': False, 'gap': True, 'reason': gap,
                'oi_date': oi_date, **extra}
    if dom['k_share'] < MIN_DOMINANT_SHARE:
        return {**base, 'eligible': False, 'gap': False,
                'reason': 'no_dominant_strike', 'oi_date': oi_date,
                'prior_close': prior_close, **dom, **extra}
    return {**base, 'eligible': True, 'gap': False, 'reason': None,
            'oi_date': oi_date, 'prior_close': prior_close,
            'tm_context': _tm_context(db, c, name),
            'machine': {'fed_through': None, 'ref_close': None,
                        'prev_close': None, 's1_armed': None,
                        's1_fired': False, 's2_touched': False,
                        's2_touch_bar': None, 's2_side': None,
                        's2_fired': False, 's3_fired': False},
            **dom, **extra}


# ---------------------------------------------------------------------------
# Bars: the collectors' 1-minute bar_window (recent 'bar' events as
# fallback), aggregated to ET 5-minute buckets — the daily_spread
# pattern, generalised per symbol.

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


def five_min_buckets(bars, date_str):
    """Completed-candidate 5-minute buckets for one ET date, from
    14:20 ET on. Bucket completeness is the caller's check (a bucket
    is fed only once its end <= now)."""
    lo = _et_ts(date_str, REF_FROM)
    hi = _et_ts(date_str, WIN_HI)
    buckets = {}
    for b in bars:
        if b['ts'] < lo or b['ts'] >= hi:
            continue
        start = int(b['ts'] // 300) * 300
        cur = buckets.get(start)
        if cur is None:
            buckets[start] = {'start': start, 'o': b['o'], 'h': b['h'],
                              'l': b['l'], 'c': b['c']}
        else:
            cur['h'] = max(cur['h'], b['h'])
            cur['l'] = min(cur['l'], b['l'])
            cur['c'] = b['c']
    return [buckets[k] for k in sorted(buckets)]


# ---------------------------------------------------------------------------
# Signal stamping.

def _event(db, c, name, kind, now, body):
    db.append(c, KIND, VERSION, name, now, body,
              key=identity(KIND, name, kind, body.get('date'),
                           body.get('setup'), body.get('signal_ts')))


def _fire(db, c, day, setup, side, spot, signal_ts, now):
    """Stamp one signal: episode row + signal event. Returns the
    episode payload, or None when no listed strike satisfies the
    OTM rule (recorded as an unexpressed-signal event instead —
    counted, never silent)."""
    name, date_str = day['name'], day['date']
    cls = NAMES[name][0]
    _near, _inner, otm = BANDS[cls]
    strike = pick_strike(day['strikes'], spot, side, otm)
    common = {'date': date_str, 'setup': setup, 'side': side,
              'spot': spot, 'k_star': day['k_star'],
              'k_call_oi': day['k_call_oi'], 'k_put_oi': day['k_put_oi'],
              'band_oi_total': day['band_oi_total'],
              'k_share': day['k_share'], 'oi_date': day['oi_date'],
              'oi_source': day['oi_source'],
              'prior_close': day['prior_close'],
              'tm_context': day.get('tm_context'),
              'counted': day['counted']}
    if name == 'NDX':
        common['spot_source'] = 'qqq_x_ratio'
        common['ratio'] = day.get('ratio')
        common['ndx_close'] = day.get('ndx_close')
        common['qqq_close'] = day.get('qqq_close')
    if strike is None:
        _event(db, c, name, 'signal_unexpressed', now,
               {**common, 'event': 'signal_unexpressed',
                'signal_ts': signal_ts, 'reason': 'no_strike_beyond_band'})
        return None
    contract = occ_symbol(NAMES[name][3], date_str, side, strike)
    p = {'id': identity('structural-0dte-episode-v1', name, date_str,
                        setup),
         'version': VERSION, 'strategy': 'structural-0dte-shadow',
         'symbol': name, 'underlying': name, 'status': 'signaled',
         'created_at': now, 'updated_at': now,
         'signal': {**common, 'strike': strike, 'contract': contract,
                    'expiry': date_str, 'signal_ts': signal_ts}}
    stmt = db.insert(episodes).values(
        id=p['id'], underlying=name, status='signaled', created=now,
        updated=now, payload=p)
    res = c.execute(stmt.on_conflict_do_nothing(index_elements=['id']))
    if res.rowcount == 0:
        row = c.execute(select(episodes.c.payload).where(
            episodes.c.id == p['id'])).scalars().first()
        return row
    _event(db, c, name, 'signal', now,
           {**common, 'event': 'signal', 'strike': strike,
            'contract': contract, 'expiry': date_str,
            'signal_ts': signal_ts, 'episode_id': p['id']})
    return p


def _feed_day(db, c, day, now):
    """Feed newly completed 5-minute buckets into one eligible,
    counted name-day's machine and stamp any signals. Mutates and
    returns the day state (the caller persists it)."""
    name, date_str = day['name'], day['date']
    cls = NAMES[name][0]
    near, inner, _otm = BANDS[cls]
    k_star = day['k_star']
    near_abs, inner_abs = k_star * near, k_star * inner
    m = day['machine']
    ratio = day.get('ratio') or 1.0
    bars = _one_min_bars(db, c, NAMES[name][2])
    if name == 'NDX':
        bars = [{'ts': b['ts'], 'o': b['o'] * ratio, 'h': b['h'] * ratio,
                 'l': b['l'] * ratio, 'c': b['c'] * ratio} for b in bars]
    fired = []
    for b in five_min_buckets(bars, date_str):
        if b['start'] + 300 > now:
            continue                        # bucket not complete yet
        if m['fed_through'] is not None and b['start'] <= m['fed_through']:
            continue
        minute = _et_minute(b['start'])
        if minute < WIN_LO:
            m['ref_close'] = b['c']         # last pre-window close wins
            m['prev_close'] = b['c']
            m['fed_through'] = b['start']
            continue
        # --- S3 (15:00 stamp; spot = the prior bucket's close) ---
        if not m['s3_fired'] and minute >= S3_MINUTE:
            spot = m['prev_close'] if m['prev_close'] is not None \
                else b['o']
            side = 'call' if day['k_call_oi'] >= day['k_put_oi'] \
                else 'put'
            p = _fire(db, c, day, 'S3', side, spot,
                      _et_ts(date_str, S3_MINUTE), now)
            m['s3_fired'] = True
            if p:
                fired.append('S3')
        # --- S2 touch (bar range reaches inside INNER) ---
        if not m['s2_touched'] \
                and b['l'] <= k_star + inner_abs \
                and b['h'] >= k_star - inner_abs:
            m['s2_touched'] = True
            m['s2_touch_bar'] = b['start']
            anchor = m['prev_close'] if m['prev_close'] is not None \
                else b['o']
            m['s2_side'] = 'below' if anchor < k_star else 'above'
        # --- S2 rejection close (a LATER bar, per the registration) ---
        elif m['s2_touched'] and not m['s2_fired']:
            if m['s2_side'] == 'below' and b['c'] < k_star - near_abs:
                p = _fire(db, c, day, 'S2', 'put', b['c'],
                          b['start'] + 300, now)
                m['s2_fired'] = True
                if p:
                    fired.append('S2')
            elif m['s2_side'] == 'above' and b['c'] > k_star + near_abs:
                p = _fire(db, c, day, 'S2', 'call', b['c'],
                          b['start'] + 300, now)
                m['s2_fired'] = True
                if p:
                    fired.append('S2')
        # --- S1 gravity ride ---
        if m['s1_armed'] is None and m['ref_close'] is not None:
            m['s1_armed'] = abs(m['ref_close'] - k_star) / k_star > near
        if m['s1_armed'] and not m['s1_fired'] \
                and abs(b['c'] - k_star) / k_star <= near:
            side = 'call' if k_star >= b['c'] else 'put'
            p = _fire(db, c, day, 'S1', side, b['c'],
                      b['start'] + 300, now)
            m['s1_fired'] = True
            if p:
                fired.append('S1')
        m['prev_close'] = b['c']
        m['fed_through'] = b['start']
    return fired


# ---------------------------------------------------------------------------
# State summary + the scan driver.

def _write_state(db, c, now, book):
    rows = c.execute(select(episodes.c.payload)).scalars().all()
    per_name = {}
    for name in NAME_ORDER:
        pn = book.get('per_name', {}).get(name, {})
        per_name[name] = {
            'first_counted_session': pn.get('first_counted_session'),
            'counted_sessions': pn.get('counted_sessions', 0),
            'day_gaps': pn.get('day_gaps', 0),
            'signaled': 0, 'by_setup': {'S1': 0, 'S2': 0, 'S3': 0}}
    for p in rows:
        pn = per_name.get(p['symbol'])
        if pn is None:
            continue
        pn['signaled'] += 1
        setup = (p.get('signal') or {}).get('setup')
        if setup in pn['by_setup']:
            pn['by_setup'][setup] += 1
    state = {'version': VERSION, 'at': now,
             'bootstrap_at': book.get('bootstrap_at'),
             'counts': {'signaled': len(rows),
                        'day_states': book.get('day_states', 0),
                        'day_gaps': book.get('day_gaps', 0),
                        'feed_gaps': book.get('feed_gaps', 0)},
             'per_name': per_name,
             'ndx_capture': book.get('ndx_capture')}
    db.put(c, STATE_KEY, state)
    return state


def _counted_for(book, date_str, now):
    """A name-day counts when the book was bootstrapped before that
    day's entry window (registration §9 — no backfill)."""
    boot = book.get('bootstrap_at')
    if boot is None:
        return False
    return boot < _et_ts(date_str, WIN_LO)


def _finalize_gaps(db, c, book, today, now):
    """For each past date not yet finalized: any calendar-eligible
    name with no decided day state is an engine-missed data gap
    (counted, reported — §2); any decided day whose machine never
    fed the full window is a feed gap. Advances the watermark."""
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
            day = db.get(c, DAY_PREFIX + name + ':' + date_str)
            if day is None:
                missing = 'ndx_capture' if name == 'NDX' \
                    else 'chain_open'
                _event(db, c, name, 'day_gap', now,
                       {'event': 'day_gap', 'date': date_str,
                        'reason': 'no_day_state', 'missing': missing,
                        'counted': _counted_for(book, date_str, now)})
                book['day_gaps'] = book.get('day_gaps', 0) + 1
                pn = book.setdefault('per_name', {}).setdefault(name, {})
                pn['day_gaps'] = pn.get('day_gaps', 0) + 1
            elif day.get('eligible') and day.get('counted'):
                m = day.get('machine') or {}
                last = _et_ts(date_str, WIN_HI - 5)
                if (m.get('fed_through') or 0) < last:
                    _event(db, c, name, 'feed_gap', now,
                           {'event': 'feed_gap', 'date': date_str,
                            'reason': 'window_feed_incomplete',
                            'fed_through': m.get('fed_through'),
                            'counted': True})
                    book['feed_gaps'] = book.get('feed_gaps', 0) + 1
        book['gap_finalized_through'] = date_str
        d += timedelta(days=1)
    db.put(c, STATE_KEY + ':book', book)


def scan(db, c, cfg, now):
    """One live pass: build today's undecided day states from the
    morning inputs, feed eligible counted name-days' machines over
    newly completed 5-minute buckets, finalize prior days' gap
    accounting, and rewrite the state summary. Runs inside the
    caller's (engine unit) transaction. A no-op unless the book's
    own flag is on."""
    if not getattr(cfg, 'structural_0dte_enabled', False):
        return {'ran': False, 'reason': 'disabled'}
    book = db.get(c, STATE_KEY + ':book', {})
    if 'bootstrap_at' not in book:
        book['bootstrap_at'] = now
        book.setdefault('per_name', {})
        db.put(c, STATE_KEY + ':book', book)
    today = et_day(now)
    built, fired = 0, []
    for name in NAME_ORDER:
        if not _calendar_eligible(name, today):
            continue
        dkey = DAY_PREFIX + name + ':' + today
        day = db.get(c, dkey)
        if day is None:
            day = _build_day_state(db, c, cfg, name, today,
                                   _counted_for(book, today, now), now)
            if day is None:
                continue                    # input not landed yet
            db.put(c, dkey, day)
            built += 1
            book['day_states'] = book.get('day_states', 0) + 1
            _event(db, c, name, 'day_state', now,
                   {'event': 'day_state', 'date': today,
                    'eligible': day['eligible'], 'gap': day['gap'],
                    'reason': day['reason'], 'counted': day['counted'],
                    'k_star': day.get('k_star'),
                    'k_call_oi': day.get('k_call_oi'),
                    'k_put_oi': day.get('k_put_oi'),
                    'band_oi_total': day.get('band_oi_total'),
                    'k_share': day.get('k_share'),
                    'oi_date': day.get('oi_date'),
                    'oi_source': day.get('oi_source'),
                    'prior_close': day.get('prior_close'),
                    'strikes': day.get('strikes'),
                    'ratio': day.get('ratio'),
                    'tm_context': day.get('tm_context')})
            if name == 'NDX':
                book['ndx_capture'] = {
                    'date': today, 'oi_date': day.get('oi_date'),
                    'built_at': now,
                    'eligible': day.get('eligible')}
            pn = book.setdefault('per_name', {}).setdefault(name, {})
            if day['counted'] and day['eligible']:
                if not pn.get('first_counted_session'):
                    pn['first_counted_session'] = today
                pn['counted_sessions'] = pn.get('counted_sessions', 0) + 1
            if day['gap']:
                book['day_gaps'] = book.get('day_gaps', 0) + 1
                pn['day_gaps'] = pn.get('day_gaps', 0) + 1
            db.put(c, STATE_KEY + ':book', book)
        if day.get('eligible') and day.get('counted'):
            before = len(fired)
            fired.extend('%s:%s' % (name, s)
                         for s in _feed_day(db, c, day, now))
            if len(fired) > before or day.get('machine'):
                db.put(c, dkey, day)
    _finalize_gaps(db, c, book, today, now)
    summary = _write_state(db, c, now, book)
    return {'ran': True, 'built': built, 'fired': fired,
            'signaled': summary['counts']['signaled'],
            'day_gaps': summary['counts']['day_gaps'],
            'first_sessions': {n: summary['per_name'][n]
                               ['first_counted_session']
                               for n in NAME_ORDER}}


class Structural0DTE:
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
            if not self.db.lease(c, 'structural-0dte', self.owner, 300):
                return
        self.process(self.now(time.time()))
