#!/usr/bin/env python3
"""Weeklies touch-rate null baseline + mirrored placebo (2026-12-28).

Population: the four scored forward boards of the touch-exit shadow
(2026-11-30, 2026-12-07, 2026-12-14, 2026-12-21), restricted to the
213 touch-scored picks (arm_b_net present in the shadow's per-pick.csv)
for Parts 1-2; all 248 picks are used for the validation gate.

Conventions inherited from the proven target-replay harness
(weeklies-target-replay-2026-12-28/replay.py):
  - pick assembly: board JSON (entry/target/exp) joined to the shadow's
    per-pick.csv on ticker+direction;
  - touch rule: Alpaca SIP 15-min bars, regular hours only (bar start
    09:30 <= t < 16:00 ET), window = board Monday 10:30 ET (model entry
    = first session open +1h) to expiry-date 16:00 ET; CALL touches if
    any bar high >= target, PUT if any bar low <= target.

Part 1 (per-pick null): driftless one-sided barrier probability
  P = 2 * (1 - Phi(d / (sigma * sqrt(T)))),
  d = |ln(target/entry)|, T = trading hours entry -> expiry close on
  the exchange session calendar, sigma = stdev of hourly close-to-close
  log returns (same-session consecutive clock-hour bars, starts
  09:00-15:00 ET) over the 4 weeks of hourly bars before the board's
  Monday (ex-ante only).

Part 2 (mirrored placebo): mirror target = entry * exp(-ln(target/entry))
  (same log distance, opposite side), same window, same touch rule.

Keys: read in-process from the same railway_vars.json snapshot the
replay used; never printed. Alpaca data only (free). Bars are cached
in this directory after the first pull.
"""
import csv
import gzip
import json
import math
import sys
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from statistics import stdev
from zoneinfo import ZoneInfo

import requests

HERE = Path(__file__).parent
GOAL = HERE.parent.parent
BOARDS = GOAL / 'hidden_files' / 'smoothers-board-scan'
SHADOW = GOAL / 'hidden_files' / 'weeklies-touch-shadow' / 'weeks'
VARS = (GOAL / 'hidden_files' / 'futures-backtest-oos-2026-10-24' /
        'railway_vars.json')
ET = ZoneInfo('America/New_York')
WEEKS = ['2026-11-30', '2026-12-07', '2026-12-14', '2026-12-21']

HOLIDAYS = {date(2026, 12, 25)}
EARLY_CLOSE = {date(2026, 12, 24): dtime(13, 0)}

keys = json.load(open(VARS))['collector']
HDRS = {'APCA-API-KEY-ID': keys['APCA_API_KEY_ID'],
        'APCA-API-SECRET-KEY': keys['APCA_API_SECRET_KEY']}


def fetch_bars(sym, timeframe, start_iso, end_iso):
    out = []
    token = None
    while True:
        params = {'timeframe': timeframe, 'start': start_iso, 'end': end_iso,
                  'feed': 'sip', 'adjustment': 'raw', 'limit': 10000,
                  'sort': 'asc'}
        if token:
            params['page_token'] = token
        r = requests.get(f'https://data.alpaca.markets/v2/stocks/{sym}/bars',
                         headers=HDRS, params=params, timeout=60)
        r.raise_for_status()
        d = r.json()
        out.extend(d.get('bars') or [])
        token = d.get('next_page_token')
        if not token:
            return out


def load_bars(tickers, timeframe, start_iso, end_iso, cache_name):
    cache = HERE / cache_name
    if cache.exists():
        with gzip.open(cache, 'rt') as f:
            return json.load(f)
    bars = {}
    for i, t in enumerate(tickers):
        try:
            bars[t] = fetch_bars(t, timeframe, start_iso, end_iso)
        except Exception as e:
            print(f'BAR FAIL {t}: {type(e).__name__}: {e}', file=sys.stderr)
            bars[t] = []
        if (i + 1) % 25 == 0:
            print(f'  {timeframe} bars {i + 1}/{len(tickers)}',
                  file=sys.stderr)
        time.sleep(0.05)
    with gzip.open(cache, 'wt') as f:
        json.dump(bars, f)
    return bars


def parse_ts(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(ET)


def rth(ts_et):
    return (ts_et.hour, ts_et.minute) >= (9, 30) and ts_et.hour < 16


def touched(bars, win_start, win_end, level, side):
    for b in bars:
        ts = parse_ts(b['t'])
        if ts < win_start or ts > win_end or not rth(ts):
            continue
        if side == 'above' and b['h'] >= level:
            return True
        if side == 'below' and b['l'] <= level:
            return True
    return False


def session_interval(d):
    if d.weekday() >= 5 or d in HOLIDAYS:
        return None
    close = EARLY_CLOSE.get(d, dtime(16, 0))
    return (datetime.combine(d, dtime(9, 30), tzinfo=ET),
            datetime.combine(d, close, tzinfo=ET))


def trading_hours(start_dt, end_dt):
    total = 0.0
    d = start_dt.date()
    while d <= end_dt.date():
        iv = session_interval(d)
        if iv:
            lo = max(iv[0], start_dt)
            hi = min(iv[1], end_dt)
            if hi > lo:
                total += (hi - lo).total_seconds() / 3600.0
        d += timedelta(days=1)
    return total


def hourly_sigma(bars, win_lo, win_hi):
    """Stdev of same-session consecutive hourly close-to-close log
    returns from clock-hour bars starting 09:00-15:00 ET, in window."""
    by_day = {}
    for b in bars:
        ts = parse_ts(b['t'])
        if ts < win_lo or ts >= win_hi:
            continue
        if ts.minute != 0 or not (9 <= ts.hour <= 15):
            continue
        by_day.setdefault(ts.date(), []).append((ts, b['c']))
    rets = []
    for d, lst in by_day.items():
        lst.sort()
        for (t1, c1), (t2, c2) in zip(lst, lst[1:]):
            if (t2 - t1) == timedelta(hours=1) and c1 > 0 and c2 > 0:
                rets.append(math.log(c2 / c1))
    if len(rets) < 10:
        return None, len(rets)
    return stdev(rets), len(rets)


def phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def mcnemar_p(b, c):
    n = b + c
    if n == 0:
        return None
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n)
    return min(1.0, 2.0 * tail)


def main():
    # ---- assemble picks (identical to replay.py) -----------------------
    picks = []
    for wk in WEEKS:
        board = json.load(open(BOARDS / f'board-{wk}.json'))
        bmap = {}
        for p in board['picks']:
            bmap.setdefault(p['t'], []).append(p)
        with open(SHADOW / wk / 'per-pick.csv') as f:
            for row in csv.DictReader(f):
                cands = bmap.get(row['ticker']) or []
                bp = None
                for c in cands:
                    if c['dir'] == row['direction']:
                        bp = c
                        break
                if bp is None and cands:
                    bp = cands[0]
                if bp is None:
                    print(f"WARN no board pick for {wk} {row['ticker']}",
                          file=sys.stderr)
                    continue

                def num(x):
                    try:
                        return float(x)
                    except (TypeError, ValueError):
                        return None
                picks.append({
                    'week': wk, 'ticker': row['ticker'],
                    'dir': row['direction'], 'status': row['status'],
                    'entry': bp['entry'], 'target': bp['target'],
                    'exp': bp['exp'],
                    'arm_b_net': num(row['arm_b_net']),
                })
    print(f'picks assembled: {len(picks)}', file=sys.stderr)
    scored = [p for p in picks if p['arm_b_net'] is not None]
    print(f'touch-scored: {len(scored)}', file=sys.stderr)

    # ---- bars ------------------------------------------------------------
    tickers = sorted({p['ticker'] for p in picks})
    bars15 = load_bars(tickers, '15Min', '2026-11-30T14:30:00Z',
                       '2026-12-31T21:00:00Z', 'bars_15m.json.gz')
    bars1h = load_bars(tickers, '1Hour', '2026-11-01T05:00:00Z',
                       '2026-12-21T14:30:00Z', 'bars_1h.json.gz')

    # ---- windows, real + mirror touch (all 248, for validation) ---------
    for p in picks:
        mon = datetime.fromisoformat(p['week']).replace(tzinfo=ET)
        win_start = mon.replace(hour=10, minute=30)
        exp_d = datetime.fromisoformat(p['exp']).replace(tzinfo=ET)
        win_end = exp_d.replace(hour=16, minute=0)
        p['win_start'] = win_start
        p['win_end'] = win_end
        b = bars15.get(p['ticker'], [])
        if p['dir'] == 'CALL':
            p['real'] = touched(b, win_start, win_end, p['target'], 'above')
        else:
            p['real'] = touched(b, win_start, win_end, p['target'], 'below')

    # ---- validation gate --------------------------------------------------
    val = {
        'n_picks': len(picks),
        'touch_scored': len(scored),
        'arm_b_net_sum': round(sum(p['arm_b_net'] for p in scored), 2),
        'hits_all_248': sum(1 for p in picks if p['real']),
        'hits_all_248_pct': round(100.0 * sum(1 for p in picks if p['real'])
                                  / len(picks), 1),
        'touches_scored_213': sum(1 for p in scored if p['real']),
        'recorded_wins_scored': sum(1 for p in scored
                                    if p['status'] == 'WIN'),
        'recorded_losses_scored': sum(1 for p in scored
                                      if p['status'] == 'LOSS'),
        'real_vs_recorded_mismatch_scored': [
            [p['week'], p['ticker'], p['status'], p['real']]
            for p in scored
            if p['real'] != (p['status'] == 'WIN')],
    }
    val['pass'] = (
        val['n_picks'] == 248 and val['touch_scored'] == 213
        and abs(val['arm_b_net_sum'] - (-5833.16)) < 0.01
        and val['hits_all_248'] == 185
        and val['touches_scored_213'] == 171
        and not val['real_vs_recorded_mismatch_scored'])
    print(json.dumps({'validation': val}, indent=1), file=sys.stderr)
    if not val['pass']:
        json.dump({'validation': val}, open(HERE / 'summary.json', 'w'),
                  indent=1)
        print('VALIDATION FAILED — stopping before Parts 1-2.',
              file=sys.stderr)
        sys.exit(3)

    # ---- Parts 1-2 on the 213 ---------------------------------------------
    for p in scored:
        mon = datetime.fromisoformat(p['week']).replace(tzinfo=ET)
        sig, nret = hourly_sigma(bars1h.get(p['ticker'], []),
                                 mon - timedelta(days=28),
                                 mon.replace(hour=9, minute=30))
        p['sigma'] = sig
        p['n_sigma_rets'] = nret
        exp_close = session_interval(date.fromisoformat(p['exp']))[1]
        p['T'] = trading_hours(p['win_start'], exp_close)
        p['d_log'] = abs(math.log(p['target'] / p['entry']))
        if sig:
            p['null_p'] = 2.0 * (1.0 - phi(p['d_log']
                                           / (sig * math.sqrt(p['T']))))
        else:
            p['null_p'] = None
        p['mirror_target'] = p['entry'] * math.exp(
            -math.log(p['target'] / p['entry']))
        b = bars15.get(p['ticker'], [])
        if p['dir'] == 'CALL':
            p['mirror'] = touched(b, p['win_start'], p['win_end'],
                                  p['mirror_target'], 'below')
        else:
            p['mirror'] = touched(b, p['win_start'], p['win_end'],
                                  p['mirror_target'], 'above')

    def table(pool):
        nn = [p for p in pool if p['null_p'] is not None]
        real_n = sum(1 for p in pool if p['real'])
        mir_n = sum(1 for p in pool if p['mirror'])
        both = sum(1 for p in pool if p['real'] and p['mirror'])
        real_only = sum(1 for p in pool if p['real'] and not p['mirror'])
        mir_only = sum(1 for p in pool if p['mirror'] and not p['real'])
        neither = sum(1 for p in pool if not p['real'] and not p['mirror'])
        return {
            'n': len(pool),
            'null_n': len(nn),
            'actual_touches': real_n,
            'actual_rate_pct': round(100.0 * real_n / len(pool), 1),
            'expected_touches': round(sum(p['null_p'] for p in nn), 2),
            'expected_rate_pct': round(100.0 * sum(p['null_p'] for p in nn)
                                       / len(nn), 1) if nn else None,
            'gap_actual_minus_expected': round(
                real_n - sum(p['null_p'] for p in nn), 2),
            'mirror_touches': mir_n,
            'mirror_rate_pct': round(100.0 * mir_n / len(pool), 1),
            'paired': {'both': both, 'real_only': real_only,
                       'mirror_only': mir_only, 'neither': neither},
            'mcnemar_exact_p': mcnemar_p(real_only, mir_only),
        }

    out = {'validation': val, 'pooled': table(scored), 'by_board': {}}
    for wk in WEEKS:
        out['by_board'][wk] = table([p for p in scored if p['week'] == wk])

    with open(HERE / 'per_pick_null_placebo.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['week', 'ticker', 'dir', 'status', 'entry', 'target',
                    'exp', 'd_log', 'T_hours', 'sigma_hourly',
                    'n_sigma_rets', 'null_p', 'real_touched',
                    'mirror_target', 'mirror_touched', 'arm_b_net'])
        for p in scored:
            w.writerow([p['week'], p['ticker'], p['dir'], p['status'],
                        p['entry'], p['target'], p['exp'],
                        round(p['d_log'], 5), round(p['T'], 2),
                        round(p['sigma'], 5) if p['sigma'] else '',
                        p['n_sigma_rets'],
                        round(p['null_p'], 4) if p['null_p'] else '',
                        int(p['real']), round(p['mirror_target'], 4),
                        int(p['mirror']), p['arm_b_net']])
    json.dump(out, open(HERE / 'summary.json', 'w'), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
