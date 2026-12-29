#!/usr/bin/env python3
"""Weeklies Top-10 RULE shadow — weekly scorer (uncapped control arm +
adopted sector-cap ≤2 arm).

Adoption record: files/weeklies-top10-sector-cap-adoption-2026-12-22.md
(Josh's decision, 2026-12-22). Measurement only; no production code is
touched, the production board is never modified, and neither the frozen
Top-10 membership shadow (2026-12-03), the Top-15 shadow (2026-12-12),
nor the hold-vs-touch shadow is modified — this scorer only CONSUMES
the hold-vs-touch shadow's persisted per-pick pricing (or runs its
scoring functions with its ledger suppressed, the family pattern).

THE RULE (the arms share the walk; each arm is a (sector cap, price
cap) pair over it):
  Walk the board in board order. Skip a pick if its contract costs
  more than the arm's price cap (recorded entry ask above $20.00 =
  $2,000 per contract; raised from $1,000 by Josh 2026-12-28). CAPPED
  ARMS ONLY: also skip a pick if its sector already has 2 accepted
  picks. The first 10 accepted picks form the portfolio; $10,000
  split evenly across the selected picks (fractional contracts),
  fresh $10k each week, profits swept. Sectors are the SECTORS map
  in hidden_files/weeklies-pdf/board_flags.py, imported — every
  bucket counts toward the cap, including "Index ETF".
  Arms:  uncapped              — the control (the pre-adoption rule)
         capped_sector2        — the adopted rule (Josh, 2026-12-22)
         capped_sector2_noprice — third arm (Josh, 2026-12-29):
           capped_sector2 with NO price cap — no contract is ever
           skipped for price. It isolates the $2,000 price cap's
           marginal effect against capped_sector2 as its own
           control. Registration: files/weeklies-top10-third-arm-
           registration-2026-12-29.md.
  Rulers: touch (PRIMARY) and hold, exactly as the diversity replay
  walked them: per board x ruler, the walk runs over that board's
  picks with a recorded entry ask and a priced outcome on that ruler,
  in board order. The arms are always reported side by side and are
  NEVER pooled or summed together.

Pricing: this scorer assigns no prices. Forward weeks consume the
hold-vs-touch shadow's per-pick results (its pricing IS the spreads
study's pricing — its rehearsal ties its per-pick touch/hold nets to
the study's priced.json); if that shadow has not scored the week yet,
its score_week() is run with its ledger suppressed so its per-pick
table exists, and the week is then consumed. Board order is derived
from the board payload's natives exactly as the diversity replay
derived it (board_rank era precedence: board_rank, else cost_rank
with unranked natives below in ticker order, else quality_rank),
matched to picks by contract symbol.

Forward scope: counted boards are Mondays from 2026-12-28 only (the
adoption's effective date), PER ARM (ARM_START): uncapped and
capped_sector2 count from 2026-12-28; capped_sector2_noprice counts
from the board of 2027-01-04 only — no earlier board counts for that
arm, not even 2026-12-28 (its selection may still be computed and
stored in a week's summary as machinery output; it never enters the
ledger before its start). The 2026-12-21 board is NEVER counted by
this scorer — no capped arm is backfilled onto it. Earlier weeks may
be scored offline (--no-ledger) as machinery evidence only.

Per-sector forward tracking (added 2026-12-22, Josh's question): each
week's summary.json and the cumulative STATE.md readout also carry a
per-sector tally — board picks, each arm's selections, and cap-skip
accounting (picks the cap passed over vs the fill-ins that replaced
them) — all on per-contract pick outcomes, the sector mixture study's
basis. The 9-board history could not distinguish sectors (mixture
study, files/weeklies-sector-mixture-study-2026-12-22.md: label-
shuffle placebo, real spread at the 40th pct on touch / 26th on
hold), so this tracking only builds the forward record; nothing is
tuned on it. Pre-declared re-check: at 8 counted boards the study's
shuffle test is re-run on history + forward combined — the same
≥8-board readout; no separate delivery.

Sector-ETF benchmarks (added 2026-12-22, Josh's approval): each
counted week's summary.json also carries a `sector_benchmarks`
section — for every board sector with a proxy ETF (BENCH_PROXIES),
the proxy's return over the board's own window (close of the last
session before the board's Monday -> close on the board's expiry
day, the modal expiry of the week's priced picks) and its relative
strength vs SPY (proxy return - SPY return, percentage points).
STATE.md accumulates a per-sector RS table. Purpose: at the 8-board
re-check, separate sector beta from pick performance — what the
sector itself did that week, next to what our picks in it did. A
proxy with no bars for the window is recorded as a gap, never a
zero; Crypto-linked and Index ETF have no proxy and are marked so.
Benchmarks are reporting only — they touch no selection or outcome
figure. Prices: Alpaca SIP daily bars (adjustment=all, so an ex-div
date inside the window does not fake a sector move), keys read from
the futures-backtest railway_vars.json exactly as the workspace's
fetch scripts read them; values are never printed. Forward only —
no backfill onto the history boards.

Parity: --parity replays the selection+scoring core over the nine
completed boards of the diversity replay's dataset (spreads study
priced.json + the Dec-14 hold fill + the study's saved board payloads)
and compares every per-board figure and selection, both arms, both
rulers, against diversity_results.json. Record: PARITY.md.

Usage:
  score_top10_rule.py [YYYY-MM-DD] [--board-file PATH] [--no-ledger]
  score_top10_rule.py --parity
    default week: the current week's Monday (America/Chicago)
    --board-file: take the board payload from a file (offline runs;
                  pricing still comes from the hold-vs-touch shadow)
    --no-ledger:  do not append the week to STATE.md / ledger.json

Run with PYTHONPATH=$HOME/.local/lib/python3.12/site-packages (the
hold-vs-touch shadow's Databento route lives in user site-packages).

Output contract (for the weekly cron):
  NO_NEW_BOARD   board not final / nothing to score — silent
  SCORED ...     routine accrual paragraph — silent
  REPORT ...     verdict-frame readout first ready (>= 8 counted
                 boards) — the cron delivers this verbatim
Exit codes: 0 ok · 2 board not finalized · 3 board missed ·
4 auth rejected · 5 fetch/parse failure · 6 pricing/parity failure.
On any non-zero exit nothing is appended to the ledger.
"""
import csv
import importlib.util
import json
import sys
import urllib.parse
import urllib.request
import datetime as dt
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
HID = HERE.parent
HVT_DIR = HID / 'weeklies-hold-vs-touch-shadow-2026-12-18'
STUDY_DIR = HID / 'weeklies-spreads-vs-naked-2026-12-18'
LOOKBACK_DIR = HID / 'weeklies-10k-lookback-2026-12-19'
DIVERSITY_DIR = HID / 'weeklies-top10-diversity-2026-12-22'
VARS_PATH = HID / 'futures-backtest-oos-2026-10-24' / 'railway_vars.json'
BAL = 10000.0
FORWARD_START = '2026-12-28'   # first counted board (adoption)
VERDICT_BOARDS = 8
CT = ZoneInfo('America/Chicago')
ET = ZoneInfo('America/New_York')

# Sector benchmarks: board sector -> proxy ETF (SPY is the reference
# for all). None = no proxy recorded for that sector, ever — the
# table marks it "no proxy" rather than substituting anything.
BENCH_PROXIES = {
    'Semiconductors': 'SMH', 'Software': 'IGV',
    'Internet & media': 'XLC', 'Financials': 'XLF',
    'Healthcare': 'XLV', 'Consumer': 'XLY', 'Energy': 'XLE',
    'Industrials': 'XLI', 'Tech hardware': 'XLK',
    'Crypto-linked': None, 'Index ETF': None,
}

# Sectors: imported from the board-flags module, never re-typed.
_spec = importlib.util.spec_from_file_location(
    'board_flags', HID / 'weeklies-pdf' / 'board_flags.py')
BF = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BF)
sector_of = BF.sector_of

PRICE_CAP = 2000.0   # $ per contract; skip if entry ask x 100 exceeds it
# arm -> walk parameters. price_cap None = no price skip at any price.
ARMS = {
    'uncapped': {'sector_cap': None, 'price_cap': PRICE_CAP},
    'capped_sector2': {'sector_cap': 2, 'price_cap': PRICE_CAP},
    'capped_sector2_noprice': {'sector_cap': 2, 'price_cap': None},
}
# Per-arm forward start: the first board that counts for that arm.
# The third arm (Josh, 2026-12-29) starts a week after the others —
# no board before 2027-01-04 counts for it, not even 2026-12-28.
ARM_START = {
    'uncapped': FORWARD_START,
    'capped_sector2': FORWARD_START,
    'capped_sector2_noprice': '2027-01-04',
}
RULERS = ('touch', 'hold')


def load_hvt_module():
    sys.dont_write_bytecode = True  # never leave __pycache__ in its tree
    spec = importlib.util.spec_from_file_location(
        'weeklies_hold_vs_touch', HVT_DIR / 'score_hold_vs_touch.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def current_monday():
    today = dt.datetime.now(CT).date()
    return (today - dt.timedelta(days=today.weekday())).isoformat()


def fnum(v):
    if v is None or v == '':
        return None
    return float(v)


# ------------------------------------------------------------ the walk
def label(ticker, direction, ask):
    return f"{ticker} {direction} ({sector_of(ticker)}, ask ${ask:.2f})"


def walk(rows, sector_cap, price_cap=PRICE_CAP):
    """The rule walk over one board x ruler universe (rows pre-filtered
    to a recorded entry ask + a priced outcome on the ruler, pre-sorted
    in board order). Returns (selected, cap_skips): cap_skips records
    (label, sector) for picks the sector cap turned away — the price
    skip (entry ask x 100 over price_cap, when the arm has one) is
    baseline mechanics, not a cap event, and is not recorded.
    price_cap=None means the arm never skips for price (the
    capped_sector2_noprice arm)."""
    out, cap_skips = [], []
    sec_count = {}
    for p in rows:
        if len(out) >= 10:
            break
        if price_cap is not None and p['entry_ask'] * 100 > price_cap:
            continue
        if sector_cap is not None:
            sec = sector_of(p['ticker'])
            if sec_count.get(sec, 0) >= sector_cap:
                cap_skips.append((label(p['ticker'], p['dir'],
                                        p['entry_ask']), sec))
                continue
        out.append(p)
        sec = sector_of(p['ticker'])
        sec_count[sec] = sec_count.get(sec, 0) + 1
    return out, cap_skips


def pnl_z1f(sel):
    """$10k even split, fractional contracts — the lookback's Z1f."""
    if not sel:
        return 0.0
    alloc = BAL / len(sel)
    return sum(alloc / (p['entry_ask'] * 100) * p['net'] for p in sel)


def score_universe(rows_by_ruler):
    """rows_by_ruler: {ruler: [pick rows with 'net' set for that ruler]}.
    Returns {arm: {ruler: {net, n_selected, selections, cap_skips,
    contributions}}} — contributions are per-pick $ for the week file."""
    out = {}
    for arm, spec in ARMS.items():
        out[arm] = {}
        for ruler in RULERS:
            sel, skips = walk(rows_by_ruler[ruler], spec['sector_cap'],
                              spec['price_cap'])
            alloc = BAL / len(sel) if sel else 0.0
            contrib = [{
                'ticker': p['ticker'], 'dir': p['dir'],
                'sector': sector_of(p['ticker']),
                'contract': p['contract'], 'entry_ask': p['entry_ask'],
                'net_per_contract': p['net'],
                'contracts': round(alloc / (p['entry_ask'] * 100), 6)
                if sel else 0.0,
                'contribution': round(alloc / (p['entry_ask'] * 100)
                                      * p['net'], 2) if sel else 0.0,
            } for p in sel]
            out[arm][ruler] = {
                'net': round(pnl_z1f(sel), 2),
                'n_selected': len(sel),
                'selections': [label(p['ticker'], p['dir'],
                                     p['entry_ask']) for p in sel],
                'cap_skips': [{'pick': s, 'sector': sec}
                              for s, sec in skips],
                'contributions': contrib,
            }
    return out


# ------------------------------------------------- per-sector tally
def _agg(pairs):
    """Aggregate (sector, per-contract net) pairs into
    {sector: {'n', 'total', 'mean'}}."""
    out = {}
    for sec, net in pairs:
        a = out.setdefault(sec, {'n': 0, 'total': 0.0})
        a['n'] += 1
        a['total'] += net
    for a in out.values():
        a['total'] = round(a['total'], 2)
        a['mean'] = round(a['total'] / a['n'], 2) if a['n'] else 0.0
    return out


def sector_tally(rows, uni, arms):
    """One week's per-sector tracking. rows: all pick rows (a recorded
    entry ask makes a board pick); uni: universes() output (per-ruler
    rows with 'net'); arms: score_universe() output. Every figure is a
    PER-CONTRACT pick outcome (the mixture study's basis), never a
    $10k portfolio contribution. Cap-skipped = picks the uncapped arm
    selected that the capped arm passed over; fill-ins = the picks
    the capped arm selected in their place (set difference on
    contract, per ruler)."""
    board_picks = {}
    for p in rows:
        if p.get('entry_ask') in (None, 0):
            continue
        sec = sector_of(p['ticker'])
        board_picks[sec] = board_picks.get(sec, 0) + 1
    out = {'board_picks': board_picks}
    for ruler in RULERS:
        by_contract = {p['contract']: p for p in uni[ruler]}
        u_sel = {c['contract'] for c in
                 arms['uncapped'][ruler]['contributions']}
        c_sel = {c['contract'] for c in
                 arms['capped_sector2'][ruler]['contributions']}
        out[ruler] = {
            'board': _agg((sector_of(p['ticker']), p['net'])
                          for p in uni[ruler]),
            'uncapped': _agg((c['sector'], c['net_per_contract'])
                             for c in
                             arms['uncapped'][ruler]['contributions']),
            'capped_sector2': _agg(
                (c['sector'], c['net_per_contract']) for c in
                arms['capped_sector2'][ruler]['contributions']),
            'cap_skipped': _agg((sector_of(by_contract[c]['ticker']),
                                 by_contract[c]['net'])
                                for c in u_sel - c_sel),
            'fill_in': _agg((sector_of(by_contract[c]['ticker']),
                             by_contract[c]['net'])
                            for c in c_sel - u_sel),
        }
    return out


def sector_cumulative(weeks):
    """Sum the per-week 'sectors' tallies stored in ledger entries
    into the cumulative forward record (means recomputed from the
    summed totals). Weeks without a tally (pre-tracking) are skipped.
    """
    board_picks = {}
    groups = ('board', 'uncapped', 'capped_sector2', 'cap_skipped',
              'fill_in')
    per_ruler = {r: {g: {} for g in groups} for r in RULERS}
    for w in weeks:
        s = w.get('sectors')
        if not s:
            continue
        for sec, n in s['board_picks'].items():
            board_picks[sec] = board_picks.get(sec, 0) + n
        for r in RULERS:
            for g in groups:
                for sec, a in s[r][g].items():
                    t = per_ruler[r][g].setdefault(
                        sec, {'n': 0, 'total': 0.0})
                    t['n'] += a['n']
                    t['total'] = round(t['total'] + a['total'], 2)
    for r in RULERS:
        for g in groups:
            for a in per_ruler[r][g].values():
                a['mean'] = round(a['total'] / a['n'], 2) \
                    if a['n'] else 0.0
    return {'board_picks': board_picks, 'rulers': per_ruler}


def _sector_rows(cum_ruler, group_names):
    """Ordered sector list for the STATE tables: by board priced n
    (desc), then sector name — stable across runs."""
    secs = set()
    for g in group_names:
        secs.update(cum_ruler[g])
    return sorted(secs,
                  key=lambda s: (-cum_ruler['board'].get(s, {})
                                  .get('n', 0), s))


def _fmt_agg(a):
    if not a or not a.get('n'):
        return '—'
    return f"{a['n']} / {a['total']:+.2f} / {a['mean']:+.2f}"


# ------------------------------------------------- sector benchmarks
def _alpaca_daily_closes(symbols, start_iso, end_iso):
    """{symbol: {ET date iso: close}} from Alpaca SIP daily bars,
    adjustment=all. Keys are read from the workspace railway_vars
    file the way the fetch scripts read them; values never printed.
    """
    vars_ = json.load(open(VARS_PATH))
    key = vars_['engine']['APCA_API_KEY_ID']
    sec = vars_['engine']['APCA_API_SECRET_KEY']
    params = {'symbols': ','.join(symbols), 'timeframe': '1Day',
              'start': start_iso, 'end': end_iso,
              'adjustment': 'all', 'feed': 'sip', 'limit': 1000,
              'sort': 'asc'}
    url = ('https://data.alpaca.markets/v2/stocks/bars?' +
           urllib.parse.urlencode(params))
    raw = {}
    while url:
        req = urllib.request.Request(
            url, headers={'APCA-API-KEY-ID': key,
                          'APCA-API-SECRET-KEY': sec})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        for sym, bs in (data.get('bars') or {}).items():
            raw.setdefault(sym, []).extend(bs)
        tok = data.get('next_page_token')
        url = ('https://data.alpaca.markets/v2/stocks/bars?' +
               urllib.parse.urlencode({**params, 'page_token': tok})
               ) if tok else None
    out = {}
    for sym, bs in raw.items():
        d = {}
        for b in bs:
            day = dt.datetime.fromisoformat(
                b['t'].replace('Z', '+00:00')).astimezone(ET) \
                .date().isoformat()
            d[day] = b['c']
        out[sym] = d
    return out


def sector_benchmarks(week, rows):
    """One week's sector-ETF benchmarks. Window: close of the last
    session before the board's Monday -> close on the board's expiry
    day (the modal expiry among the week's board picks — the expiry
    the shadow scores that week, holiday adjustments included, e.g.
    Thu 2026-12-31 for the 2026-12-28 board). RS = proxy return -
    SPY return, percentage points. Missing bars are a recorded gap,
    never a zero; a fetch failure gaps every proxy sector the same
    way and never blocks scoring. Sectors without a proxy are
    marked, not substituted."""
    monday = dt.date.fromisoformat(week)
    exps = [r['expiry'] for r in rows
            if r.get('expiry')
            and r.get('entry_ask') not in (None, 0)]
    expiry = None
    if exps:
        cnt = Counter(exps)
        expiry = sorted(cnt.items(), key=lambda kv: (kv[1], kv[0]))[-1][0]
    sectors_out = {}
    all_sectors = sorted(set(BF.SECTORS.values()))
    base = {'monday': week, 'expiry': expiry, 'window_start': None,
            'window_end': None, 'spy_return_pct': None}
    if expiry is None:
        for sec_name in all_sectors:
            sectors_out[sec_name] = {
                'proxy': BENCH_PROXIES.get(sec_name),
                'gap': True, 'gap_reason': 'no_expiry_on_board_picks'}
        return {**base, 'sectors': sectors_out}
    exp_date = dt.date.fromisoformat(expiry)
    symbols = sorted({p for p in BENCH_PROXIES.values() if p} | {'SPY'})
    fetch_start = (monday - dt.timedelta(days=10)).isoformat() \
        + 'T00:00:00Z'
    fetch_end = (exp_date + dt.timedelta(days=2)).isoformat() \
        + 'T00:00:00Z'
    try:
        closes = _alpaca_daily_closes(symbols, fetch_start, fetch_end)
        fetch_err = None
    except Exception as e:
        closes, fetch_err = {}, type(e).__name__
    spy = closes.get('SPY') or {}
    start_date = max((d for d in spy if d < week), default=None)
    end_date = expiry if expiry in spy else None
    spy_ret = None
    if start_date and end_date:
        spy_ret = round((spy[end_date] / spy[start_date] - 1) * 100, 2)
    base.update({'window_start': start_date, 'window_end': end_date,
                 'spy_return_pct': spy_ret})
    for sec_name in all_sectors:
        proxy = BENCH_PROXIES.get(sec_name)
        if proxy is None:
            sectors_out[sec_name] = {'proxy': None, 'no_proxy': True}
            continue
        entry = {'proxy': proxy, 'window_start': start_date,
                 'window_end': end_date, 'spy_return_pct': spy_ret}
        bars = closes.get(proxy) or {}
        if fetch_err is not None:
            entry.update({'gap': True,
                          'gap_reason': f'fetch_error:{fetch_err}'})
        elif spy_ret is None:
            entry.update({'gap': True,
                          'gap_reason': 'no_spy_window_bars'})
        elif start_date not in bars or end_date not in bars:
            entry.update({'gap': True, 'gap_reason': 'no_proxy_bars'})
        else:
            pret = round((bars[end_date] / bars[start_date] - 1)
                         * 100, 2)
            entry.update({'proxy_return_pct': pret,
                          'rs_pp': round(pret - spy_ret, 2)})
        sectors_out[sec_name] = entry
    return {**base, 'sectors': sectors_out}


def benchmark_cumulative(weeks):
    """Accumulate per-sector RS across counted weeks (ledger order):
    {sector: {'proxy', 'n', 'values', 'sum', 'mean', 'gaps'}}. Gaps
    and no-proxy sectors never contribute a value."""
    out = {}
    for w in weeks:
        b = w.get('sector_benchmarks')
        if not b:
            continue
        for sec_name, e in (b.get('sectors') or {}).items():
            t = out.setdefault(sec_name, {
                'proxy': e.get('proxy'), 'n': 0, 'values': [],
                'sum': 0.0, 'gaps': 0})
            if e.get('rs_pp') is not None:
                t['n'] += 1
                t['values'].append(e['rs_pp'])
                t['sum'] = round(t['sum'] + e['rs_pp'], 2)
            elif e.get('gap'):
                t['gaps'] += 1
    for t in out.values():
        t['mean'] = round(t['sum'] / t['n'], 2) if t['n'] else None
    return out


# ------------------------------------------------------- order (shared)
def order_map(board):
    """Contract symbol -> board-order key, derived from the board
    payload's natives with the diversity replay's exact precedence:
    board_rank if any native carries it; else cost_rank (unranked
    natives sit below the ranked board, ticker order); else
    quality_rank."""
    nats = [r['native'] for r in board.get('rows') or []
            if (r.get('native') or {}).get('contract')]
    order = {}
    if any(n.get('board_rank') is not None for n in nats):
        for n in nats:
            order[n['contract']['symbol']] = (0, n['board_rank'], '')
    elif any(n.get('cost_rank') is not None for n in nats):
        for n in nats:
            if n.get('cost_rank') is not None:
                order[n['contract']['symbol']] = (0, n['cost_rank'], '')
            else:
                order[n['contract']['symbol']] = (1, 0, n['ticker'])
    else:
        for n in nats:
            order[n['contract']['symbol']] = (0, n['quality_rank'], '')
    return order


def universes(pick_rows, order):
    """pick_rows: dicts with ticker/dir/contract/entry_ask/touch_net/
    hold_net. Returns {ruler: [rows sorted in board order, 'net' set]}
    under the replay's universe discipline: a recorded entry ask
    (present, non-zero) and a priced outcome on that ruler."""
    out = {}
    for ruler, field in (('touch', 'touch_net'), ('hold', 'hold_net')):
        rows = []
        for p in pick_rows:
            if p.get('entry_ask') in (None, 0):
                continue
            if p.get(field) is None:
                continue
            q = dict(p)
            q['net'] = p[field]
            q['_ord'] = order.get(p['contract'], (2, 0, p['ticker']))
            rows.append(q)
        rows.sort(key=lambda p: p['_ord'])
        out[ruler] = rows
    return out


# ------------------------------------------------------------- parity
PARITY_BOARDS = ['2026-10-19', '2026-10-26', '2026-11-02', '2026-11-09',
                 '2026-11-16', '2026-11-23', '2026-11-30', '2026-12-07',
                 '2026-12-14']


def study_pick_rows():
    """The diversity replay's dataset prep, verbatim in effect:
    spreads study priced.json with the lookback's Dec-14 hold fill
    applied, and board order from the study's saved board payloads."""
    picks = json.load(open(STUDY_DIR / 'priced.json'))
    fills = {f['contract']: f for f in
             json.load(open(LOOKBACK_DIR / 'dec14_hold_fill.json'))
             ['fills']}
    for p in picks:
        if p.get('naked_hold_net') is None and p['contract'] in fills:
            p['naked_hold_net'] = fills[p['contract']]['naked_hold_net']
        p['touch_net'] = p.get('naked_touch_net')
        p['hold_net'] = p.get('naked_hold_net')
    order = {}
    for wk in PARITY_BOARDS:
        board = json.load(open(STUDY_DIR / 'boards' / f'board_{wk}.json'))
        order.update(order_map(board))
    return picks, order


def run_parity() -> int:
    picks, order = study_pick_rows()
    spec = json.load(open(DIVERSITY_DIR / 'diversity_results.json'))
    spec_results = spec['results']
    arm_of_variant = {'uncapped': 'baseline',
                      'capped_sector2': 'V2_sector2'}
    failures = []
    tables = {}   # (ruler, arm) -> [(board, mine, spec)]
    pooled = {}
    uni_all = universes(picks, order)
    scored = {}   # (week, arm, ruler) -> arm-ruler result
    for wk in PARITY_BOARDS:
        week_uni = {r: [p for p in uni_all[r] if p['week'] == wk]
                    for r in RULERS}
        week_arms = score_universe(week_uni)
        for arm in ARMS:
            for ruler in RULERS:
                scored[(wk, arm, ruler)] = week_arms[arm][ruler]
    for ruler in RULERS:
        for arm, variant in arm_of_variant.items():
            per_board = {}
            for wk in PARITY_BOARDS:
                got = scored[(wk, arm, ruler)]
                want = spec_results[ruler][variant]
                if got['net'] != want['per_board'][wk]:
                    failures.append(
                        f"{ruler} {arm} {wk}: net {got['net']:+.2f} vs "
                        f"replay {want['per_board'][wk]:+.2f}")
                if got['selections'] != want['selections'][wk]:
                    failures.append(
                        f"{ruler} {arm} {wk}: selections differ — mine "
                        f"{got['selections']} vs replay "
                        f"{want['selections'][wk]}")
                per_board[wk] = got['net']
                tables.setdefault((ruler, arm), []).append(
                    (wk, got['net'], want['per_board'][wk],
                     got['n_selected']))
            mine_pooled = round(sum(per_board.values()), 2)
            want_pooled = spec_results[ruler][variant]['pooled']
            pooled[(ruler, arm)] = (mine_pooled, want_pooled)
            if mine_pooled != want_pooled:
                failures.append(
                    f"{ruler} {arm} pooled: {mine_pooled:+.2f} vs "
                    f"replay {want_pooled:+.2f}")
    verdict = 'PASS' if not failures else 'FAIL'
    out = [
        '# Weeklies Top-10 rule shadow — parity record',
        '',
        f"Run 2026-12-22. The scorer's selection+scoring core was run "
        f"over the nine completed boards of the diversity replay's own "
        f"dataset (spreads study priced.json + the lookback's Dec-14 "
        f"hold fill; board order from the study's saved board payloads) "
        f"and every per-board figure and selection was compared against "
        f"`diversity_results.json` — the uncapped arm against the "
        f"replay's baseline walk, the capped arm against V2 sector ≤2. "
        f"**Parity: {verdict}** (all figures exact to the cent; "
        f"selections identical, label for label). Databento spend: "
        f"$0.00. These boards are parity evidence only — they never "
        f"enter the forward ledger; the first counted board is "
        f"2026-12-28.",
        '',
    ]
    for ruler in RULERS:
        out += [f"## {ruler.capitalize()} ruler", '',
                '| Board | Uncapped (mine) | Uncapped (replay) | '
                'Capped ≤2 (mine) | Capped ≤2 (replay) | Picks (U/C) |',
                '|---|---|---|---|---|---|']
        rows_u = tables[(ruler, 'uncapped')]
        rows_c = tables[(ruler, 'capped_sector2')]
        for (wk, mu, wu, nu), (_, mc, wc, nc) in zip(rows_u, rows_c):
            out.append(f"| {wk} | {mu:+.2f} | {wu:+.2f} | {mc:+.2f} | "
                       f"{wc:+.2f} | {nu}/{nc} |")
        pu, wpu = pooled[(ruler, 'uncapped')]
        pc, wpc = pooled[(ruler, 'capped_sector2')]
        out.append(f"| **Pooled** | **{pu:+.2f}** | **{wpu:+.2f}** | "
                   f"**{pc:+.2f}** | **{wpc:+.2f}** | |")
        out.append('')
    out += ['Discrepancies:']
    out += [f'- {f}' for f in failures] or ['- none']
    out.append('')
    (HERE / 'PARITY.md').write_text('\n'.join(out) + '\n')
    print(f"PARITY {verdict}: uncapped touch "
          f"{pooled[('touch', 'uncapped')][0]:+.2f} / hold "
          f"{pooled[('hold', 'uncapped')][0]:+.2f}; capped ≤2 touch "
          f"{pooled[('touch', 'capped_sector2')][0]:+.2f} (target "
          f"+17095.43) / hold "
          f"{pooled[('hold', 'capped_sector2')][0]:+.2f} (target "
          f"+13277.99); {len(failures)} discrepancies. Record: "
          f"PARITY.md.")
    return 0 if verdict == 'PASS' else 6


# ------------------------------------------------------------- forward
def rows_from_hvt_csv(path):
    rows = []
    with open(path, newline='') as f:
        for r in csv.DictReader(f):
            rows.append({
                'week': r['week'], 'ticker': r['ticker'],
                'dir': r['dir'], 'contract': r['contract'],
                'entry_ask': fnum(r['entry_ask']),
                'touch_net': fnum(r['touch_net']),
                'hold_net': fnum(r['hold_net']),
                'expiry': (r.get('expiry') or None),
            })
    return rows


def ensure_hvt_week(week, board_file):
    """Make the hold-vs-touch shadow's per-pick table for `week` exist.
    Returns (exit_code, message_or_None): (0, None) when the table is
    on disk. Mirrors the family consume-or-run pattern; the sibling
    shadow's ledger is never touched (its score_week runs with
    no_ledger=True)."""
    twd = HVT_DIR / 'weeks' / week
    if (twd / 'per-pick.csv').exists():
        return 0, None
    hvt = load_hvt_module()
    if board_file:
        board = json.load(open(board_file))
    else:
        token = hvt.TOKEN_PATH.read_text().strip()
        status, board, err = hvt.fetch_board(week, token)
        if status in (401, 403):
            return 4, (f'board read rejected (HTTP {status}) — scoring '
                       f'not run, nothing appended')
        if board is None or status != 200:
            return 5, (f'board fetch failed (HTTP {status} {err}) — '
                       f'scoring not run, nothing appended')
    if board.get('state') != 'complete':
        return -1, None   # not final — caller prints NO_NEW_BOARD
    try:
        hvt.score_week(week, board, no_ledger=True)
    except Exception as e:
        return 6, (f'hold-vs-touch pricing failed ({type(e).__name__}: '
                   f'{e}) — nothing appended')
    if not (twd / 'per-pick.csv').exists():
        return 6, ('hold-vs-touch scoring produced no per-pick table — '
                   'nothing appended')
    return 0, None


def cumulative(weeks):
    """Cumulative arm figures. An arm accumulates only over the
    ledger weeks whose entry carries it (per-arm forward start —
    ARM_START): weeks before an arm's start hold no entry for it, so
    its totals and its own board count ({arm}_boards) cover only the
    boards that count for that arm."""
    out = {'boards': len(weeks)}
    for arm in ARMS:
        arm_weeks = [w for w in weeks if arm in w['arms']]
        out[f'{arm}_boards'] = len(arm_weeks)
        for ruler in RULERS:
            vals = [w['arms'][arm][ruler] for w in arm_weeks]
            out[f'{arm}_{ruler}'] = round(sum(vals), 2)
            out[f'{arm}_{ruler}_pos'] = sum(1 for v in vals if v > 0)
    return out


STATE_HEADER = [
    '# Weeklies Top-10 rule shadow — ledger',
    '',
    'Adoption record: `files/weeklies-top10-sector-cap-adoption-2026-12-22.md` (Josh, 2026-12-22).',
    'Tracking / measurement only. Forward boards only, from the week of 2026-12-28; the 2026-12-21 board is never counted here.',
    'Arms: UNCAPPED (control — the pre-adoption rule) and CAPPED ≤2 (the adopted rule: same walk, plus at most 2 accepted picks per sector, SECTORS map incl. the "Index ETF" bucket). Same walk otherwise: board order, skip contracts over $2,000, first 10 accepted, $10k even split, fractional contracts. THIRD ARM (2026-12-29, Josh): CAPPED ≤2 NOPRICE — the capped walk with NO price skip at any price, isolating the $2,000 cap\'s marginal effect; it counts from the board of 2027-01-04 only and has its own section below the main table.',
    'Rulers: touch (primary) and hold, priced by the hold-vs-touch shadow (the spreads study\'s pricing). The arms are reported side by side and are NEVER pooled.',
    '',
    '| Week | Uncapped touch | Capped ≤2 touch | Δ touch | Uncapped hold | Capped ≤2 hold | Δ hold |',
    '|---|---|---|---|---|---|---|',
]


def sector_state_lines(weeks):
    """The per-sector forward record + the pre-declared re-check
    marker, as STATE.md lines (cumulative over counted boards)."""
    boards = len(weeks)
    sc = sector_cumulative(weeks)
    lines = [
        '',
        '## Per-sector forward record (counted boards only, from '
        '2026-12-28)',
        '',
        'Basis: per-contract pick outcomes — the sector mixture '
        'study\'s basis — NOT $10k portfolio contributions; the '
        'portfolio results are the arm table above. "Board" = every '
        'board pick priced on that ruler; the arm columns are that '
        'arm\'s selected picks. Cells are n / total / mean per '
        'contract.',
    ]
    if not sc['board_picks']:
        lines += ['', 'No counted boards yet — these tables populate '
                      'from the week of 2026-12-28.']
    else:
        picks = ', '.join(
            f"{sec} {n}" for sec, n in sorted(
                sc['board_picks'].items(),
                key=lambda kv: (-kv[1], kv[0])))
        lines += ['', f"Board picks by sector (recorded entry ask, "
                      f"either ruler): {picks}."]
        for ruler in RULERS:
            cr = sc['rulers'][ruler]
            lines += ['', f"### {ruler.capitalize()} ruler", '',
                      '| Sector | Board | Uncapped | Capped ≤2 |',
                      '|---|---|---|---|']
            for sec in _sector_rows(cr, ('board', 'uncapped',
                                         'capped_sector2')):
                lines.append(
                    f"| {sec} | {_fmt_agg(cr['board'].get(sec))} | "
                    f"{_fmt_agg(cr['uncapped'].get(sec))} | "
                    f"{_fmt_agg(cr['capped_sector2'].get(sec))} |")
            lines += [
                '',
                f"Cap-skip accounting — {ruler}: picks the cap "
                f"passed over vs the fill-ins that replaced them, by "
                f"sector (n / total / mean per contract). This is "
                f"the cap's running realized cost/benefit on the "
                f"swapped picks, split by sector; the whole-portfolio "
                f"effect is the arm table's Δ column above.", '',
                '| Sector | Cap-skipped | Fill-ins | Net (fill-ins '
                '− skipped totals) |',
                '|---|---|---|---|']
            tot_skip = tot_fill = 0.0
            for sec in _sector_rows(cr, ('cap_skipped', 'fill_in')):
                sk = cr['cap_skipped'].get(sec)
                fi = cr['fill_in'].get(sec)
                tot_skip += sk['total'] if sk else 0.0
                tot_fill += fi['total'] if fi else 0.0
                net = (fi['total'] if fi else 0.0) - \
                    (sk['total'] if sk else 0.0)
                lines.append(
                    f"| {sec} | {_fmt_agg(sk)} | {_fmt_agg(fi)} | "
                    f"{net:+.2f} |")
            lines.append(f"| **All sectors** | | | "
                         f"**{tot_fill - tot_skip:+.2f}** |")
    lines += [
        '',
        '## Sector re-check (pre-declared, 2026-12-22)',
        '',
        f"The 9-board history could not distinguish sectors "
        f"(mixture study: the label-shuffle placebo put the real "
        f"spread of sector means at the 40th percentile on touch / "
        f"26th on hold — "
        f"`files/weeklies-sector-mixture-study-2026-12-22.md`). This "
        f"tracking exists to build the forward record that could "
        f"one day show an era-consistent sector effect; nothing is "
        f"tuned on it meanwhile. Pre-declared re-check: when the "
        f"forward record reaches 8 counted boards (progress: "
        f"{boards} of 8; earliest the board of 2027-02-15, scored "
        f"~2027-02-19 — expected mid/late Feb 2027), the mixture "
        f"study's label-shuffle test is re-run on the 9 history "
        f"boards plus the forward boards combined. The re-check "
        f"rides the same ≥8-board readout as the verdict-frame "
        f"read — no separate delivery, and weekly accrual stays "
        f"silent until then. The sector-benchmark table below is "
        f"the sector-beta side of that same read: it says what "
        f"each sector itself did over the forward boards, so a "
        f"sector effect in the pick record can be checked "
        f"against the sector's own tape before it is believed.",
    ]
    return lines


def benchmark_state_lines(weeks):
    """The sector-ETF benchmark record, as STATE.md lines: what each
    sector itself did (proxy RS vs SPY) over each counted board's
    own window, accumulated per sector."""
    bc = benchmark_cumulative(weeks)
    lines = [
        '',
        '## Sector benchmarks — what the sectors themselves did '
        '(counted boards only)',
        '',
        'Purpose: at the pre-declared 8-board sector re-check '
        'above, separate sector beta from pick performance — for '
        'each sector, this table records what the sector itself '
        'did that week alongside what our picks in it did (the '
        'per-sector record above). A sector whose picks lost '
        'while its proxy beat SPY is a pick story; a sector whose '
        'picks lost with its proxy is beta. RS is the proxy ETF\'s '
        'return over the board\'s own window (close of the last '
        'session before the board\'s Monday -> close on the '
        'board\'s expiry day) minus SPY\'s return over the same '
        'window, in percentage points, from Alpaca SIP daily bars '
        '(adjustment=all). Forward only, from the 2026-12-28 '
        'board; a week with no bars for a proxy is recorded as a '
        'gap, never a zero. Crypto-linked and Index ETF have no '
        'proxy — none is substituted.',
    ]
    if not bc:
        lines += ['', 'No counted boards yet — this table '
                      'populates from the week of 2026-12-28.']
        return lines
    lines += [
        '',
        '| Sector | Proxy | Weeks | RS by week (pp) | Cumulative '
        'RS (pp) | Mean RS (pp) |',
        '|---|---|---|---|---|---|',
    ]
    order = sorted(
        bc, key=lambda s: (-(bc[s]['n']), s))
    for sec_name in order:
        t = bc[sec_name]
        if t['proxy'] is None:
            lines.append(f"| {sec_name} | no proxy | — | — | — | "
                         f"— |")
            continue
        vals = ', '.join(f"{v:+.2f}" for v in t['values']) or '—'
        if t['gaps']:
            vals += f" (+{t['gaps']} gap)"
        mean = f"{t['mean']:+.2f}" if t['mean'] is not None else '—'
        lines.append(f"| {sec_name} | {t['proxy']} | {t['n']} | "
                     f"{vals} | {t['sum']:+.2f} | {mean} |")
    return lines


def third_arm_state_lines(cum, weeks):
    """The capped_sector2_noprice arm's own section: per-week figures
    beside capped_sector2 (its control — the Δ is the price cap's
    marginal effect that week), over only the boards that count for
    the arm (its ledger entries, from 2027-01-04)."""
    arm = 'capped_sector2_noprice'
    arm_weeks = [w for w in weeks if arm in w['arms']]
    lines = [
        '',
        '## Third arm — CAPPED ≤2 NOPRICE (sector cap ≤2, no price '
        'cap)',
        '',
        'Registered 2026-12-29 at Josh\'s decision (record: '
        '`files/weeklies-top10-third-arm-registration-2026-12-29.md`). '
        'The walk is capped_sector2\'s exactly, except the $2,000 '
        'price skip never applies — no contract is skipped for price, '
        'however expensive. The arm exists to isolate the price '
        'cap\'s own marginal effect against capped_sector2 as its '
        'control (Claude\'s Task 020 covers the historical side of '
        'the same question). Forward start: the board of **2027-01-04** '
        '— no earlier board counts for this arm, not even 2026-12-28. '
        'Comparison only: the arm has no pass/fail limbs of its own; '
        'it is read beside this shadow when the ARM reaches ≥8 '
        'counted boards (earliest ~2027-03-01). The governed rule is '
        'untouched — the registered top-10 keeps the $2,000 cap; '
        'this arm changes no selection Josh trades.',
    ]
    if not arm_weeks:
        lines += ['', 'No counted boards for this arm yet — its '
                      'first counted board is 2027-01-04.']
        return lines
    lines += [
        '',
        '| Week | Noprice touch | Δ vs capped ≤2 (touch) | Noprice '
        'hold | Δ vs capped ≤2 (hold) |',
        '|---|---|---|---|---|',
    ]
    for w in arm_weeks:
        a = w['arms']
        lines.append(
            f"| {w['week']} | {a[arm]['touch']:+.2f} | "
            f"{a[arm]['touch'] - a['capped_sector2']['touch']:+.2f} | "
            f"{a[arm]['hold']:+.2f} | "
            f"{a[arm]['hold'] - a['capped_sector2']['hold']:+.2f} |")
    n = cum[f'{arm}_boards']
    lines += [
        '',
        f"**Arm cumulative ({n} counted board(s) for this arm):** "
        f"touch {cum[f'{arm}_touch']:+.2f} "
        f"({cum[f'{arm}_touch_pos']} of {n} boards positive) vs "
        f"capped ≤2 over the same boards — see the main table; "
        f"hold {cum[f'{arm}_hold']:+.2f}. Never pooled with the "
        f"other arms.",
    ]
    return lines


def render_state(cum, weeks):
    lines_out = list(STATE_HEADER)
    for w in weeks:
        a = w['arms']
        lines_out.append(
            f"| {w['week']} | {a['uncapped']['touch']:+.2f} | "
            f"{a['capped_sector2']['touch']:+.2f} | "
            f"{a['capped_sector2']['touch'] - a['uncapped']['touch']:+.2f} | "
            f"{a['uncapped']['hold']:+.2f} | "
            f"{a['capped_sector2']['hold']:+.2f} | "
            f"{a['capped_sector2']['hold'] - a['uncapped']['hold']:+.2f} |")
    lines_out += [
        '',
        f"**Cumulative ({cum['boards']} counted board(s)):** touch — "
        f"uncapped {cum['uncapped_touch']:+.2f} "
        f"({cum['uncapped_touch_pos']} of {cum['boards']} boards "
        f"positive) vs capped ≤2 {cum['capped_sector2_touch']:+.2f} "
        f"({cum['capped_sector2_touch_pos']} of {cum['boards']}); "
        f"hold — uncapped {cum['uncapped_hold']:+.2f} vs capped ≤2 "
        f"{cum['capped_sector2_hold']:+.2f}. The arms are two "
        f"portfolios on the same boards; their figures are never added "
        f"together.",
    ]
    lines_out += third_arm_state_lines(cum, weeks)
    lines_out += sector_state_lines(weeks)
    lines_out += benchmark_state_lines(weeks)
    lines_out += [
        '',
        'Read standard: weekly progress is silent accrual. The verdict-'
        'frame read comes at ≥8 counted boards (earliest: the board of '
        '2027-02-15, scored ~2027-02-19) and presents both arms side by '
        'side on both rulers — a comparison presented to Josh, never an '
        'automatic change. No pass/fail limbs are set for the capped '
        'arm; the adoption record says why. A capped-arm result never '
        'alters the board, the uncapped control, or any other shadow. '
        'The third arm (noprice) is read separately, beside this '
        'shadow, when the arm itself reaches ≥8 counted boards '
        '(earliest ~2027-03-01) — also a comparison for Josh, with no '
        'limbs of its own.',
        '',
        'Parity (2026-12-22, pre-forward): the scorer\'s core '
        'reproduced the diversity replay\'s nine-board figures to the '
        'cent on both rulers, both arms, with identical selections — '
        'see `PARITY.md` in this directory. Those boards are parity '
        'evidence only, never counted.',
    ]
    return '\n'.join(lines_out) + '\n'


def update_ledger(week, arms, sectors=None, benchmarks=None):
    ledger_path = HERE / 'ledger.json'
    ledger = {'weeks': [], 'verdict_reported': False}
    if ledger_path.exists():
        ledger = json.load(open(ledger_path))
    entry = {'week': week,
             'arms': {arm: {ruler: arms[arm][ruler]['net']
                            for ruler in RULERS}
                      for arm in ARMS if week >= ARM_START[arm]}}
    if sectors is not None:
        entry['sectors'] = sectors
    if benchmarks is not None:
        entry['sector_benchmarks'] = benchmarks
    ledger['weeks'] = [w for w in ledger['weeks'] if w['week'] != week]
    ledger['weeks'].append(entry)
    ledger['weeks'].sort(key=lambda w: w['week'])
    json.dump(ledger, open(ledger_path, 'w'), indent=1)
    cum = cumulative(ledger['weeks'])
    (HERE / 'STATE.md').write_text(render_state(cum, ledger['weeks']))
    return cum, ledger


def score_forward_week(week, board_file, no_ledger):
    code, msg = ensure_hvt_week(week, board_file)
    if code == -1:
        print('NO_NEW_BOARD')
        return 0
    if code != 0:
        print(f'Weeklies Top-10 rule shadow, week of {week}: {msg}.')
        return code
    twd = HVT_DIR / 'weeks' / week
    rows = rows_from_hvt_csv(twd / 'per-pick.csv')
    board_path = twd / 'board.json'
    if board_path.exists():
        order = order_map(json.load(open(board_path)))
        order_source = 'board_payload_natives'
    else:
        order = {r['contract']: (0, i, '') for i, r in enumerate(rows)}
        order_source = 'per_pick_row_order (board.json absent)'
    uni = universes(rows, order)
    arms = score_universe(uni)
    sectors = sector_tally(rows, uni, arms)
    benchmarks = sector_benchmarks(week, rows)

    week_dir = HERE / 'weeks' / week
    week_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        'week': week, 'source': 'hold_vs_touch_per_pick',
        'order_source': order_source,
        'universe': {ruler: len(uni[ruler]) for ruler in RULERS},
        'arms': {arm: {ruler: {k: arms[arm][ruler][k] for k in
                               ('net', 'n_selected', 'selections',
                                'cap_skips')}
                       for ruler in RULERS} for arm in ARMS},
        'sectors': sectors,
        'sector_benchmarks': benchmarks,
    }
    json.dump(summary, open(week_dir / 'summary.json', 'w'), indent=1)
    with open(week_dir / 'per-pick.csv', 'w', newline='') as f:
        wtr = csv.writer(f)
        wtr.writerow(['week', 'arm', 'ruler', 'ticker', 'dir', 'sector',
                      'contract', 'entry_ask', 'net_per_contract',
                      'contracts', 'contribution'])
        for arm in ARMS:
            for ruler in RULERS:
                for c in arms[arm][ruler]['contributions']:
                    wtr.writerow([week, arm, ruler, c['ticker'], c['dir'],
                                  c['sector'], c['contract'],
                                  c['entry_ask'], c['net_per_contract'],
                                  c['contracts'], c['contribution']])

    counts = week >= FORWARD_START
    cum = None
    verdict_ready = False
    if not no_ledger and counts:
        cum, ledger = update_ledger(week, arms, sectors, benchmarks)
        if cum['boards'] >= VERDICT_BOARDS and \
                not ledger.get('verdict_reported'):
            ledger['verdict_reported'] = True
            json.dump(ledger, open(HERE / 'ledger.json', 'w'), indent=1)
            verdict_ready = True
    u, c = arms['uncapped'], arms['capped_sector2']
    wk_txt = (f"week of {week}: touch — uncapped {u['touch']['net']:+.2f} "
              f"({u['touch']['n_selected']} picks) vs capped ≤2 "
              f"{c['touch']['net']:+.2f} "
              f"({c['touch']['n_selected']} picks, "
              f"{len(c['touch']['cap_skips'])} cap skip(s)); hold — "
              f"uncapped {u['hold']['net']:+.2f} vs capped ≤2 "
              f"{c['hold']['net']:+.2f}")
    if week >= ARM_START['capped_sector2_noprice']:
        np_arm = arms['capped_sector2_noprice']
        wk_txt += (f"; capped ≤2 noprice — touch "
                   f"{np_arm['touch']['net']:+.2f} "
                   f"({np_arm['touch']['n_selected']} picks), hold "
                   f"{np_arm['hold']['net']:+.2f}")
    if cum is None:
        print(f'SCORED Weeklies Top-10 rule shadow, {wk_txt}. '
              f'(Not a counted week — before the 2026-12-28 forward '
              f'start or ledger suppressed.)')
        return 0
    cum_txt = (f"Cumulative over {cum['boards']} counted board(s): "
               f"touch uncapped {cum['uncapped_touch']:+.2f} vs capped "
               f"≤2 {cum['capped_sector2_touch']:+.2f}; hold uncapped "
               f"{cum['uncapped_hold']:+.2f} vs capped ≤2 "
               f"{cum['capped_sector2_hold']:+.2f} (arms never pooled).")
    if cum['capped_sector2_noprice_boards']:
        cum_txt += (f" Third arm (noprice, counted from 2027-01-04): "
                    f"touch {cum['capped_sector2_noprice_touch']:+.2f} "
                    f"over {cum['capped_sector2_noprice_boards']} "
                    f"board(s); hold "
                    f"{cum['capped_sector2_noprice_hold']:+.2f}.")
    if verdict_ready:
        print(f'REPORT Weeklies Top-10 rule shadow, {wk_txt}. '
              f'{cum_txt} VERDICT-FRAME READ READY: ≥8 counted boards '
              f'reached. Both arms are presented side by side on both '
              f'rulers in STATE.md; the read is a comparison for Josh — '
              f'nothing changes by itself, and the capped arm\'s '
              f'adoption already stands on the 2026-12-22 decision. '
              f'The pre-declared sector re-check is due at this same '
              f'read: STATE.md carries the cumulative per-sector '
              f'tables for the mixture study\'s label-shuffle test '
              f're-run on history + forward combined.')
    else:
        print(f'SCORED Weeklies Top-10 rule shadow, {wk_txt}. '
              f'{cum_txt}')
    return 0


def main(argv) -> int:
    week = None
    board_file = None
    no_ledger = False
    parity = False
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == '--board-file':
            board_file = args.pop(0)
        elif a == '--no-ledger':
            no_ledger = True
        elif a == '--parity':
            parity = True
        elif a.startswith('--'):
            print(f'score_top10_rule: unknown option {a}', file=sys.stderr)
            return 5
        elif week is None:
            week = a
        else:
            print(f'score_top10_rule: unexpected argument {a}',
                  file=sys.stderr)
            return 5
    if parity:
        return run_parity()
    week = week or current_monday()
    if dt.datetime.strptime(week, '%Y-%m-%d').date().weekday() != 0:
        print(f'score_top10_rule: {week} is not a Monday',
              file=sys.stderr)
        return 5
    return score_forward_week(week, board_file, no_ledger)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
