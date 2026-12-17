"""Futures Sweep OVERNIGHT — forward shadow (2026-12-16, Josh).

TRACKING / measurement ONLY: no orders, no live sends, no alerts,
nothing to TradersPost or any broker, and no interaction of any
kind with the parent book's live-send path — this module never
reads FUTURES_SWEEP_SENDS_ENABLED, never touches the parent book's
episode ledger, state, or kill-switch accounting, and its modeled
P&L never enters the sent book's high-water-mark math.

This module is the transplant test registered in
files/futures-sweep-overnight-forward-shadow-registration-
2026-12-16.md: the parent book's (compass/futures_sweep.py)
opening-range sweep & reclaim, re-anchored from the US cash open to
the London open. The question it answers is whether the METHOD
travels outside the cash-open window; the cautionary prior is the
parent book's mgc_extended configuration (the one later-hours
variant measured before this test: 13 trades, -$157.12, PF 0.72).

Everything mechanical is the parent's own code, not a fork: the
strategy machine (futures_sweep.new_state / on_bar, carrying this
book's window in the machine state), the 5-minute aggregation
(futures_sweep.aggregate_buckets on the CT clock), the bar polling
(futures_shadow_common.poll_bars) and the gauntlet accounting the
machine itself carries (entry at signal close +/- 1 tick adverse;
stop fill -/+ 2 ticks adverse; $0.62/contract/side; the -/+4-tick
p90 stress repricing on the same trades).

Frozen shape (registration):
- Roots MES, MNQ, MYM only — 1 modeled micro each.
- Anchor range: 5-min bars starting 02:00 <= start < 02:15 CT
  (the first 15 minutes of the London session; 02:00 CT is 08:00
  London in both winter and summer, an hour off in the DST
  transition weeks — the anchor is frozen as CT clock time).
- Entries 02:15 <= start < 04:00 CT (105 minutes, the parent's
  window length): sweep & reclaim, probe <= 1.0 x anchor range,
  stop = signal-bar extreme -/+ 2 ticks, target 1.5R, exits on
  bars after the entry bar (target before stop), flatten at the
  04:00 CT bar's close.
- Configurations: 'overnight_as_written' (one trade per root per
  session) and 'overnight_unlimited' (re-entries; the headline
  configuration, mirroring the parent's live-book choice).
- Silent: no Discord alerts. Reporting is the state summary.
- Sample rule: episodes form only from bars that complete after
  the deployed shadow's bootstrap watermark (the parent's
  pattern); the first eligible session is the first session whose
  02:00 CT bar the shadow itself feeds, recorded in the state
  summary. No backfill.
- Gate: FUTURES_SWEEP_OVERNIGHT_ENABLED (default OFF), armed on
  the engine only. With the flag off, scan() is a no-op and this
  module changes nothing anywhere.

Wiring: the driver is an engine pre-ICT unit (its own transaction
via Engine._pre_ict_unit, the 2026-11-15 isolation pattern),
exactly like the parent book. Neither can throw into the engine
tick.
"""
import time
import uuid
from datetime import date as _date

from sqlalchemy import select, update

from .futures_shadow_common import book_stats, poll_bars
from .futures_sweep import PANEL, alias_for, aggregate_buckets, new_state, on_bar
from .market import CT
from .store import identity
from .store import futures_sweep_overnight_episodes as episodes

VERSION = 'futures-sweep-overnight-v1'
KIND = 'futures_sweep_overnight'
STATE_KEY = 'futures_sweep_overnight:state'
MACHINE_PREFIX = 'futures_sweep_overnight:machine:'

ROOTS = ['MES', 'MNQ', 'MYM']

# The frozen overnight window, CT minutes after midnight.
ON_OR_LO, ON_OR_HI = 120, 135      # anchor bars start 02:00 <= start < 02:15 CT
ON_TW_LO = 135                     # trade-window bars start >= 02:15 CT
ON_CUTOFF = 240                    # 04:00 CT: last entry bar starts < 240;
                                   # the 240 bar is bracket-then-flatten
ON_FEED_HI = 270                   # buckets fed up to 04:30 CT (the first
                                   # bucket past the cutoff triggers the
                                   # fallback flatten when 04:00 is missing)

CONFIG_DEFS = (
    {'name': 'overnight_as_written', 'one_per_day': True},
    {'name': 'overnight_unlimited', 'one_per_day': False},
)
CONFIG_NAMES = [d['name'] for d in CONFIG_DEFS]
HEADLINE_CONFIG = 'overnight_unlimited'
EARLY_FLAG_NET = -1500.0           # pooled per configuration, report only


def _config_def(name):
    for d in CONFIG_DEFS:
        if d['name'] == name:
            return d
    return CONFIG_DEFS[0]


def _cutoff_label(minute):
    return '%d:%02d CT' % (minute // 60, minute % 60)


# ---------------------------------------------------------------------------
# Episode persistence + the live driver. scan() runs as an engine
# pre-ICT unit in the unit's own transaction: machine state and
# episode writes commit or roll back together. (The parent book's
# persistence shape, minus alerts and minus the live-send hooks —
# this book has neither.)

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
    return MACHINE_PREFIX + root + ':' + cfg_name


def _open_episode(db, c, root, cfg_name, ev, bar, now, sample):
    tick, tickval = PANEL[root]
    p = {
        'id': identity('futures-sweep-overnight-episode-v1', root,
                       cfg_name, ev['date'], bar['start_ts'], ev['side']),
        'version': VERSION, 'strategy': 'futures-sweep-overnight-shadow',
        'config': cfg_name,
        'symbol': root, 'underlying': root,
        'side': 'long' if ev['side'] == 1 else 'short', 'dir': ev['side'],
        'status': 'open', 'stage': 'open', 'sample': sample,
        'created_at': now, 'updated_at': now,
        'signal': {'date': ev['date'], 'minute': ev['minute'],
                   'bar_ts': bar['start_ts'],
                   'window': 'overnight_london_anchor',
                   'anchor_label': '02:00-02:15 CT',
                   'cutoff': ON_CUTOFF,
                   'cutoff_label': _cutoff_label(ON_CUTOFF),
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


def _apply_event(db, c, root, cfg_name, ev, bar, now, sample, open_eps):
    """Book one machine event: episode create/update + lifecycle
    event. open_eps maps (root, config) -> its open episode
    payload. No alerts, no sends — this book is silent and
    tracking-only by registration."""
    key = (root, cfg_name)
    if ev['type'] == 'entry':
        p, _created = _open_episode(db, c, root, cfg_name, ev, bar,
                                    now, sample)
        open_eps[key] = p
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
            if row.get('config') == cfg_name:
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
        if open_eps.get(key) is p:
            del open_eps[key]
        return p
    return p


def _write_state(db, c, now, extra=None):
    """Recompute the summary from this book's OWN episode table:
    counts, per-root headline + stress stats per configuration,
    pooled totals per configuration, the verdict clock (weeks
    since the first eligible session; verdict at >= 12 weeks AND
    >= 50 trades per root per configuration — factual reporting
    only), and the report-only early flag (pooled net <= -$1,500
    within a configuration)."""
    rows = c.execute(select(episodes.c.payload)).scalars().all()
    counts = {'created': 0, 'open': 0, 'closed': 0}
    per_root = {}
    for p in rows:
        counts['created'] += 1
        if p['status'] in counts:
            counts[p['status']] += 1
        r = per_root.setdefault(
            p['symbol'],
            {name: {'nets': [], 'stress': []} for name in CONFIG_NAMES})
        bucket = r.get(p.get('config'))
        if bucket is not None and p.get('result'):
            bucket['nets'].append(p['result']['net'])
            bucket['stress'].append(p['result']['stress_net'])

    def _sub(bucket):
        s = book_stats(bucket['nets'])
        s['stress_net'] = round(sum(bucket['stress']), 2)
        return s

    roots_out = {}
    pooled_buckets = {name: {'nets': [], 'stress': []}
                      for name in CONFIG_NAMES}
    for root in ROOTS:
        r = per_root.get(root) or {name: {'nets': [], 'stress': []}
                                   for name in CONFIG_NAMES}
        roots_out[root] = {name: _sub(r[name]) for name in CONFIG_NAMES}
        for name in CONFIG_NAMES:
            pooled_buckets[name]['nets'].extend(r[name]['nets'])
            pooled_buckets[name]['stress'].extend(r[name]['stress'])
    pooled = {name: _sub(pooled_buckets[name]) for name in CONFIG_NAMES}
    early_flag = {name: pooled[name]['net'] <= EARLY_FLAG_NET
                  for name in CONFIG_NAMES}
    old = db.get(c, STATE_KEY, {})
    first_session = old.get('first_session')
    weeks = None
    if first_session:
        weeks = round((_date.today() - _date.fromisoformat(first_session)).days
                      / 7.0, 1)
    state = {'version': VERSION, 'at': now, 'counts': counts,
             'configs': CONFIG_NAMES, 'headline_config': HEADLINE_CONFIG,
             'per_root': roots_out, 'pooled': pooled,
             'early_flag': early_flag,
             'book': {r: {'tick': PANEL[r][0], 'tickval': PANEL[r][1]}
                      for r in ROOTS},
             'bootstrap_at': old.get('bootstrap_at'),
             'first_session': first_session,
             'weeks_since_first_session': weeks,
             'gap_polls': old.get('gap_polls', 0),
             **(extra or {})}
    db.put(c, STATE_KEY, state)
    return state


def scan(db, c, cfg, now):
    """One live pass over the overnight book: poll each root's
    newly arrived 1-minute bars, aggregate the completed 5-minute
    CT buckets, feed them into the root's persisted machines (both
    configurations), and book the events as episodes. Runs inside
    the caller's (engine unit) transaction. A no-op unless the
    book's own flag is on."""
    if not getattr(cfg, 'futures_sweep_overnight_enabled', False):
        return {'ran': False, 'reason': 'disabled'}
    state = db.get(c, STATE_KEY, {})
    if 'bootstrap_at' not in state:
        state['bootstrap_at'] = now
        state['gap_polls'] = 0
        db.put(c, STATE_KEY, state)
    open_eps = {}
    fed = 0
    tally = {name: {'entries': 0, 'closes': 0} for name in CONFIG_NAMES}
    for root in ROOTS:
        # One poll per root feeds both configurations' machines
        # (same bars, same buckets; the machines differ only in
        # the one_per_day flag). Their cursors advance in lockstep.
        machines = []
        for d in CONFIG_DEFS:
            cfg_name = d['name']
            mkey = _machine_key(root, cfg_name)
            m = db.get(c, mkey)
            if m is None:
                m = {'state': new_state(root, d['one_per_day'],
                                        ON_CUTOFF, or_lo=ON_OR_LO,
                                        or_hi=ON_OR_HI, tw_lo=ON_TW_LO),
                     'fed_bucket_ts': None, 'poll_after': None,
                     'bootstrapped_at': now}
            machines.append((cfg_name, mkey, m))
        bars, gap = poll_bars(db, c, alias_for(root), root,
                              machines[0][2].get('poll_after'))
        if gap:
            state['gap_polls'] = state.get('gap_polls', 0) + 1
            db.put(c, STATE_KEY, state)
        buckets = aggregate_buckets(bars, ON_FEED_HI, tz=CT, lo=ON_OR_LO)
        if any(m.get('poll_after') is None for _, _, m in machines):
            # Bootstrap watermark (the parent's pattern): episodes
            # form only from bars that complete AFTER the shadow is
            # live — the cursor starts at the newest polled bar and
            # history is never fed. The first session whose 02:00
            # CT bar the shadow itself feeds becomes the first
            # eligible session.
            done = [b for b in buckets if b['start_ts'] + 300 <= now]
            for cfg_name, mkey, m in machines:
                if m.get('poll_after') is None:
                    m['poll_after'] = bars[-1]['ts'] if bars else now
                    m['fed_bucket_ts'] = done[-1]['start_ts'] \
                        if done else 0
                db.put(c, mkey, m)
            continue
        # Consume every polled minute except those belonging to a
        # CT bucket that has not completed yet — those are
        # re-polled next pass (poll_after stays before them).
        incomplete = [b['start_ts'] for b in buckets
                      if b['start_ts'] + 300 > now]
        horizon = min(incomplete) if incomplete else None
        for b in buckets:
            if b['start_ts'] + 300 > now:
                continue
            if b['minute'] == ON_OR_LO and not state.get('first_session'):
                state['first_session'] = b['date']
                db.put(c, STATE_KEY, state)
            sample = bool(state.get('first_session')) \
                and b['date'] >= state['first_session']
            for cfg_name, mkey, m in machines:
                if b['start_ts'] <= (m.get('fed_bucket_ts') or 0):
                    continue
                evs = on_bar(m['state'], b['date'], b['minute'],
                             b['o'], b['h'], b['l'], b['c'])
                m['fed_bucket_ts'] = b['start_ts']
                fed += 1
                for ev in evs:
                    if ev['type'] == 'entry':
                        tally[cfg_name]['entries'] += 1
                    if ev['type'] == 'close':
                        tally[cfg_name]['closes'] += 1
                    _apply_event(db, c, root, cfg_name, ev, b, now,
                                 sample, open_eps)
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
    summary = _write_state(db, c, now)
    counts = summary['counts']
    return {'ran': True, 'roots': len(ROOTS), 'fed': fed,
            'entries': tally['overnight_as_written']['entries'],
            'closes': tally['overnight_as_written']['closes'],
            'entries_unlimited': tally['overnight_unlimited']['entries'],
            'closes_unlimited': tally['overnight_unlimited']['closes'],
            'open_episodes': counts['open'],
            'first_session': summary.get('first_session')}


class FuturesSweepOvernight:
    """Lease-guarded standalone driver (parity with the house
    shadow pattern) — the engine unit is the production path; this
    class exists for tests and manual passes."""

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
            if not self.db.lease(c, 'futures-sweep-overnight',
                                 self.owner, 300):
                return
        self.process(self.now(time.time()))
