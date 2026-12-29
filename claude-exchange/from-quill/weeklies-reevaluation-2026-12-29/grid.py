#!/usr/bin/env python3
"""Weeklies reevaluation — modeled payoff grid (2026-12-29).

Implements PROTOCOL.md in this directory, frozen before any results.
Question: does a different option EXPRESSION of the same Weeklies
selections (strike delta, expiry, target distance) produce positive
premium expectancy on the same historical paths?

ALL premium figures computed here are MODELED (Black-Scholes, r=0,
q=0, vol = the pick's ex-ante hourly realized sigma, time measured in
trading hours / 1638). Modeled prices are NOT real historical quotes;
the grid ranks expressions against each other on one consistent
basis. Recorded figures (the touch shadow's Arm B ledger) are loaded
only for the validation gates and the disclosed modeled-vs-recorded
comparison.

Conventions (fixed in WORKLOG.md Step 2 before the run):
  - Population: the four scored forward boards (2026-11-30, 2026-12-07,
    2026-12-14, 2026-12-21), assembled exactly as the null-placebo
    harness assembled them: board JSON joined to the touch shadow's
    per-pick.csv on ticker+direction.
  - Board time = Monday 10:30 ET (model entry); spot = the pick's
    recorded board entry price.
  - Same-week expiry = the pick's recorded board expiry; next-week
    expiry = the same weekday the following week (recorded exp + 7
    days), moved back to the preceding XNYS session if that date is
    not a session.
  - Target level at multiplier m = entry + m * (target - entry)
    (LINEAR price distance, the target-replay harness's convention;
    at m = 1.0 the level is the recorded target exactly).
  - Hourly walk: Alpaca SIP 1-hour bars, adjustment=raw, XNYS session
    days only, bar starts 09:00-15:00 ET (the placebo's sigma bar
    set). Walk evaluates bar CLOSES only; the first bar evaluated
    starts Monday 10:00 ET. First close at-or-beyond the target level
    = touch; exit value = BS at that bar with spot = target price and
    remaining trading time to the cell's expiry. No touch = expiry
    intrinsic at the expiry session's last bar close.
  - Delta strikes solved by bisection at entry for the cell's expiry.
  - Net per pick = (exit value - entry premium) * 100 (per contract).
    No fee is modeled (the recorded ruler carries a $1.32 RT fee;
    the asymmetry is disclosed in RESULTS.md, per protocol the grid
    definition is exit - entry).

Validation gates (protocol Part 1) run BEFORE any cell is reported;
if gate 1a (the inherited record reproduction) fails, the script
stops and no grid is produced.

Outputs in this directory: grid_results.csv, per_pick_grid.csv,
validation.json, unscored35.json, bars_1h_full.json.gz (bar cache).
Run: ~/workspace/.mc-replay-venv/bin/python grid.py
"""
import csv
import gzip
import importlib.util
import json
import math
import sys
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from statistics import stdev
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import requests

HERE = Path(__file__).resolve().parent
GOAL = HERE.parent.parent
BOARDS_DIR = GOAL / 'hidden_files' / 'smoothers-board-scan'
SHADOW = GOAL / 'hidden_files' / 'weeklies-touch-shadow' / 'weeks'
PLACEBO = GOAL / 'hidden_files' / 'weeklies-null-placebo-2026-12-28'
PDF_DIR = GOAL / 'hidden_files' / 'weeklies-pdf'
VARS = (GOAL / 'hidden_files' / 'futures-backtest-oos-2026-10-24' /
        'railway_vars.json')
ET = ZoneInfo('America/New_York')
WEEKS = ['2026-11-30', '2026-12-07', '2026-12-14', '2026-12-21']
TRADING_HOURS_YEAR = 1638.0  # 252 sessions * 6.5 h

# ---------------------------------------------------------------- Alpaca
_keys = json.load(open(VARS))['engine']
HDRS = {'APCA-API-KEY-ID': _keys['APCA_API_KEY_ID'],
        'APCA-API-SECRET-KEY': _keys['APCA_API_SECRET_KEY']}


def fetch_bars(sym, timeframe, start_iso, end_iso):
    out, token = [], None
    while True:
        params = {'timeframe': timeframe, 'start': start_iso,
                  'end': end_iso, 'feed': 'sip', 'adjustment': 'raw',
                  'limit': 10000, 'sort': 'asc'}
        if token:
            params['page_token'] = token
        r = requests.get(
            f'https://data.alpaca.markets/v2/stocks/{sym}/bars',
            headers=HDRS, params=params, timeout=60)
        r.raise_for_status()
        d = r.json()
        out.extend(d.get('bars') or [])
        token = d.get('next_page_token')
        if not token:
            return out


def load_bars_1h(tickers):
    cache = HERE / 'bars_1h_full.json.gz'
    if cache.exists():
        with gzip.open(cache, 'rt') as f:
            return json.load(f)
    bars = {}
    for i, t in enumerate(tickers):
        try:
            bars[t] = fetch_bars(t, '1Hour', '2026-11-01T05:00:00Z',
                                 '2027-01-09T21:00:00Z')
        except Exception as e:
            print(f'BAR FAIL {t}: {type(e).__name__}: {e}',
                  file=sys.stderr)
            bars[t] = []
        if (i + 1) % 25 == 0:
            print(f'  1Hour bars {i + 1}/{len(tickers)}', file=sys.stderr)
        time.sleep(0.05)
    with gzip.open(cache, 'wt') as f:
        json.dump(bars, f)
    return bars


# ---------------------------------------------------------------- helpers
def parse_ts(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(ET)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S, K, t_years, sig, cp):
    """Black-Scholes, r=0, q=0. cp = +1 call, -1 put."""
    if t_years <= 0 or sig <= 0:
        return max(S - K, 0.0) if cp > 0 else max(K - S, 0.0)
    d1 = (math.log(S / K) + 0.5 * sig * sig * t_years) / \
        (sig * math.sqrt(t_years))
    d2 = d1 - sig * math.sqrt(t_years)
    if cp > 0:
        return S * phi(d1) - K * phi(d2)
    return K * phi(-d2) - S * phi(-d1)


def strike_for_delta(S, t_years, sig, cp, target_delta):
    """Solve K by bisection so |BS delta| = target_delta at entry.
    N(d1) is strictly decreasing in K; calls need N(d1) = delta,
    puts need N(d1) = 1 - delta."""
    q = target_delta if cp > 0 else 1.0 - target_delta
    lo, hi = S * 0.01, S * 10.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        d1 = (math.log(S / mid) + 0.5 * sig * sig * t_years) / \
            (sig * math.sqrt(t_years))
        if phi(d1) > q:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# ------------------------------------------------------- session calendar
_cal = xcals.get_calendar('XNYS')
_sched = _cal.schedule.loc['2026-11-01':'2027-01-10']
SESSIONS = {}  # date -> (open_dt, close_dt) in ET
for d, row in _sched.iterrows():
    SESSIONS[d.date()] = (row['open'].tz_convert(ET).to_pydatetime(),
                          row['close'].tz_convert(ET).to_pydatetime())


def expiry_session(nominal):
    """Last XNYS session on or before the nominal date."""
    d = nominal
    while d not in SESSIONS:
        d -= timedelta(days=1)
    return d


def trading_hours(a, b):
    total = 0.0
    d = a.date()
    while d <= b.date():
        iv = SESSIONS.get(d)
        if iv:
            lo, hi = max(iv[0], a), min(iv[1], b)
            if hi > lo:
                total += (hi - lo).total_seconds() / 3600.0
        d += timedelta(days=1)
    return total


# --------------------------------------- placebo-identical sigma + touch
def hourly_sigma(bars, win_lo, win_hi):
    """Copied verbatim in method from null_placebo.py: stdev of
    same-session consecutive clock-hour close-to-close log returns,
    bars starting 09:00-15:00 ET, in window; needs >= 10 returns."""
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


def rth15(ts_et):
    return (ts_et.hour, ts_et.minute) >= (9, 30) and ts_et.hour < 16


def touched_15m(bars, win_start, win_end, level, side):
    """The touch scorer / placebo rule on 15-min bars."""
    first = None
    for b in bars:
        ts = parse_ts(b['t'])
        if ts < win_start or ts > win_end or not rth15(ts):
            continue
        if side == 'above' and b['h'] >= level:
            first = ts
            break
        if side == 'below' and b['l'] <= level:
            first = ts
            break
    return first


# ------------------------------------------------------------- assembly
def assemble():
    picks = []
    for wk in WEEKS:
        board = json.load(open(BOARDS_DIR / f'board-{wk}.json'))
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
                assert bp is not None, f'no board pick {wk} {row["ticker"]}'
                picks.append({
                    'week': wk, 'ticker': row['ticker'],
                    'dir': row['direction'], 'status': row['status'],
                    'contract': row['contract'],
                    'entry': float(bp['entry']),
                    'target': float(bp['target']),
                    'exp': bp['exp'], 'strike': float(bp['strike']),
                    'board_ask': num(bp.get('ask')),
                    'board_rank': bp.get('board_rank'),
                    'entry_ask': num(row['entry_ask']),
                    'touch_status': row['touch_status'],
                    'touch_net': num(row['touch_net']),
                    'wed_net': num(row['wed_net']),
                    'arm_b_net': num(row['arm_b_net']),
                })
    return picks


def governed_sets():
    """Governed capped top-10 per board, via the PDF module's own
    capped_selection (scorer walk: sector cap 2, skip ask > $20)."""
    sys.path.insert(0, str(PDF_DIR))
    spec = importlib.util.spec_from_file_location(
        'capped_top10', PDF_DIR / 'capped_top10.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    import board_flags
    out = {}
    for wk in WEEKS:
        board = json.load(open(BOARDS_DIR / f'board-{wk}.json'))
        picks = sorted(board['picks'], key=board_flags._rank_key)
        res = mod.capped_selection(picks)
        out[wk] = {(s['ticker'], s['dir']) for s in res['selected']}
        print(f'governed {wk}: {len(res["selected"])} selected, '
              f'{res["unpriced"]} unpriced', file=sys.stderr)
    return out


# ------------------------------------------------------------ per-pick prep
def prep_pick(p, bars1h, stored_sigma):
    """Attach sigma, expiry sessions, and the hourly close series.
    Sets p['exclusion'] if the path is not recoverable board time ->
    next-week expiry close (the protocol's population test)."""
    mon = datetime.fromisoformat(p['week']).replace(tzinfo=ET)
    p['entry_dt'] = mon.replace(hour=10, minute=30)
    raw = bars1h.get(p['ticker'], [])
    # sigma: stored for the 213, recomputed identically otherwise
    key = (p['week'], p['ticker'], p['dir'])
    sig, nret = hourly_sigma(raw, mon - timedelta(days=28),
                             mon.replace(hour=9, minute=30))
    p['sigma_computed'] = sig
    p['sigma_n_rets'] = nret
    p['sigma'] = stored_sigma.get(key, sig)
    p['sigma_source'] = 'stored' if key in stored_sigma else 'recomputed'
    # expiry sessions
    exp_d = date.fromisoformat(p['exp'])
    p['exp_same'] = expiry_session(exp_d)
    p['exp_next'] = expiry_session(exp_d + timedelta(days=7))
    p['exp_same_close'] = SESSIONS[p['exp_same']][1]
    p['exp_next_close'] = SESSIONS[p['exp_next']][1]
    # hourly close series: session days, bar starts 09:00-15:00 ET,
    # from the Monday 10:00 bar through the next-week expiry close
    series = []
    first_start = mon.replace(hour=10, minute=0)
    for b in raw:
        ts = parse_ts(b['t'])
        if ts < first_start or ts > p['exp_next_close']:
            continue
        if ts.date() not in SESSIONS:
            continue
        if ts.minute != 0 or not (9 <= ts.hour <= 15):
            continue
        series.append((ts.date(), ts + timedelta(hours=1),
                       float(b['c'])))
    series.sort(key=lambda x: x[1])
    p['series'] = series
    # population test
    if p['sigma'] is None:
        p['exclusion'] = 'sigma unavailable (<10 ex-ante hourly returns)'
        return
    if not series:
        p['exclusion'] = 'no hourly bars in window'
        return
    sess_present = {s[0] for s in series}
    if p['week'] and date.fromisoformat(p['week']) not in sess_present:
        p['exclusion'] = 'no hourly bar on board Monday'
        return
    if p['exp_same'] not in sess_present:
        p['exclusion'] = f"no hourly bar on same-week expiry session {p['exp_same']}"
        return
    if p['exp_next'] not in sess_present:
        p['exclusion'] = f"no hourly bar on next-week expiry session {p['exp_next']}"
        return
    p['exclusion'] = None
    # expiry spots (last close of the expiry session)
    for label, ed in (('same', p['exp_same']), ('next', p['exp_next'])):
        closes = [c for (sd, _, c) in series if sd == ed]
        p[f'spot_exp_{label}'] = closes[-1]
        p[f't_hours_{label}'] = trading_hours(
            p['entry_dt'], SESSIONS[ed][1])


# ------------------------------------------------------------ cell evaluation
CELLS = [('baseline', None, 'recorded', 1.0)]
for _d in (0.50, 0.65, 0.80):
    for _e in ('same', 'next'):
        for _m in (1.0, 1.5, 2.0):
            CELLS.append((f'd{_d:.2f}_{_e}_{_m:.1f}x', _d, _e, _m))


def eval_cell(p, cell):
    """Returns dict(entry_premium, strike_used, target_price, touched,
    touch_close_dt, exit_value, net) — all MODELED."""
    cid, delta, expkind, mult = cell
    cp = 1 if p['dir'] == 'CALL' else -1
    if expkind == 'recorded':
        ed, t_h = p['exp_same'], p['t_hours_same']
        K = p['strike']
    else:
        ed = p['exp_same'] if expkind == 'same' else p['exp_next']
        t_h = p['t_hours_same'] if expkind == 'same' else p['t_hours_next']
    t_yrs = t_h / TRADING_HOURS_YEAR
    sig_ann = p['sigma'] * math.sqrt(TRADING_HOURS_YEAR)
    S0 = p['entry']
    if delta is not None:
        K = strike_for_delta(S0, t_yrs, sig_ann, cp, delta)
    entry_prem = bs_price(S0, K, t_yrs, sig_ann, cp)
    target_price = S0 + mult * (p['target'] - S0)
    exp_close = SESSIONS[ed][1]
    touched, touch_close_dt, exit_val = False, None, None
    for (sd, close_dt, close) in p['series']:
        if sd > ed:
            break
        hit = close >= target_price if cp > 0 else close <= target_price
        if hit:
            touched, touch_close_dt = True, close_dt
            t_rem = trading_hours(close_dt, exp_close) / \
                TRADING_HOURS_YEAR
            exit_val = bs_price(target_price, K, t_rem, sig_ann, cp)
            break
    if not touched:
        spot = p['spot_exp_same'] if ed == p['exp_same'] \
            else p['spot_exp_next']
        exit_val = max(spot - K, 0.0) if cp > 0 else max(K - spot, 0.0)
    return {'entry_premium': entry_prem, 'strike_used': K,
            'target_price': target_price, 'touched': touched,
            'touch_close_dt': touch_close_dt.isoformat()
            if touch_close_dt else '',
            'exit_value': exit_val,
            'net': (exit_val - entry_prem) * 100.0}


def metrics(rows):
    n = len(rows)
    if n == 0:
        return {'n': 0, 'total_net': 0.0, 'expectancy': None,
                'pf': None, 'win_pct': None}
    tot = sum(r['net'] for r in rows)
    pos = sum(r['net'] for r in rows if r['net'] > 0)
    neg = sum(r['net'] for r in rows if r['net'] < 0)
    return {'n': n, 'total_net': round(tot, 2),
            'expectancy': round(tot / n, 2),
            'pf': round(pos / abs(neg), 3) if neg else None,
            'win_pct': round(100.0 * sum(1 for r in rows
                                         if r['net'] > 0) / n, 1)}


# ------------------------------------------------------------------- main
def main():
    picks = assemble()
    print(f'picks assembled: {len(picks)}', file=sys.stderr)
    gov = governed_sets()
    for p in picks:
        p['governed'] = (p['ticker'], p['dir']) in gov[p['week']]

    stored_sigma = {}
    with open(PLACEBO / 'per_pick_null_placebo.csv') as f:
        for row in csv.DictReader(f):
            if row['sigma_hourly']:
                stored_sigma[(row['week'], row['ticker'], row['dir'])] = \
                    float(row['sigma_hourly'])
    print(f'stored sigmas: {len(stored_sigma)}', file=sys.stderr)

    tickers = sorted({p['ticker'] for p in picks})
    bars1h = load_bars_1h(tickers)
    for p in picks:
        prep_pick(p, bars1h, stored_sigma)

    in_pop = [p for p in picks if p['exclusion'] is None]
    excluded = [p for p in picks if p['exclusion'] is not None]
    print(f'in-population: {len(in_pop)}  excluded: {len(excluded)}',
          file=sys.stderr)
    for p in excluded:
        print(f"  EXCLUDED {p['week']} {p['ticker']} {p['dir']}: "
              f"{p['exclusion']}", file=sys.stderr)

    scored = [p for p in picks if p['arm_b_net'] is not None]
    val = {'n_picks': len(picks), 'touch_scored': len(scored),
           'in_population': len(in_pop), 'excluded': len(excluded)}

    # ---- Gate 3: pick accounting -------------------------------------
    val['gate3_accounting'] = {
        'total': len(picks), 'in_population': len(in_pop),
        'excluded_named': [[p['week'], p['ticker'], p['dir'],
                            p['exclusion']] for p in excluded],
        'pass': len(in_pop) + len(excluded) == 248}

    # ---- Gate 1a: reproduce the inherited record on 15-min bars ------
    with gzip.open(PLACEBO / 'bars_15m.json.gz', 'rt') as f:
        bars15 = json.load(f)
    mism, touches15 = [], 0
    for p in picks:
        mon = datetime.fromisoformat(p['week']).replace(tzinfo=ET)
        ws = mon.replace(hour=10, minute=30)
        we = datetime.fromisoformat(p['exp']).replace(
            tzinfo=ET).replace(hour=16, minute=0)
        side = 'above' if p['dir'] == 'CALL' else 'below'
        p['touch15_dt'] = touched_15m(bars15.get(p['ticker'], []),
                                      ws, we, p['target'], side)
    for p in scored:
        t = p['touch15_dt'] is not None
        touches15 += t
        if t != (p['status'] == 'WIN'):
            mism.append([p['week'], p['ticker'], p['status'], str(t)])
    val['gate1a_15min_reproduction'] = {
        'touches_scored_213': touches15,
        'hits_all_248': sum(1 for p in picks
                            if p['touch15_dt'] is not None),
        'mismatches_vs_recorded_status': mism,
        'pass': touches15 == 171 and not mism
        and sum(1 for p in picks if p['touch15_dt'] is not None) == 185}
    print(f"gate1a: touches={touches15} mismatches={len(mism)} "
          f"pass={val['gate1a_15min_reproduction']['pass']}",
          file=sys.stderr)
    if not val['gate1a_15min_reproduction']['pass']:
        json.dump(val, open(HERE / 'validation.json', 'w'), indent=1)
        print('GATE 1a FAILED — stopping before the grid.',
              file=sys.stderr)
        sys.exit(3)

    # ---- recorded ledger checks ---------------------------------------
    wins = [p['arm_b_net'] for p in scored if p['status'] == 'WIN']
    losses = [p['arm_b_net'] for p in scored if p['status'] == 'LOSS']
    val['recorded'] = {
        'total': round(sum(p['arm_b_net'] for p in scored), 2),
        'expectancy': round(sum(p['arm_b_net'] for p in scored)
                            / len(scored), 2),
        'wins_n': len(wins), 'wins_avg': round(sum(wins) / len(wins), 2),
        'losses_n': len(losses),
        'losses_avg': round(sum(losses) / len(losses), 2)}

    # ---- evaluate all cells -------------------------------------------
    results = {}   # (cell_id, view) -> rows
    per_pick_rows = []
    for p in in_pop:
        for cell in CELLS:
            r = eval_cell(p, cell)
            r.update({'week': p['week'], 'ticker': p['ticker'],
                      'dir': p['dir'], 'governed': p['governed'],
                      'cell': cell[0]})
            per_pick_rows.append(r)
            results.setdefault((cell[0], 'all'), []).append(r)
            if p['governed']:
                results.setdefault((cell[0], 'governed'), []).append(r)

    # ---- Gate 1b: hourly-close touches at 1.0x vs the record ----------
    base_rows = {(r['week'], r['ticker'], r['dir']): r
                 for r in per_pick_rows if r['cell'] == 'baseline'}
    scored_in = [p for p in scored if p['exclusion'] is None]
    diffs = []
    hourly_touches = 0
    for p in scored_in:
        r = base_rows[(p['week'], p['ticker'], p['dir'])]
        hourly_touches += r['touched']
        rec = p['status'] == 'WIN'
        if r['touched'] != rec:
            # evidence: first 15-min touch (if any) and the best
            # hourly-close excursion as a fraction of target distance
            dist = abs(p['target'] - p['entry'])
            best = 0.0
            for (sd, close_dt, close) in p['series']:
                if sd > p['exp_same']:
                    break
                fav = (close - p['entry']) if p['dir'] == 'CALL' \
                    else (p['entry'] - close)
                best = max(best, fav / dist if dist else 0.0)
            diffs.append({
                'week': p['week'], 'ticker': p['ticker'],
                'dir': p['dir'], 'recorded_status': p['status'],
                'hourly_close_touched': r['touched'],
                'first_15min_touch': p['touch15_dt'].isoformat()
                if p['touch15_dt'] else None,
                'best_hourly_close_excursion_frac': round(best, 3)})
    val['gate1b_hourly_close_vs_record'] = {
        'population': 'touch-scored picks in the grid population',
        'n': len(scored_in), 'hourly_close_touches': hourly_touches,
        'recorded_touches_same_population':
            sum(1 for p in scored_in if p['status'] == 'WIN'),
        'differences': diffs,
        'note': 'The grid walks hourly CLOSES (protocol); the record '
                'was scored on 15-min bar highs/lows. A 15-min poke '
                'through the target that closes the hour back inside '
                'is a recorded touch but not an hourly-close touch. '
                'Every difference is listed with its evidence.'}

    # ---- Gate 2: modeled baseline vs recorded --------------------------
    b_all = metrics(results[('baseline', 'all')])
    gov_scored = [p for p in scored if p['governed']]
    val['gate2_modeled_vs_recorded'] = {
        'modeled_baseline_all_view': b_all,
        'recorded_all_213': val['recorded'],
        'recorded_governed_scored': {
            'n': len(gov_scored),
            'total': round(sum(p['arm_b_net'] for p in gov_scored), 2),
            'expectancy': round(sum(p['arm_b_net'] for p in gov_scored)
                                / len(gov_scored), 2)
            if gov_scored else None},
        'sigma_crosscheck': {
            'n_compared': sum(1 for p in scored
                              if p['sigma_computed'] is not None),
            'max_abs_diff_vs_stored': max(
                (abs(p['sigma_computed'] - p['sigma']) for p in scored
                 if p['sigma_computed'] is not None
                 and (p['week'], p['ticker'], p['dir']) in stored_sigma),
                default=None)}}
    json.dump(val, open(HERE / 'validation.json', 'w'), indent=1)

    # ---- grid_results.csv ----------------------------------------------
    cell_meta = {c[0]: c for c in CELLS}
    with open(HERE / 'grid_results.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['cell', 'view', 'delta', 'expiry', 'target_mult',
                    'n', 'total_net_modeled', 'expectancy_modeled',
                    'pf_modeled', 'win_pct_modeled'] +
                   [f'net_{wk}' for wk in WEEKS])
        for (cid, view), rows in sorted(results.items()):
            m = metrics(rows)
            _, delta, expkind, mult = cell_meta[cid]
            per_board = []
            for wk in WEEKS:
                wr = [r for r in rows if r['week'] == wk]
                per_board.append(round(sum(r['net'] for r in wr), 2))
            w.writerow([cid, view,
                        'recorded' if delta is None else delta,
                        expkind, mult, m['n'], m['total_net'],
                        m['expectancy'], m['pf'], m['win_pct']]
                       + per_board)

    with open(HERE / 'per_pick_grid.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['week', 'ticker', 'dir', 'governed', 'cell',
                    'entry_premium_modeled', 'strike_used',
                    'target_price', 'touched', 'touch_close_dt',
                    'exit_value_modeled', 'net_modeled'])
        for r in per_pick_rows:
            w.writerow([r['week'], r['ticker'], r['dir'],
                        int(r['governed']), r['cell'],
                        round(r['entry_premium'], 4),
                        round(r['strike_used'], 4),
                        round(r['target_price'], 4), int(r['touched']),
                        r['touch_close_dt'], round(r['exit_value'], 4),
                        round(r['net'], 2)])

    unscored = [{'week': p['week'], 'ticker': p['ticker'],
                 'dir': p['dir'], 'contract': p['contract'],
                 'status': p['status'],
                 'touch_status': p['touch_status'],
                 'entry_ask': p['entry_ask'], 'wed_net': p['wed_net'],
                 'governed': p['governed'],
                 'in_grid_population': p['exclusion'] is None,
                 'grid_exclusion': p['exclusion']}
                for p in picks if p['arm_b_net'] is None]
    json.dump(unscored, open(HERE / 'unscored35.json', 'w'), indent=1)

    print(json.dumps({'validation': val,
                      'baseline_all': b_all,
                      'baseline_governed': metrics(
                          results[('baseline', 'governed')])}, indent=1))


if __name__ == '__main__':
    main()
