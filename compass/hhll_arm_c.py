"""HH/LL + Fibonacci — Arm C LIVE state machine (Override 3, Stage 1).

Spec: goals/market-compass-trading-improvements/files/
hhll-arm-c-live-spec-2026-12-29.md, INCLUDING both addenda:

  - Fence addendum: MES/MNQ are fenced out of the Futures Sweep's
    window — no entry fills on bars starting in [08:25, 10:35) CT,
    and any open MES/MNQ position is market-flattened at the first
    bar starting >= 08:25 CT on the frozen flatten terms (bar open,
    1 tick adverse). MGC/MCL run the full session. Measured in
    files/hhll-arm-c-fence-measurement-2026-12-29.md (fenced Arm C:
    234 trades, +$3,821.35 over the forward window).
  - Waiver addendum (2026-12-29 (2), Josh: "don't worry about the
    guard or cap, just implement the trading"): NO kill-switch
    guard, NO lifetime cap, NO entries-blocking logic of any kind is
    built here. Modeled state is tracked for REPORTING only — it
    records, it never gates.

Construction: the frozen HH/LL+Fib spec section 3
(files/hhll-fib-futures-spec-2026-12-03.md) as scored by the forward
shadow (files/hhll-fib-forward-registration-2026-12-03.md section 2),
Arm C ONLY: entry at the 0.500 retracement of the live impulse leg,
stop beyond the 0.668 retracement + 0.25 x ATR(14) buffer, target at
the leg extreme. Fractal swings n=2 (house `fractal_swings`
semantics, identical to compass/ict_common.py), trend from the two
most recent confirmed swing highs/lows, leg live once its range
reaches 1.0 x ATR(14) (Wilder, causal, seeded per trade date),
levels recomputed at every bar close while the leg is live, one
pending per root per leg, one open position per root, a filled
entry consumes the leg. Entries only before 14:45 CT; a close
beyond the leg origin exits at the next bar's open (structure
invalidation); everything flattens at the first bar starting
>= 15:45 CT. Sessions are full CME trade dates (17:00 CT start;
trade date = CT date of bar time + 7h).

Fill rules are the frozen FORWARD rules exactly (strict
trade-through for limit entry and target; stop triggers at/through
filled at the stop -/+ 1 tick, or at the open -/+ 1 tick when the
bar opens beyond the stop; invalidation / flatten / fence exits at
the bar open -/+ 1 tick; an entry bar that also trades through the
stop level is NO trade). Costs: $0.62 per side ($1.24 round trip),
1 micro per root — the shadow's ruler, so modeled nets are directly
comparable to the shadow ledger.

This module is an INCREMENTAL port of the arrears scorer's
`run_day` (hidden_files/hhll-fib-forward-2026-12-03/code/shadow.py,
forward mode, arm 'C'), plus the fence exactly as implemented by
the fence measurement's reference scorer (shadow_fence.py run_day
with fence=True). The per-bar step order is copied line-for-line in
spirit: flatten check -> fence flatten -> scheduled invalidation
exit -> bracket walk -> pending fill attempt -> invalidation check
at the close -> swing confirmations / trend / leg -> running
extreme update + pending (re)arm. The parity gate
(tests/test_hhll_arm_c_parity.py) pins the port: fed the stored
1-minute bars for trade dates 2026-12-07 -> 2026-12-28 it must
reproduce the fence measurement's fenced trade set (234 trades,
+$3,821.35) and, with the fence disabled, the recorded ledger's
Arm C rows (245 trades, +$3,695.21) trade-for-trade.

Live seam (Stage 2 wiring, NOT done in this stage): the engine tick
feeds each new 1-minute bar to `HhllArmCBook.on_bar1m(root, bar)`
(bar = {'ts','o','h','l','c'} dict, epoch seconds, ascending per
root) and gets back a list of event dicts:

  pending_armed / pending_changed / pending_voided — the resting
      limit the send layer should place / replace / cancel, with
      entry/stop/target levels on the event;
  fill — a modeled fill (the position is now modeled open);
  close — a modeled close with reason + net (the send layer books
      it and sends any cleanup exit; the broker bracket owns
      stop/target exits per the spec's send-path design).

There is NO send logic and NO guard/blocking logic in this module.
State round-trips through `to_state` / `from_state` as plain
JSON-safe dicts so the engine can persist it in its store per root.

Interpretation choices (documented per the build ticket; each was
resolved in favour of shadow.py + the fence reference's stated
rules):

  1. The >= 20-bar day filter lives in shadow.py's `build_bars15`,
     NOT in `run_day`; the machine therefore has no such filter.
     A streaming machine cannot know a day's final bar count in
     advance, and every scored forward date has >= 20 bars, so the
     parity gate is unaffected. (In live use a thin holiday session
     would be traded by this machine where the arrears scorer would
     skip the day — a named, accepted divergence of the live port,
     bounded by the 14:45/15:45 session rules.)
  2. A position still open when a trade date's bars end without a
     flatten bar records NO trade (run_day only appends a trade on
     a close); the live machine drops it silently at the trade-date
     rollover, exactly mirroring that.
  3. The fence flatten fires at the first bar whose start is
     >= 08:25 CT while a position is open (on the 15-minute grid
     that is the 08:30 bar), per the reference implementation —
     not at a hypothetical 08:25 bar, which cannot exist on the
     clock-aligned grid.
"""
import datetime as dt
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")

# Root -> (tick size, tick value $) — the gauntlet panel columns, as
# encoded in shadow.py's ROOTS. Multiplier (dollars per point) is
# tick value / tick: MNQ 2, MES 5, MGC 10, MCL 100 — identical to
# compass.instruments.future_spec multipliers for these roots.
ROOTS = {'MNQ': (0.25, 0.5), 'MES': (0.25, 1.25),
         'MGC': (0.1, 1.0), 'MCL': (0.01, 1.0)}
ALIASES = {'MNQ': 'MNQ.c.0', 'MES': 'MES.c.0',
           'MGC': 'MGC.v.0', 'MCL': 'MCL.v.0'}
ALIAS_TO_ROOT = {v: k for k, v in ALIASES.items()}

FEE_RT = 2 * 0.62            # round-trip commission, shadow ruler
ENTRY_R = 0.500              # Arm C entry retracement
STOP_R = 0.668               # Arm C stop retracement
ATR_PERIOD = 14
ATR_BUFFER_MULT = 0.25       # stop buffer = 0.25 x ATR(14)
LEG_MIN_ATR_MULT = 1.0       # leg is live once range >= 1.0 x ATR
ENTRY_CUTOFF = dt.time(14, 45)
FLATTEN = dt.time(15, 45)
FENCE_LO = dt.time(8, 25)
FENCE_HI = dt.time(10, 35)
FENCE_ROOTS = ('MES', 'MNQ')
BAR_S = 900                  # 15-minute bars, clock-aligned


def root_of(symbol):
    """Root for a root name ('MNQ') or a continuous alias
    ('MNQ.c.0'); None when the symbol is not one of the four."""
    if symbol in ROOTS:
        return symbol
    return ALIAS_TO_ROOT.get(symbol)


def trade_date_of(ts):
    """CME trade date for an epoch-second bar time: the CT calendar
    date of (bar time + 7h) — shadow.py build_bars15's rule (17:00
    CT session start)."""
    return (dt.datetime.fromtimestamp(ts, CT)
            + dt.timedelta(hours=7)).date()


def _pend_key(p):
    if p is None:
        return None
    return (p['side'], p['entry'], p['stop'], p['target'],
            p['origin_idx'])


# ---------------------------------------------------------- aggregation --

class Aggregator15:
    """Clock-aligned 15-minute aggregation of one root's 1-minute
    bars, per CME trade date — the live counterpart of shadow.py's
    build_bars15 (bucket = ts // 900; o first / h max / l min /
    c last / ts = first 1-minute ts in the bucket).

    predictive_zones.py's aggregation covers MES/MNQ/MGC only; this
    one covers all four Arm C roots including MCL (the spec's named
    gap) and keys buckets by trade date as the shadow build does.

    Feed ascending 1-minute bars via on_bar1m; it returns a
    completed 15-minute bar dict {'ts','o','h','l','c','tdate'}
    when a bar from a new bucket arrives, else None. flush()
    completes the bucket in progress (end of input / day end).
    Out-of-order or duplicate minutes (ts inside an already-closed
    bucket) are ignored — the engine's poll substrate delivers
    ascending bars, as predictive_zones' Feed assumes.
    """

    def __init__(self, root):
        self.root = root
        self.cur = None        # bucket in progress (dict) or None

    def to_state(self):
        cur = None
        if self.cur is not None:
            cur = dict(self.cur)
            cur['tdate'] = cur['tdate'].isoformat()
            cur['key'] = [cur['key'][0].isoformat(), cur['key'][1]]
        return {'root': self.root, 'cur': cur}

    @classmethod
    def from_state(cls, state, root):
        a = cls(root)
        if state and state.get('cur') is not None:
            cur = dict(state['cur'])
            td = dt.date.fromisoformat(cur['tdate'])
            cur['tdate'] = td
            cur['key'] = (td, cur['key'][1])
            a.cur = cur
        return a

    def _emit(self):
        cur, self.cur = self.cur, None
        return {'ts': cur['ts'], 'o': cur['o'], 'h': cur['h'],
                'l': cur['l'], 'c': cur['c'], 'tdate': cur['tdate']}

    def on_bar1m(self, bar):
        ts = bar['ts']
        key = (trade_date_of(ts), ts // BAR_S)
        if self.cur is None:
            self.cur = {'key': key, 'ts': ts, 'o': bar['o'],
                        'h': bar['h'], 'l': bar['l'], 'c': bar['c'],
                        'tdate': key[0]}
            return None
        if key == self.cur['key']:
            cur = self.cur
            cur['h'] = max(cur['h'], bar['h'])
            cur['l'] = min(cur['l'], bar['l'])
            cur['c'] = bar['c']
            return None
        if ts < self.cur['ts']:
            return None        # late/duplicate minute: ignore
        done = self._emit()
        self.cur = {'key': key, 'ts': ts, 'o': bar['o'],
                    'h': bar['h'], 'l': bar['l'], 'c': bar['c'],
                    'tdate': key[0]}
        return done

    def flush(self):
        if self.cur is None:
            return None
        return self._emit()


# ------------------------------------------------------------- machine --

class RootMachine:
    """Incremental Arm C machine for one root: 15-minute bars of one
    trade date in (via on_bar15), modeled events out. A faithful
    step-for-step port of shadow.py's run_day in forward mode for
    arm 'C', with the fence reference's fence block when `fence` is
    on. State is a plain attribute set that round-trips through
    to_state / from_state (JSON-safe)."""

    def __init__(self, root, fence=True):
        tick, tickval = ROOTS[root]
        self.root = root
        self.tick = tick
        self.mult = tickval / tick
        self.fence = bool(fence)
        self.tdate = None
        self.closed_trades = []    # cumulative modeled closes (all days)
        self._reset_day(None)

    # -- day state ----------------------------------------------------

    def _reset_day(self, tdate):
        self.tdate = tdate
        self.bars = []             # day's 15-min bars, in order
        self.atrs = []             # causal Wilder ATR per bar index
        self._prev_c = None
        self._tr_seed_sum = 0.0    # sum of TRs for bars 1..14
        self._atr = None
        self.conf_h = []           # [(idx, price)] confirmed
        self.conf_l = []
        self.state = 0             # trend: 1 / -1 / 0
        self.leg = None
        self.consumed_leg = None
        self.pending = None
        self.pos = None
        self.exit_at_open = None
        self.day_done = False      # flatten bar seen: day is over
        # NOTE: closed_trades is NOT reset here — it is the book's
        # cumulative modeled ledger across trade dates.

    def to_state(self):
        return {
            'root': self.root, 'fence': self.fence,
            'tdate': self.tdate.isoformat() if self.tdate else None,
            'bars': self.bars, 'atrs': self.atrs,
            'prev_c': self._prev_c, 'tr_seed_sum': self._tr_seed_sum,
            'atr': self._atr,
            'conf_h': [list(x) for x in self.conf_h],
            'conf_l': [list(x) for x in self.conf_l],
            'state': self.state, 'leg': self.leg,
            'consumed_leg': self.consumed_leg,
            'pending': self.pending, 'pos': self.pos,
            'exit_at_open': self.exit_at_open,
            'day_done': self.day_done,
            'closed_trades': self.closed_trades,
        }

    @classmethod
    def from_state(cls, state, root, fence=True):
        m = cls(root, fence=fence)
        if not state:
            return m
        m.fence = bool(state.get('fence', fence))
        td = state.get('tdate')
        m.tdate = dt.date.fromisoformat(td) if td else None
        m.bars = state.get('bars') or []
        m.atrs = state.get('atrs') or []
        m._prev_c = state.get('prev_c')
        m._tr_seed_sum = state.get('tr_seed_sum') or 0.0
        m._atr = state.get('atr')
        m.conf_h = [tuple(x) for x in state.get('conf_h') or []]
        m.conf_l = [tuple(x) for x in state.get('conf_l') or []]
        m.state = state.get('state') or 0
        m.leg = state.get('leg')
        m.consumed_leg = state.get('consumed_leg')
        m.pending = state.get('pending')
        m.pos = state.get('pos')
        m.exit_at_open = state.get('exit_at_open')
        m.day_done = bool(state.get('day_done'))
        m.closed_trades = state.get('closed_trades') or []
        return m

    # -- helpers --------------------------------------------------------

    def _atr_at(self, bar):
        """Wilder ATR(14) at this bar's close, exactly shadow.py's
        atr_series: TRs from bar 1; seed = SMA of the first 14 TRs
        available at bar index 14; then (a*13 + TR_k)/14 where TR_k
        is THIS bar's true range. None before the seed bar."""
        k = len(self.bars) - 1     # index of `bar` (already appended)
        if k >= 1:
            pc = self._prev_c
            tr = max(bar['h'] - bar['l'], abs(bar['h'] - pc),
                     abs(bar['l'] - pc))
            if k <= ATR_PERIOD:
                self._tr_seed_sum += tr
            if k == ATR_PERIOD:
                self._atr = self._tr_seed_sum / ATR_PERIOD
            elif k > ATR_PERIOD:
                self._atr = (self._atr * (ATR_PERIOD - 1) + tr) \
                    / ATR_PERIOD
        self._prev_c = bar['c']
        return self._atr if k >= ATR_PERIOD else None

    def _swing_at(self, i):
        """(is_swing_high, is_swing_low) for bar i under house
        fractal semantics (n=2), evaluated when bar i+2 exists —
        identical predicates to shadow.py's fractal_swings."""
        bars = self.bars
        h, l = bars[i]['h'], bars[i]['l']
        is_h = all(h >= bars[j]['h'] for j in range(i - 2, i + 3)
                   if j != i) and \
            any(h > bars[j]['h'] for j in range(i - 2, i + 3)
                if j != i)
        is_l = all(l <= bars[j]['l'] for j in range(i - 2, i + 3)
                   if j != i) and \
            any(l < bars[j]['l'] for j in range(i - 2, i + 3)
                if j != i)
        return is_h, is_l

    def _close_trade(self, k, fill, reason, events):
        pos = self.pos
        gross = pos['side'] * (fill - pos['fill']) * self.mult
        net = gross - FEE_RT
        trade = dict(root=self.root, tdate=self.tdate.isoformat(),
                     side=pos['side'], entry_bar=pos['entry_bar'],
                     exit_bar=k, fill=pos['fill'], exit_fill=fill,
                     stop=pos['stop'], target=pos['target'],
                     reason=reason, net=net,
                     r=net / (pos['risk_pts'] * self.mult))
        self.closed_trades.append(trade)
        self.pos = None
        events.append(dict(type='close', **trade))
        return trade

    # -- the per-bar step (run_day's loop body, forward mode) ---------

    def on_bar15(self, bar):
        """Process one completed 15-minute bar {'ts','o','h','l','c',
        'tdate'}; returns the bar's events. Bars of a new trade date
        reset the machine first (an open position left by a day that
        ended without a flatten bar records no trade — run_day
        parity, choice 2 in the module docstring)."""
        events = []
        tdate = bar['tdate']
        if tdate != self.tdate:
            self._reset_day(tdate)
        if self.day_done:
            return events
        self.bars.append({'ts': bar['ts'], 'o': bar['o'],
                          'h': bar['h'], 'l': bar['l'], 'c': bar['c']})
        k = len(self.bars) - 1
        atr = self._atr_at(self.bars[-1])
        self.atrs.append(atr)
        O, H, L, C = bar['o'], bar['h'], bar['l'], bar['c']
        start = dt.datetime.fromtimestamp(bar['ts'], CT)
        cutoff_dt = dt.datetime.combine(tdate, ENTRY_CUTOFF, CT)
        flatten_dt = dt.datetime.combine(tdate, FLATTEN, CT)
        fence_lo = dt.datetime.combine(tdate, FENCE_LO, CT)
        fence_hi = dt.datetime.combine(tdate, FENCE_HI, CT)
        fenced = self.fence and self.root in FENCE_ROOTS
        pend_before = _pend_key(self.pending)
        filled = False
        void_reason = None

        # flatten bar: exit at open, cancel pending, day over
        if start >= flatten_dt:
            if self.pos is not None:
                self._close_trade(k, O - self.pos['side'] * self.tick,
                                  'flatten', events)
            self.pending = None
            self.day_done = True
            return events
        # FENCE: open position exits as a market flatten at the
        # first bar starting >= 08:25 CT (frozen flatten terms);
        # the day continues after the fence.
        if fenced and self.pos is not None and fence_lo <= start < fence_hi:
            self._close_trade(k, O - self.pos['side'] * self.tick,
                              'fence_flatten', events)
            self.pending = None
            self.exit_at_open = None
        # scheduled market exit (structure invalidation) at this open
        if self.pos is not None and self.exit_at_open is not None:
            self._close_trade(k, O - self.pos['side'] * self.tick,
                              self.exit_at_open, events)
            self.exit_at_open = None
        # bracket walk for an open position (bars strictly after entry)
        if self.pos is not None and k > self.pos['entry_bar']:
            pos = self.pos
            if pos['side'] > 0:
                if L <= pos['stop']:
                    base = O if O < pos['stop'] else pos['stop']
                    self._close_trade(k, base - self.tick, 'stop', events)
                elif H > pos['target']:
                    self._close_trade(k, pos['target'], 'target', events)
            else:
                if H >= pos['stop']:
                    base = O if O > pos['stop'] else pos['stop']
                    self._close_trade(k, base + self.tick, 'stop', events)
                elif L < pos['target']:
                    self._close_trade(k, pos['target'], 'target', events)
        # pending entry fill attempt (entries only before 14:45 CT;
        # pendings cannot fill inside the fence window)
        if self.pos is None and self.pending is not None \
                and start < cutoff_dt \
                and not (fenced and fence_lo <= start < fence_hi):
            p = self.pending
            s = p['side']
            if s > 0:
                if L <= p['stop']:
                    self.pending = None   # through the stop: no trade
                    void_reason = 'stop_through'
                elif L < p['entry']:
                    fill = p['entry'] if O > p['entry'] else O
                    self.pos = dict(
                        side=s, entry_bar=k, fill=fill, stop=p['stop'],
                        target=p['target'], origin=p['origin'],
                        risk_pts=fill - p['stop'])
                    self.consumed_leg = p['origin_idx']
                    self.pending = None
                    filled = True
                    events.append(dict(
                        type='fill', root=self.root,
                        tdate=tdate.isoformat(), side=s, entry_bar=k,
                        fill=fill, stop=p['stop'], target=p['target'],
                        origin=p['origin'], bar_ts=bar['ts']))
            else:
                if H >= p['stop']:
                    self.pending = None   # through the stop: no trade
                    void_reason = 'stop_through'
                elif H > p['entry']:
                    fill = p['entry'] if O < p['entry'] else O
                    self.pos = dict(
                        side=s, entry_bar=k, fill=fill, stop=p['stop'],
                        target=p['target'], origin=p['origin'],
                        risk_pts=p['stop'] - fill)
                    self.consumed_leg = p['origin_idx']
                    self.pending = None
                    filled = True
                    events.append(dict(
                        type='fill', root=self.root,
                        tdate=tdate.isoformat(), side=s, entry_bar=k,
                        fill=fill, stop=p['stop'], target=p['target'],
                        origin=p['origin'], bar_ts=bar['ts']))
        # close of bar k: invalidation check on an open position
        if self.pos is not None and k > self.pos['entry_bar']:
            if (self.pos['side'] > 0 and C < self.pos['origin']) or \
               (self.pos['side'] < 0 and C > self.pos['origin']):
                self.exit_at_open = 'invalidate'
        # close of bar k: swing confirmations -> trend state / leg.
        # The swing at i = k-2 confirms at this bar's close.
        i = k - 2
        if i >= 2:
            is_h, is_l = self._swing_at(i)
            if is_h or is_l:
                if is_h:
                    self.conf_h.append((i, self.bars[i]['h']))
                if is_l:
                    self.conf_l.append((i, self.bars[i]['l']))
                if len(self.conf_h) >= 2 and len(self.conf_l) >= 2:
                    h1, h2 = self.conf_h[-1][1], self.conf_h[-2][1]
                    l1, l2 = self.conf_l[-1][1], self.conf_l[-2][1]
                    new_state = 1 if (h1 > h2 and l1 > l2) else \
                        -1 if (h1 < h2 and l1 < l2) else 0
                else:
                    new_state = 0
                if new_state != self.state:
                    self.state = new_state
                    self.pending = None
                    self.leg = None
                if self.state != 0:
                    if self.state > 0:
                        oi, op = self.conf_l[-1]
                        ext = max(b['h'] for b in self.bars[oi:k + 1])
                    else:
                        oi, op = self.conf_h[-1]
                        ext = min(b['l'] for b in self.bars[oi:k + 1])
                    if self.leg is None \
                            or self.leg['origin_idx'] != oi \
                            or self.leg['side'] != self.state:
                        self.leg = dict(side=self.state, origin_idx=oi,
                                        origin=op, extreme=ext)
                        self.pending = None
        # running extreme update + (re)arm pending with live levels
        if self.leg is not None and self.state != 0 \
                and self.leg['side'] == self.state:
            leg = self.leg
            if leg['side'] > 0:
                leg['extreme'] = max(leg['extreme'], H)
            else:
                leg['extreme'] = min(leg['extreme'], L)
            rng = abs(leg['extreme'] - leg['origin'])
            if self.pos is None and atr is not None \
                    and rng >= LEG_MIN_ATR_MULT * atr \
                    and self.consumed_leg != leg['origin_idx']:
                buf = ATR_BUFFER_MULT * atr
                if leg['side'] > 0:
                    entry = leg['extreme'] - ENTRY_R * rng
                    stop = leg['extreme'] - STOP_R * rng - buf
                    self.pending = dict(
                        side=1, entry=entry, stop=stop,
                        target=leg['extreme'], origin=leg['origin'],
                        origin_idx=leg['origin_idx'])
                else:
                    entry = leg['extreme'] + ENTRY_R * rng
                    stop = leg['extreme'] + STOP_R * rng + buf
                    self.pending = dict(
                        side=-1, entry=entry, stop=stop,
                        target=leg['extreme'], origin=leg['origin'],
                        origin_idx=leg['origin_idx'])
            elif self.pos is not None \
                    or self.consumed_leg == leg['origin_idx']:
                self.pending = None
        # pending lifecycle events for the send layer (reporting /
        # order management only; they never feed back into state)
        pend_after = _pend_key(self.pending)
        if not filled:
            if pend_before is None and pend_after is not None:
                events.append(dict(
                    type='pending_armed', root=self.root,
                    tdate=tdate.isoformat(), bar=k, bar_ts=bar['ts'],
                    **self.pending))
            elif pend_before is not None and pend_after is None:
                events.append(dict(
                    type='pending_voided', root=self.root,
                    tdate=tdate.isoformat(), bar=k, bar_ts=bar['ts'],
                    reason=void_reason or 'superseded'))
            elif pend_before is not None and pend_after is not None \
                    and pend_before != pend_after:
                events.append(dict(
                    type='pending_changed', root=self.root,
                    tdate=tdate.isoformat(), bar=k, bar_ts=bar['ts'],
                    **self.pending))
        return events


# ---------------------------------------------------------------- book --

class HhllArmCBook:
    """The whole Arm C book: one Aggregator15 + RootMachine per
    root. This is the engine seam — feed 1-minute bars, get events.

    Config: fence_enabled (default True — the measured start scope).
    fence_enabled=False reproduces the recorded unfenced shadow
    (the parity gate's second configuration). There is deliberately
    NO guard/kill-switch/cap parameter: waived by Josh (spec
    addendum 2026-12-29 (2)). Modeled state is exposed via
    snapshot() for reporting only.
    """

    def __init__(self, fence_enabled=True):
        self.fence_enabled = bool(fence_enabled)
        self.aggs = {r: Aggregator15(r) for r in ROOTS}
        self.machines = {r: RootMachine(r, fence=self.fence_enabled)
                         for r in ROOTS}

    def to_state(self):
        return {'fence_enabled': self.fence_enabled,
                'roots': {r: {'agg': self.aggs[r].to_state(),
                              'machine': self.machines[r].to_state()}
                          for r in ROOTS}}

    @classmethod
    def from_state(cls, state):
        book = cls(fence_enabled=(state or {}).get('fence_enabled', True))
        for r, saved in ((state or {}).get('roots') or {}).items():
            if r not in ROOTS:
                continue
            book.aggs[r] = Aggregator15.from_state(saved.get('agg'), r)
            book.machines[r] = RootMachine.from_state(
                saved.get('machine'), r, fence=book.fence_enabled)
        return book

    def on_bar1m(self, symbol, bar):
        """Feed one 1-minute bar {'ts','o','h','l','c'} for a root
        or alias; returns events from any 15-minute bar it
        completes (usually [])."""
        root = root_of(symbol)
        if root is None:
            return []
        done = self.aggs[root].on_bar1m(bar)
        if done is None:
            return []
        return self.machines[root].on_bar15(done)

    def on_bars1m(self, symbol, bars):
        events = []
        for bar in bars:
            events.extend(self.on_bar1m(symbol, bar))
        return events

    def flush(self, symbol=None):
        """Complete any in-progress 15-minute bucket(s) (end of
        input); returns their events."""
        roots = [root_of(symbol)] if symbol else list(ROOTS)
        events = []
        for root in roots:
            if root is None:
                continue
            done = self.aggs[root].flush()
            if done is not None:
                events.extend(self.machines[root].on_bar15(done))
        return events

    def snapshot(self):
        """Modeled state for reporting (never gating): per root the
        live pending, the open modeled position, and the modeled
        close count / cumulative net."""
        out = {}
        for r, m in self.machines.items():
            out[r] = {
                'tdate': m.tdate.isoformat() if m.tdate else None,
                'pending': dict(m.pending) if m.pending else None,
                'position': dict(m.pos) if m.pos else None,
                'closed': len(m.closed_trades),
                'cum_net': round(sum(t['net']
                                     for t in m.closed_trades), 2),
            }
        return out

    def closed_trades(self):
        """All modeled closes so far, shadow trade shape, sorted by
        (tdate, root, entry_bar)."""
        out = []
        for m in self.machines.values():
            out.extend(m.closed_trades)
        return sorted(out, key=lambda t: (t['tdate'], t['root'],
                                          t['entry_bar']))


def stats(trades):
    """Aggregate block in shadow.py's stats() shape (reporting)."""
    n = len(trades)
    if n == 0:
        return dict(n=0, net_usd=0.0, net_r=0.0, exp_r=None, pf=None,
                    win_rate=None)
    nets = [t['net'] for t in trades]
    rs = [t['r'] for t in trades]
    gp = sum(x for x in nets if x > 0)
    gl = -sum(x for x in nets if x < 0)
    return dict(n=n, net_usd=round(sum(nets), 2),
                net_r=round(sum(rs), 3),
                exp_r=round(sum(rs) / n, 4),
                pf=round(gp / gl, 3) if gl > 0 else None,
                win_rate=round(sum(1 for x in nets if x > 0) / n, 3))
