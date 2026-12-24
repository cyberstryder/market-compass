"""Predictive Zones — Josh's own method as a forward SHADOW book.

Commissioned by Josh 2026-12-06 ("build what you think will help")
after he traded the Sunday-evening MES rejection manually for
+$109.30 net while every engine book sat silent. Registration:
files/predictive-zones-shadow-registration-2026-12-06.md (FROZEN
2026-12-06). TRACKING only — this module books shadow records and
queues display-copy TRACKING cards; it never places an order, never
touches TradersPost, and the send gate stays OFF.

OVERRIDE (2026-12-22, Josh): arm C2 ONLY is wired to TradersPost
live sends under files/predictive-zones-c2-live-send-override-
2026-12-22.md — 2 micros, $1,500 high-water kill switch, gated by
PREDICTIVE_ZONES_C2_SENDS_ENABLED (default OFF). The live-send
section at the end of this module is the only send path; with the
flag off it is inert and the shadow book above behaves byte-
identically to the pre-override build. Arms A and C send NOTHING,
ever. The shadow book and its verdict clock run unchanged.

The system is the Part 2 backtest's port, live: entries are Josh's
TradingView indicator "Zero-Lag Predictive Zones" Section 7, ported
exactly (PDH/PDL same-bar sweep-and-close-back-inside, daily-anchored
VWAP +/-2SD reject/bounce, golden-zone wick rejection), evaluated on
15-min bars aggregated from the engine's 1-min feed, over MES/MNQ/MGC
micros, in ALL sessions including overnight and Sunday Globex.
Section 4 FVG/OB zones are a confluence flag only, never a trigger.

Three exit arms score in parallel on identical entries (dual-ruler
style, none gated):

  - Arm A: VWAP-magnet target, hard stop, session-flatten backstop.
  - Arm C (HEADLINE): Josh's own management, frozen from his
    2026-12-06 Tradovate fills — hard stop placed with the entry, no
    take-profit order ever, ONE trail step: at 0.5R confirmed
    favorable excursion the stop moves once to entry + 0.5R and
    never moves again; the trail IS the exit.
  - Arm C2: the adaptive variant (ATR-scaled ratcheting trail) —
    scored for completeness; Part 2 found it loses to Arm C on all
    three symbols.

Part 2 prior evidence (2026-10-26 -> 2026-12-06, 15-min, achievable,
Arm C): MES n 194 -$4,693.42 PF 0.725; MNQ n 177 -$4,875.81 PF
0.856; MGC n 179 +$2,543.83 PF 1.151 (1-min sensitivity +$3,501.67
PF 1.267, both halves positive — the only such cell in the study).
No Part 2 cell cleared its limbs; this forward accrual is the
decision instrument anyway, per Josh's direct commission, and the
frozen verdict below binds its read: per arm at >= 40 scored AND
>= 8 weeks — net > 0, PF >= 1.20, both halves positive; early flag
at -$2,500 cumulative on any arm after 20 scored.

Amendment 2 (entry-fix gauntlet, 2026-12-06, folded in before the
first scan): the as-is families above are the CONTROL entry module.
One HYPOTHESIS family is added — MNQ session-level sweeps (V1:
SESSION_DEFS levels replacing PDH/PDL, close-back-inside), in its
own position slot, tagged `entry_module='hypothesis_v1'` in records
and cards, read separately in the scorecard's by_module block. V1's
gauntlet basis: 15-min +$3,939.34 PF 1.080 (fails: PF, H2 -$6,646);
1-min +$14,792.74 PF 1.434 both halves positive, n 724 — the study's
only limb-clearing cell, on the sensitivity timeframe, hence a
forward hypothesis only. No V1 for MES/MGC, no V2/V3 families, and
no day-type gate (the gauntlet's dominant separator — pooled ranging
PF 1.590 vs breakout PF 0.494 — is knowable only at the close).

Records live under `shadow:predictive-zones-`; the feed state (15m
aggregation, VWAP/ATR/zone machinery, open trade-set, post-exit
tracking) persists per symbol under `predictive_zones:feed:<alias>`
on the futures_shadow_common poll substrate (bar_window first,
bar-events backfill behind it), so a restart resumes mid-trade.
The scan runs as its own pre-ICT unit in its own transaction; a
fault here cannot touch the tick's other sections.
"""
import math
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .futures import futures_session
from .futures_shadow_common import book_stats, poll_bars
from .instruments import future_spec
from .live_combo_scorecard import combo_stats
from .market import day as _day, number
from .turtle_soup import BUFFER_MULT_DEFAULT, _sweep_ticks

CT = ZoneInfo("America/Chicago")

PREFIX = "shadow:predictive-zones-"
FEED_PREFIX = "predictive_zones:feed:"
STATUS_KEY = "predictive_zones:status"
SCANNED_KEY = "predictive_zones:scanned_at"
SCAN_THROTTLE = 30

SYMBOLS = ("MES.c.0", "MNQ.c.0", "MGC.v.0")
QTY = 2
BAR_S = 900  # 15-min trigger bars

# Frozen at registration (2026-12-06). Do not tune.
VERDICT_MIN_SCORED = 40
VERDICT_MIN_WEEKS = 8
VERDICT_MIN_PF = 1.20
EARLY_FLAG_NET = -2500.0
EARLY_FLAG_MIN_TRADES = 20
COOLDOWN_S = 900
GZ_LOOKBACK = 100
GZ_WICK_FRAC = 0.35
FVG_DISP_ATR_FRAC = 0.45
MAX_ZONES = 6
TRAIL_TRIGGER_R = 0.5   # Arm C: excursion that arms the one trail step
TRAIL_LOCK_R = 0.5      # Arm C: the step locks entry + 0.5R
C2_ACTIVATION_ATR = 1.0  # Arm C2: excursion (x ATR) that activates
C2_OFFSET_ATR_FRAC = 0.5  # Arm C2: trail offset = max(buffer, 0.5xATR)

STATUS_FRESH_S = 300


def _num(x):
    return number(x)


def _round2(x):
    return round(x, 2) if x is not None else None


# ------------------------------------------------------------ pure math --

def bucket_start(ts):
    """Clock-aligned 15-min bucket start (CT is a whole-hour offset,
    so epoch alignment == CT :00/:15/:30/:45 alignment)."""
    return ts - (ts % BAR_S)


def day_label(ts):
    """CME trading-day label (the futures_session day) for a bar ts."""
    return futures_session(ts)["day"]


def vwap_values(acc):
    """(vwap, u2, l2) from cumulative hlc3 accumulators, or
    (None, None, None) before any volume prints."""
    if not acc or not acc.get("vol"):
        return None, None, None
    m = acc["pv"] / acc["vol"]
    var = max(acc["p2v"] / acc["vol"] - m * m, 0.0)
    sd = math.sqrt(var)
    return m, m + 2.0 * sd, m - 2.0 * sd


def golden_zone(window):
    """Golden-zone state over the trailing window (ascending bars,
    current bar last), per Pine Sections 3 + 7.1. Returns
    (gz_top, gz_bot, is_up_swing) or None when the window is empty
    or the swing has no range."""
    if not window:
        return None
    hi = max(b["h"] for b in window)
    lo = min(b["l"] for b in window)
    if hi <= lo:
        return None
    age_hi = age_lo = None
    for k in range(len(window) - 1, -1, -1):
        if age_hi is None and window[k]["h"] == hi:
            age_hi = len(window) - 1 - k
        if age_lo is None and window[k]["l"] == lo:
            age_lo = len(window) - 1 - k
        if age_hi is not None and age_lo is not None:
            break
    # Pine offsets are bars-ago as negatives: is_up_swing =
    # (lo_bars < hi_bars) == the low is OLDER than the high.
    is_up = age_lo > age_hi
    rng = hi - lo

    def fib(r):
        return hi - rng * r if is_up else lo + rng * r

    gz1, gz2 = fib(0.618), fib(0.65)
    return max(gz1, gz2), min(gz1, gz2), is_up


def evaluate_bar(bar, pdh, pdl, vwap, u2, l2, gz, zones):
    """Section 7 trigger conditions for one completed 15-min bar.

    `zones` is the Section 4 snapshot (zones existing during the
    bar, after this bar's creations, before its fill check).
    Returns {'long': {...}, 'short': {...}} where each side carries
    'families' (trigger families that fired) and 'components' (the
    confluence components among sweep / vwap / opposing-zone touch).
    Pure: unit-tested on synthetic bars."""
    o, h, l, c = bar["o"], bar["h"], bar["l"], bar["c"]
    out = {"long": {"families": [], "components": set()},
           "short": {"families": [], "components": set()}}
    # 1. Liquidity sweep: beyond the prior FULL day's extreme and
    #    closed back inside, same bar (the script as written).
    if pdl is not None and l < pdl and c > pdl:
        out["long"]["families"].append("sweep")
        out["long"]["components"].add("sweep")
    if pdh is not None and h > pdh and c < pdh:
        out["short"]["families"].append("sweep")
        out["short"]["components"].add("sweep")
    # 2. VWAP +/-2SD wall reject / bounce.
    if l2 is not None and l <= l2 and c > l2 and c > o:
        out["long"]["families"].append("vwap_wall")
        out["long"]["components"].add("vwap")
    if u2 is not None and h >= u2 and c < u2 and c < o:
        out["short"]["families"].append("vwap_wall")
        out["short"]["components"].add("vwap")
    # 3. Golden-zone wick rejection (its own family; not a
    #    confluence component).
    if gz is not None:
        gz_top, gz_bot, is_up = gz
        rng = h - l
        if rng > 0:
            if is_up and gz_bot <= l <= gz_top and c > o \
                    and (min(o, c) - l) > GZ_WICK_FRAC * rng:
                out["long"]["families"].append("golden_zone")
            if not is_up and gz_bot <= h <= gz_top and c < o \
                    and (h - max(o, c)) > GZ_WICK_FRAC * rng:
                out["short"]["families"].append("golden_zone")
    # Confluence: opposing-zone touch on this bar.
    for z in zones or []:
        if z["top"] >= l and z["bottom"] <= h:
            if z["bull"]:
                out["long"]["components"].add("zone")
            else:
                out["short"]["components"].add("zone")
    return out


# --------------------------------------- hypothesis entry module (V1) --
# Amendment 2 (entry-fix gauntlet, 2026-12-06): V1 session-level sweeps
# for MNQ ONLY. Levels = high/low of the last COMPLETE window of each
# kind in session_liquidity SESSION_DEFS (CT): asia 18:00-01:00, london
# 01:00-07:00, ny_am 07:00-11:30, ny_pm 12:30-15:00, computed on the
# continuous 1-min tape; a window is complete once a bar starts at or
# after its end. Sweep = bar pushes beyond an active level and closes
# back inside; if several levels are crossed, the highest (short) /
# lowest (long) crossed is recorded. Deliberately a separate pure
# function from evaluate_bar so an entry amendment swaps one module.

V1_SYMBOL = 'MNQ.c.0'
V1_MODULE = 'hypothesis_v1'
CONTROL_MODULE = 'control'


def session_window(ts):
    """(kind, start_ts, end_ts) of the SESSION_DEFS window containing
    the 1-min bar starting at ts (America/Chicago), or None."""
    dt = datetime.fromtimestamp(ts, CT)
    mins = dt.hour * 60 + dt.minute
    base = dt.replace(hour=0, minute=0, second=0,
                      microsecond=0).timestamp()
    if mins >= 18 * 60:
        return ('asia', base + 18 * 3600, base + 25 * 3600)
    if mins < 60:
        return ('asia', base - 6 * 3600, base + 3600)
    if mins < 7 * 60:
        return ('london', base + 3600, base + 7 * 3600)
    if mins < 11 * 60 + 30:
        return ('ny_am', base + 7 * 3600, base + 11 * 3600 + 1800)
    if 12 * 60 + 30 <= mins < 15 * 60:
        return ('ny_pm', base + 12 * 3600 + 1800, base + 15 * 3600)
    return None


def evaluate_session_sweep(bar, levels):
    """V1 sweep check on a completed 15-min bar. `levels` maps session
    kind -> {'h','l'} of the last completed window of that kind.
    Returns {'long': (level, kind) | None, 'short': (level, kind) |
    None}."""
    out = {'long': None, 'short': None}
    if not levels:
        return out
    crossed_h = [(lv['h'], kind) for kind, lv in levels.items()
                 if lv and bar['h'] > lv['h'] and bar['c'] < lv['h']]
    if crossed_h:
        out['short'] = max(crossed_h)
    crossed_l = [(lv['l'], kind) for kind, lv in levels.items()
                 if lv and bar['l'] < lv['l'] and bar['c'] > lv['l']]
    if crossed_l:
        out['long'] = min(crossed_l)
    return out


# ---------------------------------------------------------------- feed --

def _blank_arm(**extra):
    arm = {"status": "open", "exit": None, "exited_at": None,
           "exit_reason": None, "pnl": None, "data_gap": False,
           "post_fav": 0.0, "post_adv": 0.0}
    arm.update(extra)
    return arm


class Feed:
    """Streaming per-symbol state machine: 1-min bars in, completed
    15-min bars evaluated for Section 7 triggers, open trade-sets
    walked on 1-min bars. State round-trips through to_state /
    from_state so the engine can persist it across restarts.
    process_bar returns change events: ('opened'|'arm_closed'|
    'closed'|'updated', record)."""

    def __init__(self, alias):
        spec = future_spec(alias)
        self.alias = alias
        self.root = spec["root"]
        self.tick = spec["tick"]
        self.mult = spec["multiplier"]
        self.fee = spec["fee"]
        self.last_ts = None
        self.armed_from = None
        self.bucket = None
        self.bars15 = []
        self.atrw = {"trs": [], "value": None, "prev_c": None}
        self.day = None
        self.prior_day = None
        self.vwap_acc = {"label": None, "pv": 0.0, "p2v": 0.0, "vol": 0.0}
        self.zones = []
        self.prev_components = {"long": [], "short": []}
        self.open_rec = None
        self.tracking = {}
        self.cooldown_until = 0.0
        self.last_close = None
        self.last_close_ts = None
        # V1 hypothesis module state (MNQ only): session-window
        # accumulation + its own position slot and cooldown, so the
        # hypothesis accrues independently of the control module.
        self.sess_cur = None
        self.sess_levels = {}
        self.v1_open_rec = None
        self.v1_cooldown_until = 0.0
        self.counts = {"candidates": 0, "opened": 0,
                       "suppressed_open": 0, "conflicts": 0,
                       "v1_candidates": 0, "v1_opened": 0,
                       "v1_suppressed_open": 0}

    # -- persistence ----------------------------------------------------

    def to_state(self):
        return {"alias": self.alias, "last_ts": self.last_ts,
                "armed_from": self.armed_from, "bucket": self.bucket,
                "bars15": self.bars15[-120:], "atrw": self.atrw,
                "day": self.day, "prior_day": self.prior_day,
                "vwap_acc": self.vwap_acc, "zones": self.zones,
                "prev_components": self.prev_components,
                "open_rec": self.open_rec, "tracking": self.tracking,
                "cooldown_until": self.cooldown_until,
                "last_close": self.last_close,
                "last_close_ts": self.last_close_ts,
                "sess_cur": self.sess_cur,
                "sess_levels": self.sess_levels,
                "v1_open_rec": self.v1_open_rec,
                "v1_cooldown_until": self.v1_cooldown_until,
                "counts": self.counts}

    @classmethod
    def from_state(cls, state, alias):
        f = cls(alias)
        if not state:
            return f
        f.last_ts = state.get("last_ts")
        f.armed_from = state.get("armed_from")
        f.bucket = state.get("bucket")
        f.bars15 = state.get("bars15") or []
        f.atrw = state.get("atrw") or {"trs": [], "value": None,
                                       "prev_c": None}
        f.day = state.get("day")
        f.prior_day = state.get("prior_day")
        f.vwap_acc = state.get("vwap_acc") or {
            "label": None, "pv": 0.0, "p2v": 0.0, "vol": 0.0}
        f.zones = state.get("zones") or []
        f.prev_components = state.get("prev_components") or {
            "long": [], "short": []}
        f.open_rec = state.get("open_rec")
        f.tracking = state.get("tracking") or {}
        f.cooldown_until = state.get("cooldown_until") or 0.0
        f.last_close = state.get("last_close")
        f.last_close_ts = state.get("last_close_ts")
        f.sess_cur = state.get("sess_cur")
        f.sess_levels = state.get("sess_levels") or {}
        f.v1_open_rec = state.get("v1_open_rec")
        f.v1_cooldown_until = state.get("v1_cooldown_until") or 0.0
        f.counts = state.get("counts") or {
            "candidates": 0, "opened": 0, "suppressed_open": 0,
            "conflicts": 0, "v1_candidates": 0, "v1_opened": 0,
            "v1_suppressed_open": 0}
        for k in ("v1_candidates", "v1_opened", "v1_suppressed_open"):
            f.counts.setdefault(k, 0)
        return f

    # -- 1-min intake -----------------------------------------------------

    def _accumulate_session(self, bar):
        """Track SESSION_DEFS windows on the 1-min tape (V1 levels):
        the last completed window of each kind stays in sess_levels."""
        w = session_window(bar["ts"])
        cur = self.sess_cur
        if w is None:
            if cur is not None and bar["ts"] >= cur["end"]:
                self._complete_session()
            return
        if cur is None or w[1] != cur["start"]:
            if cur is not None:
                self._complete_session()
            self.sess_cur = {"kind": w[0], "start": w[1], "end": w[2],
                             "h": bar["h"], "l": bar["l"]}
        else:
            cur["h"] = max(cur["h"], bar["h"])
            cur["l"] = min(cur["l"], bar["l"])

    def _complete_session(self):
        cur = self.sess_cur
        if cur is not None:
            self.sess_levels[cur["kind"]] = {
                "h": cur["h"], "l": cur["l"], "end": cur["end"]}
            self.sess_cur = None

    def process_bar(self, bar):
        events = []
        self._accumulate_session(bar)
        lab = day_label(bar["ts"])
        if self.day is None:
            self.day = {"label": lab, "h": bar["h"], "l": bar["l"]}
        elif lab != self.day["label"]:
            self.prior_day = self.day
            self.day = {"label": lab, "h": bar["h"], "l": bar["l"]}
        else:
            self.day["h"] = max(self.day["h"], bar["h"])
            self.day["l"] = min(self.day["l"], bar["l"])
        bs = bucket_start(bar["ts"])
        if self.bucket is None:
            self.bucket = {"ts": bs, "o": bar["o"], "h": bar["h"],
                           "l": bar["l"], "c": bar["c"],
                           "v": bar.get("v") or 0}
        elif bs != self.bucket["ts"]:
            for opened in self._finalize_15m(self.bucket):
                events.append(("opened", opened))
            self.bucket = {"ts": bs, "o": bar["o"], "h": bar["h"],
                           "l": bar["l"], "c": bar["c"],
                           "v": bar.get("v") or 0}
        else:
            b = self.bucket
            b["h"] = max(b["h"], bar["h"])
            b["l"] = min(b["l"], bar["l"])
            b["c"] = bar["c"]
            b["v"] += bar.get("v") or 0
        if self.open_rec is not None \
                and bar["ts"] >= self.open_rec["entry_time"]:
            events.extend(self._walk_open(bar))
        if self.v1_open_rec is not None \
                and bar["ts"] >= self.v1_open_rec["entry_time"]:
            events.extend(self._walk_open(bar, slot="v1"))
        for key in list(self.tracking):
            events.extend(self._walk_tracking(key, bar))
        self.last_close = bar["c"]
        self.last_close_ts = bar["ts"]
        self.last_ts = bar["ts"]
        return events

    # -- 15-min pipeline ----------------------------------------------------

    def _finalize_15m(self, b15):
        # VWAP accumulators over trigger-timeframe bars of the
        # anchor day (values at this bar include this bar).
        lab = day_label(b15["ts"])
        acc = self.vwap_acc
        if acc["label"] != lab:
            acc = self.vwap_acc = {"label": lab, "pv": 0.0,
                                   "p2v": 0.0, "vol": 0.0}
        x = (b15["h"] + b15["l"] + b15["c"]) / 3.0
        v = b15.get("v") or 0
        acc["pv"] += x * v
        acc["p2v"] += x * x * v
        acc["vol"] += v
        vwap, u2, l2 = vwap_values(acc)
        # Wilder ATR(14) on 15-min bars (SMA seed, then RMA).
        a = self.atrw
        if a["prev_c"] is None:
            tr = b15["h"] - b15["l"]
        else:
            tr = max(b15["h"] - b15["l"],
                     abs(b15["h"] - a["prev_c"]),
                     abs(b15["l"] - a["prev_c"]))
        if a["value"] is None:
            a["trs"].append(tr)
            if len(a["trs"]) >= 15:
                a["value"] = sum(a["trs"][1:15]) / 14.0
        else:
            a["value"] = (a["value"] * 13 + tr) / 14.0
        a["prev_c"] = b15["c"]
        atr_w = a["value"]
        # Section 4 zones: creation on this bar, snapshot, then the
        # fill check on this bar's close; cap 6, oldest dropped.
        if len(self.bars15) >= 2 and atr_w is not None:
            p2, p1 = self.bars15[-2], self.bars15[-1]
            if b15["l"] > p2["h"] \
                    and (p1["c"] - p1["o"]) > FVG_DISP_ATR_FRAC * atr_w:
                self.zones.append({"top": b15["l"], "bottom": p2["h"],
                                   "bull": True})
                if p2["c"] < p2["o"]:
                    self.zones.append({"top": p2["h"],
                                       "bottom": p2["l"], "bull": True})
            if b15["h"] < p2["l"] \
                    and (p1["o"] - p1["c"]) > FVG_DISP_ATR_FRAC * atr_w:
                self.zones.append({"top": p2["l"], "bottom": b15["h"],
                                   "bull": False})
                if p2["c"] > p2["o"]:
                    self.zones.append({"top": p2["h"],
                                       "bottom": p2["l"], "bull": False})
        snapshot = [dict(z) for z in self.zones]
        self.zones = [z for z in self.zones
                      if (b15["c"] >= z["bottom"] if z["bull"]
                          else b15["c"] <= z["top"])]
        while len(self.zones) > MAX_ZONES:
            self.zones.pop(0)
        self.bars15.append(b15)
        if len(self.bars15) > 120:
            self.bars15.pop(0)
        gz = golden_zone(self.bars15[-GZ_LOOKBACK:])
        pdh = self.prior_day["h"] if self.prior_day else None
        pdl = self.prior_day["l"] if self.prior_day else None
        ev = evaluate_bar(b15, pdh, pdl, vwap, u2, l2, gz, snapshot)
        for side in ("long", "short"):
            ev[side]["all_components"] = sorted(
                ev[side]["components"]
                | set(self.prev_components.get(side) or []))
        self.prev_components = {
            side: sorted(ev[side]["components"])
            for side in ("long", "short")}
        entry_time = b15["ts"] + BAR_S
        # Forward-only: bars closing at/before the arming stamp are
        # warm-up, never trades.
        if entry_time <= (self.armed_from or 0):
            return []
        sess = futures_session(entry_time, self.alias)
        if not sess["is_open"] or entry_time >= sess["flatten_at"]:
            return []
        opened = []
        rec = self._control_candidate(b15, ev, entry_time, sess,
                                      vwap, atr_w)
        if rec is not None:
            opened.append(rec)
        if self.alias == V1_SYMBOL:
            rec = self._v1_candidate(b15, ev, entry_time, sess,
                                     vwap, atr_w)
            if rec is not None:
                opened.append(rec)
        return opened

    def _control_candidate(self, b15, ev, entry_time, sess, vwap, atr_w):
        """The as-is Section 7 families (the CONTROL entry module)."""
        long_fams = ev["long"]["families"]
        short_fams = ev["short"]["families"]
        if long_fams and short_fams:
            self.counts["conflicts"] += 1
            return None
        if not long_fams and not short_fams:
            return None
        direction = "long" if long_fams else "short"
        families = long_fams if long_fams else short_fams
        self.counts["candidates"] += 1
        if self.open_rec is not None or entry_time < self.cooldown_until:
            self.counts["suppressed_open"] += 1
            return None
        return self._open_record(b15, ev[direction], direction, families,
                                 entry_time, sess, vwap, atr_w)

    def _v1_candidate(self, b15, ev, entry_time, sess, vwap, atr_w):
        """The HYPOTHESIS entry module: MNQ session-level sweeps
        (V1), in its own position slot, tagged in the record."""
        v1 = evaluate_session_sweep(b15, self.sess_levels)
        if v1["long"] is not None and v1["short"] is not None:
            self.counts["conflicts"] += 1
            return None
        direction = None
        if v1["long"] is not None:
            direction = "long"
        elif v1["short"] is not None:
            direction = "short"
        if direction is None:
            return None
        level, kind = v1[direction]
        self.counts["v1_candidates"] += 1
        if self.v1_open_rec is not None \
                or entry_time < self.v1_cooldown_until:
            self.counts["v1_suppressed_open"] += 1
            return None
        comps = {"sweep"}
        if "zone" in ev[direction]["all_components"]:
            comps.add("zone")
        side_ev = {"all_components": sorted(comps)}
        return self._open_record(
            b15, side_ev, direction, ["session_sweep"], entry_time,
            sess, vwap, atr_w, entry_module=V1_MODULE,
            swept={"level": level, "kind": kind}, slot="v1")

    def _open_record(self, b15, side_ev, direction, families,
                     entry_time, sess, vwap, atr_w,
                     entry_module=CONTROL_MODULE, swept=None,
                     slot="control"):
        s = 1 if direction == "long" else -1
        entry = b15["c"]
        buffer = BUFFER_MULT_DEFAULT * _sweep_ticks(
            self.bars15[-40:], self.tick)
        stop = b15["l"] - buffer if s > 0 else b15["h"] + buffer
        risk = abs(entry - stop)
        if risk <= 0:
            return None
        key = "%s%s-%s-%d%s" % (
            PREFIX, sess["day"], self.alias, b15["ts"],
            "-v1" if slot == "v1" else "")
        arm_a = _blank_arm(target=_round2(vwap))
        if vwap is None or s * (vwap - entry) <= 0:
            arm_a["status"] = "excluded"
            arm_a["exclude_reason"] = "vwap target not beyond entry"
        arm_c = _blank_arm(stop=stop, trailed=False, excursion=0.0,
                           pending_stop=None, touched_a_target=False,
                           touched_orig_stop=False)
        if atr_w:
            offset = max(buffer, C2_OFFSET_ATR_FRAC * atr_w)
            arm_c2 = _blank_arm(
                stop=stop, activated=False, extreme=entry,
                excursion=0.0, pending_stop=None,
                atr_entry=atr_w, offset=offset,
                activation=C2_ACTIVATION_ATR * atr_w)
        else:
            arm_c2 = _blank_arm(stop=stop, activated=False, extreme=entry,
                                excursion=0.0, pending_stop=None,
                                atr_entry=None, offset=buffer,
                                activation=None)
            arm_c2["status"] = "excluded"
            arm_c2["exclude_reason"] = "no ATR at entry"
        rec = {
            "id": key, "kind": "predictive_zones_shadow",
            "symbol": self.alias, "root": self.root,
            "direction": direction, "side": direction,
            "qty": QTY, "multiplier": self.mult, "fee": self.fee,
            "entry_module": entry_module,
            "swept_level": swept["level"] if swept else None,
            "swept_kind": swept["kind"] if swept else None,
            "families": families,
            "gz_coincident": "golden_zone" in families,
            "components": side_ev["all_components"],
            "confluence": len(side_ev["all_components"]),
            "trigger_bar_ts": b15["ts"], "entry_time": entry_time,
            "entered_at": entry_time,
            "entry": entry, "stop_initial": stop,
            "buffer": _round2(buffer), "risk": _round2(risk),
            "vwap_at_entry": _round2(vwap), "atr_w": atr_w,
            "pdh": self.prior_day["h"] if self.prior_day else None,
            "pdl": self.prior_day["l"] if self.prior_day else None,
            "flatten_at": sess["flatten_at"],
            "session_date": sess["day"],
            "status": "open", "closed_at": None,
            "arms": {"A": arm_a, "C": arm_c, "C2": arm_c2},
            "discord": {"status": "not_posted"},
            "created_at": entry_time,
        }
        if slot == "v1":
            self.v1_open_rec = rec
            self.counts["v1_opened"] += 1
        else:
            self.open_rec = rec
            self.counts["opened"] += 1
        return rec

    # -- 1-min walk ---------------------------------------------------------

    def _pnl(self, rec, px):
        s = 1 if rec["direction"] == "long" else -1
        return round((px - rec["entry"]) * s * rec["multiplier"] * QTY
                     - 2 * rec["fee"] * QTY, 2)

    def _exit_arm(self, rec, name, px, ts, reason, data_gap=False):
        arm = rec["arms"][name]
        arm["status"] = "closed"
        arm["exit"] = px
        arm["exited_at"] = ts
        arm["exit_reason"] = reason
        arm["data_gap"] = bool(data_gap)
        arm["pnl"] = self._pnl(rec, px)

    def _close_record(self, rec, ts):
        rec["status"] = "closed"
        rec["closed_at"] = ts
        last_exit = max(
            (a["exited_at"] or 0) for a in rec["arms"].values())
        if rec.get("entry_module") == V1_MODULE:
            self.v1_cooldown_until = max(self.v1_cooldown_until,
                                         last_exit + COOLDOWN_S)
        else:
            self.cooldown_until = max(self.cooldown_until,
                                      last_exit + COOLDOWN_S)
        self.tracking[rec["id"]] = rec
        if self.open_rec is rec:
            self.open_rec = None
        if self.v1_open_rec is rec:
            self.v1_open_rec = None

    def _track_post(self, rec, bar):
        s = 1 if rec["direction"] == "long" else -1
        tgt = rec["arms"]["A"].get("target")
        for name, arm in rec["arms"].items():
            if arm["status"] != "closed" or arm["exit"] is None:
                continue
            ex = arm["exit"]
            fav = (bar["h"] - ex) if s > 0 else (ex - bar["l"])
            adv = (ex - bar["l"]) if s > 0 else (bar["h"] - ex)
            if fav > arm["post_fav"]:
                arm["post_fav"] = fav
            if adv > arm["post_adv"]:
                arm["post_adv"] = adv
            if name == "C":
                if tgt is not None and (
                        (bar["h"] >= tgt) if s > 0
                        else (bar["l"] <= tgt)):
                    arm["touched_a_target"] = True
                if (bar["l"] <= rec["stop_initial"]) if s > 0 \
                        else (bar["h"] >= rec["stop_initial"]):
                    arm["touched_orig_stop"] = True

    def _walk_open(self, bar, slot="control"):
        rec = self.open_rec if slot == "control" else self.v1_open_rec
        events = []
        s = 1 if rec["direction"] == "long" else -1
        entry = rec["entry"]
        flat = rec["flatten_at"]
        if bar["ts"] >= flat:
            for name in ("A", "C", "C2"):
                arm = rec["arms"][name]
                if arm["status"] != "open":
                    continue
                if self.last_close is None:
                    px, gap = bar["o"], True
                else:
                    px = self.last_close
                    gap = (flat - (self.last_close_ts or 0)) > 900
                self._exit_arm(rec, name, px, bar["ts"],
                               "session_flatten", gap)
                events.append(("arm_closed", rec))
            self._close_record(rec, bar["ts"])
            events.append(("closed", rec))
            return events
        # Trail moves computed from earlier bars take effect now.
        for name in ("C", "C2"):
            arm = rec["arms"][name]
            if arm["status"] == "open" \
                    and arm.get("pending_stop") is not None:
                arm["stop"] = arm["pending_stop"]
                arm["pending_stop"] = None
        # Exit checks (stop wins intrabar, the book's convention).
        for name in ("A", "C", "C2"):
            arm = rec["arms"][name]
            if arm["status"] != "open":
                continue
            if name == "A":
                stop = rec["stop_initial"]
                tgt = arm["target"]
                stop_hit = (bar["l"] <= stop) if s > 0 \
                    else (bar["h"] >= stop)
                tgt_hit = tgt is not None and (
                    (bar["h"] >= tgt) if s > 0 else (bar["l"] <= tgt))
                if stop_hit:
                    self._exit_arm(rec, name, stop, bar["ts"], "stop")
                    events.append(("arm_closed", rec))
                elif tgt_hit:
                    self._exit_arm(rec, name, tgt, bar["ts"], "target")
                    events.append(("arm_closed", rec))
            else:
                stop = arm["stop"]
                hit = (bar["l"] <= stop) if s > 0 \
                    else (bar["h"] >= stop)
                if hit:
                    reason = ("trail_stop"
                              if (arm.get("trailed")
                                  or arm.get("activated")) else "stop")
                    self._exit_arm(rec, name, stop, bar["ts"], reason)
                    events.append(("arm_closed", rec))
        # Excursion / trail updates from this bar (effective the
        # NEXT bar — stops never move on the bar that created them).
        arm = rec["arms"]["C"]
        if arm["status"] == "open":
            exc = (bar["h"] - entry) if s > 0 else (entry - bar["l"])
            arm["excursion"] = max(arm["excursion"], exc)
            if not arm["trailed"] \
                    and arm["excursion"] >= TRAIL_TRIGGER_R * rec["risk"]:
                arm["pending_stop"] = entry + s * TRAIL_LOCK_R * rec["risk"]
                arm["trailed"] = True
        arm = rec["arms"]["C2"]
        if arm["status"] == "open":
            if s > 0:
                arm["extreme"] = max(arm["extreme"], bar["h"])
            else:
                arm["extreme"] = min(arm["extreme"], bar["l"])
            arm["excursion"] = s * (arm["extreme"] - entry)
            if not arm["activated"] and arm["activation"] is not None \
                    and arm["excursion"] >= arm["activation"]:
                arm["activated"] = True
            if arm["activated"]:
                cand = arm["extreme"] - s * arm["offset"]
                better = (max(arm["stop"], cand) if s > 0
                          else min(arm["stop"], cand))
                if better != arm["stop"]:
                    arm["pending_stop"] = better
        # Post-exit accounting for arms already out.
        self._track_post(rec, bar)
        if all(a["status"] != "open" for a in rec["arms"].values()):
            self._close_record(rec, bar["ts"])
            events.append(("closed", rec))
        return events

    def _walk_tracking(self, key, bar):
        rec = self.tracking.get(key)
        if rec is None:
            return []
        if bar["ts"] >= rec["flatten_at"]:
            del self.tracking[key]
            return [("updated", rec)]
        self._track_post(rec, bar)
        return [("updated", rec)]


# -------------------------------------------------------------- cards --

def _queue_card(db, c, cfg, rec, phase, now):
    """Queue ONE display-copy TRACKING card for a trade-set on the
    ICT futures channel (the ict_push outbox + webhook — the same
    channel the ICT futures book uses). Display copy only: any
    failure is caught and recorded on the record; a failed or
    rejected post never blocks, delays, or alters the record.
    Returns the record's discord block for this phase."""
    if not bool(getattr(cfg, "ict_push_enabled", False)):
        return {"status": "not_posted", "phase": phase,
                "reason": "ict push disabled", "at": now}
    payload = {
        "type": "predictive_zones", "phase": phase,
        "record_id": rec["id"], "symbol": rec["symbol"],
        "root": rec["root"], "direction": rec["direction"],
        "entry_module": rec.get("entry_module") or CONTROL_MODULE,
        "swept_level": rec.get("swept_level"),
        "swept_kind": rec.get("swept_kind"),
        "families": rec["families"], "confluence": rec["confluence"],
        "components": rec["components"],
        "entry": rec["entry"], "stop": rec["stop_initial"],
        "target_a": rec["arms"]["A"].get("target"),
        "entry_time": rec["entry_time"],
        "flatten_at": rec["flatten_at"],
        "at": now,
    }
    if phase == "close":
        payload["arms"] = {
            name: {"pnl": arm.get("pnl"),
                   "exit_reason": arm.get("exit_reason"),
                   "exit": arm.get("exit"),
                   "status": arm.get("status")}
            for name, arm in rec["arms"].items()}
        payload["post_fav_c"] = rec["arms"]["C"].get("post_fav")
    from .store import identity, ict_push_outbox, push_outbox
    row_id = identity("pz-push-v1", rec["id"], phase, int(now))
    try:
        if getattr(cfg, "push_outbox_unified", False):
            c.execute(db.insert(push_outbox).values(
                id=row_id, channel="ict", status="pending",
                created=now, payload=payload, delivery={"attempts": 0})
                .on_conflict_do_nothing(index_elements=["id"]))
        else:
            c.execute(db.insert(ict_push_outbox).values(
                id=row_id, status="pending", created=now,
                payload=payload, delivery={"attempts": 0})
                .on_conflict_do_nothing(index_elements=["id"]))
        return {"status": "queued", "phase": phase,
                "row_id": row_id, "at": now}
    except Exception as e:  # never block or alter the record
        return {"status": "queue_failed", "phase": phase,
                "reason": type(e).__name__, "at": now}


def _reconcile_card(db, c, cfg, rec, block_name):
    """Fold the ict outbox row's delivery state back onto the
    record's discord block (queued -> delivered / failed). Returns
    True when the block changed."""
    d = rec.get(block_name)
    if not isinstance(d, dict) or d.get("status") != "queued":
        return False
    from sqlalchemy import select

    from .store import ict_push_outbox, push_outbox
    table = (push_outbox if getattr(cfg, "push_outbox_unified", False)
             else ict_push_outbox)
    try:
        row = c.execute(select(table).where(
            table.c.id == d.get("row_id"))).mappings().first()
    except Exception:
        return False
    if not row:
        return False
    if row["status"] == "delivered":
        d["status"] = "delivered"
        return True
    if row["status"] == "failed":
        d["status"] = "failed"
        return True
    return False


def format_card(payload):
    """Discord-safe TRACKING card for the Predictive Zones book
    (rendered by the ict_push drainer for payload type
    'predictive_zones')."""
    when = datetime.fromtimestamp(
        payload.get("entry_time") or payload.get("at") or 0,
        CT).strftime("%a %H:%M CT")
    fams = " + ".join(f.replace("_", " ")
                      for f in payload.get("families") or [])
    side = (payload.get("direction") or "?").upper()
    v1 = payload.get("entry_module") == V1_MODULE
    tag = " · HYPOTHESIS V1" if v1 else ""
    if payload.get("phase") == "close":
        bits = []
        for name in ("C", "A", "C2"):
            arm = (payload.get("arms") or {}).get(name) or {}
            if arm.get("status") == "excluded":
                bits.append("Arm %s excluded" % name)
            elif arm.get("pnl") is not None:
                pnl = arm["pnl"]
                bits.append("Arm %s %s$%s (%s)" % (
                    name, "+" if pnl >= 0 else "-",
                    "%.2f" % abs(pnl),
                    (arm.get("exit_reason") or "").replace("_", " ")))
            else:
                bits.append("Arm %s —" % name)
        lines = [
            "📊 **TRACKING — Predictive Zones CLOSE%s** %s %s · %s"
            % (tag, side, payload.get("root", ""), fams),
            " · ".join(bits),
            "Entry `%s` · %s · measurement only — no order was "
            "placed or sent anywhere"
            % (_fmt(payload.get("entry")), when),
        ]
    else:
        tgt = payload.get("target_a")
        lines = [
            "📊 **TRACKING — Predictive Zones%s** %s %s · %s "
            "(confluence %s)"
            % (tag, side, payload.get("root", ""), fams,
               payload.get("confluence")),
            "Entry `%s` · Stop `%s`%s"
            % (_fmt(payload.get("entry")), _fmt(payload.get("stop")),
               " · Arm A target `%s`" % _fmt(tgt) if tgt else
               " · Arm A excluded"),
        ]
        if v1:
            lines.append(
                "Session-level sweep: %s level `%s` (hypothesis "
                "family — gauntlet basis in the registration)"
                % (payload.get("swept_kind") or "session",
                   _fmt(payload.get("swept_level"))))
        lines += [
            "Headline arm: C — Josh's management (one 0.5R trail "
            "step, no target order)",
            "%s · measurement only — no order was placed or sent "
            "anywhere" % when,
        ]
    return {"content": "\n".join(lines)[:1900],
            "username": "ICT Signals",
            "allowed_mentions": {"parse": []}}


def _fmt(v):
    if v is None:
        return "—"
    try:
        return "%.2f" % float(v)
    except (TypeError, ValueError):
        return "—"


# ----------------------------------------------------------- scorecard --

def _arm_stats(pairs):
    """combo_stats + expectancy over (record, arm) scored pairs."""
    stats = combo_stats([{"pnl": arm["pnl"]} for _, arm in pairs])
    stats["expectancy"] = (round(stats["net"] / stats["trades"], 2)
                           if stats["trades"] else None)
    return stats


def _halves(pairs):
    ordered = sorted(pairs, key=lambda p: p[1].get("exited_at") or 0)
    half = len(ordered) // 2
    return {"first": _arm_stats(ordered[:half]),
            "second": _arm_stats(ordered[half:])}


def _arm_block(scored_map, weeks):
    """Per-arm stats + verdict progress + early flags for one
    population of scored (record, arm) pairs."""
    arms_out = {}
    verdict = {}
    early_flag = {}
    for name in ("A", "C", "C2"):
        stats = _arm_stats(scored_map[name])
        halves = _halves(scored_map[name])
        arms_out[name] = {**stats, "halves": halves}
        halves_met = (halves["first"]["net"] > 0
                      and halves["second"]["net"] > 0)
        ready = (stats["trades"] >= VERDICT_MIN_SCORED
                 and len(weeks) >= VERDICT_MIN_WEEKS)
        verdict[name] = {
            "scored": stats["trades"],
            "scored_needed": max(0, VERDICT_MIN_SCORED
                                 - stats["trades"]),
            "weeks": len(weeks),
            "weeks_needed": max(0, VERDICT_MIN_WEEKS - len(weeks)),
            "pf_met": (stats["pf"] is not None
                       and stats["pf"] >= VERDICT_MIN_PF),
            "halves_met": halves_met,
            "ready": ready,
            "passed": bool(ready and stats["net"] > 0
                           and stats["pf"] is not None
                           and stats["pf"] >= VERDICT_MIN_PF
                           and halves_met),
        }
        early_flag[name] = {
            "tripped": (stats["trades"] >= EARLY_FLAG_MIN_TRADES
                        and stats["net"] <= EARLY_FLAG_NET),
            "net": stats["net"], "net_floor": EARLY_FLAG_NET,
            "min_trades": EARLY_FLAG_MIN_TRADES}
    return arms_out, verdict, early_flag


def scorecard(db, c, cfg=None):
    """Running read for this book alone: per-arm stats on identical
    entries (Arm C is the headline), the confluence subset, the
    early-quit accounting, verdict progress against the frozen bar,
    and the early flags. Scored = closed, non-data_gap arms;
    data_gap arms never enter PF (house rule)."""
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    totals = {"records": 0, "open": 0, "closed": 0, "data_gap_arms": 0}
    scored = {"A": [], "C": [], "C2": []}
    conf_scored = {"A": [], "C": [], "C2": []}
    mod_scored = {CONTROL_MODULE: {"A": [], "C": [], "C2": []},
                  V1_MODULE: {"A": [], "C": [], "C2": []}}
    mod_weeks = {CONTROL_MODULE: set(), V1_MODULE: set()}
    recent = []
    discord = {"delivered": 0, "failed": 0, "queued": 0,
               "not_posted": 0, "other": 0}
    quit_rows = []
    both_ac = []
    weeks = set()
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        totals["records"] += 1
        if rec.get("status") == "open":
            totals["open"] += 1
        elif rec.get("status") == "closed":
            totals["closed"] += 1
        for block in ("discord", "discord_close"):
            dstat = (rec.get(block) or {}).get("status")
            if dstat == "delivered":
                discord["delivered"] += 1
            elif dstat in ("failed", "queue_failed"):
                discord["failed"] += 1
            elif dstat in ("queued", "pending", "sending"):
                discord["queued"] += 1
            elif dstat == "not_posted":
                discord["not_posted"] += 1
            elif dstat:
                discord["other"] += 1
        module = rec.get("entry_module") or CONTROL_MODULE
        if module not in mod_scored:
            module = CONTROL_MODULE
        arms = rec.get("arms") or {}
        for name in ("A", "C", "C2"):
            arm = arms.get(name) or {}
            if arm.get("data_gap"):
                totals["data_gap_arms"] += 1
            if arm.get("status") == "closed" \
                    and not arm.get("data_gap") \
                    and _num(arm.get("pnl")) is not None:
                scored[name].append((rec, arm))
                mod_scored[module][name].append((rec, arm))
                if (rec.get("confluence") or 0) >= 2:
                    conf_scored[name].append((rec, arm))
        arm_c = arms.get("C") or {}
        if arm_c.get("status") == "closed" \
                and not arm_c.get("data_gap") \
                and _num(arm_c.get("pnl")) is not None:
            quit_rows.append((rec, arm_c))
            arm_a = arms.get("A") or {}
            if arm_a.get("status") == "closed" \
                    and not arm_a.get("data_gap") \
                    and _num(arm_a.get("pnl")) is not None:
                both_ac.append((arm_a["pnl"], arm_c["pnl"]))
        d = rec.get("session_date")
        if d and rec.get("status") == "closed":
            try:
                iso = datetime.fromisoformat(d).isocalendar()
                weeks.add((iso[0], iso[1]))
                mod_weeks[module].add((iso[0], iso[1]))
            except ValueError:
                pass
        recent.append(rec)
    arms_out, verdict, early_flag = _arm_block(scored, weeks)
    by_module = {}
    for module in (CONTROL_MODULE, V1_MODULE):
        m_arms, m_verdict, m_flag = _arm_block(
            mod_scored[module], mod_weeks[module])
        by_module[module] = {"arms": m_arms, "verdict": m_verdict,
                             "early_flag": m_flag}
    n_quit = len(quit_rows)
    left_pts = sum(a["post_fav"] for _, a in quit_rows)
    adv_pts = sum(a["post_adv"] for _, a in quit_rows)
    left_usd = sum(a["post_fav"] * r["multiplier"] * QTY
                   for r, a in quit_rows)
    early_quit = {
        "trades": n_quit,
        "touched_orig_stop_pct": (
            round(100.0 * sum(1 for _, a in quit_rows
                              if a.get("touched_orig_stop")) / n_quit, 1)
            if n_quit else None),
        "touched_a_target_pct": (
            round(100.0 * sum(1 for _, a in quit_rows
                              if a.get("touched_a_target")) / n_quit, 1)
            if n_quit else None),
        "points_left_on_table": _round2(left_pts),
        "dollars_left_on_table": _round2(left_usd),
        "points_adverse_after_exit": _round2(adv_pts),
        "c_minus_a_net_identical_entries": (
            _round2(sum(cp - ap for ap, cp in both_ac))
            if both_ac else None),
        "identical_entry_pairs": len(both_ac),
    }
    recent.sort(key=lambda r: r.get("entry_time") or 0, reverse=True)
    return {
        "totals": totals,
        "arms": arms_out,
        "headline_arm": "C",
        "by_module": by_module,
        "confluence": {name: _arm_stats(conf_scored[name])
                       for name in ("A", "C", "C2")},
        "early_quit": early_quit,
        "discord_delivery": discord,
        "weeks_scored": len(weeks),
        "verdict": {
            "bar": {"min_scored": VERDICT_MIN_SCORED,
                    "min_weeks": VERDICT_MIN_WEEKS,
                    "min_pf": VERDICT_MIN_PF},
            "per_arm": verdict},
        "early_flag": early_flag,
        "recent": [{
            "symbol": r.get("symbol"),
            "direction": r.get("direction"),
            "entry_module": r.get("entry_module"),
            "families": r.get("families"),
            "confluence": r.get("confluence"),
            "entry": r.get("entry"),
            "entry_time": r.get("entry_time"),
            "arm_c_pnl": ((r.get("arms") or {}).get("C") or {}).get("pnl"),
            "status": r.get("status"),
            "discord": (r.get("discord") or {}).get("status"),
        } for r in recent[:8]],
        "note": ("Measurement only — shadow records, TRACKING cards. "
                 "data_gap arms are excluded from PF (house rule). "
                 "Verdict per arm at >= 40 scored AND >= 8 weeks: "
                 "net > 0, PF >= 1.20, both halves positive. Arm C "
                 "(Josh's management) is the headline arm."),
    }


def _export_ts(rec):
    """Paging timestamp for one record: its close timestamp when the
    record is closed, else its entry timestamp (open records have no
    close to sort by)."""
    ts = rec.get("closed_at")
    if ts is None:
        ts = rec.get("entry_time")
    return ts or 0


def export_records(db, c, arm=None, family=None, symbol=None,
                   since=None, until=None, after_ts=None, after_id=None,
                   limit=100):
    """(ts, id)-cursor-paged RAW record reads for the admin
    predictive-zones-export endpoint (2026-12-14, Josh: 'Build the
    export and list the trades'). Until this endpoint, NO HTTP surface
    at any auth level served this book's rows: the records are state
    rows under PREFIX (not events), /api/state's snapshots exclude the
    prefix, and /api/simple serves only scorecard() aggregates — so
    the book's figures could never be recounted from its own records
    and its January verdict would have been unrecountable. Rows are
    returned exactly as stored (every field, unaggregated); the
    scorecard's scored rule (arm closed, non-data_gap, numeric pnl)
    is the CALLER's to apply — a reconciliation test pins that the
    exported rows sum to scorecard()'s per-arm totals. Record ids are
    date+symbol+bar-ts keys (not monotonic), so the cursor is the
    (ts, id) pair in ascending order: page by feeding back
    next_after_ts / next_after_id until both come back null. `ts` is
    the record's close timestamp (entry timestamp while still open);
    since/until window on that close timestamp, so open records fall
    outside any since/until window. family accepts 'control' or 'v1'
    (records store entry_module 'control' / 'hypothesis_v1'; a
    missing entry_module reads as control, as in scorecard()).
    Read-only: the recording path is untouched."""
    module = None
    if family is not None:
        module = V1_MODULE if family in ("v1", V1_MODULE) else CONTROL_MODULE
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    rows = []
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        if arm is not None:
            a = (rec.get("arms") or {}).get(arm) or {}
            if a.get("status") != "closed":
                continue
        if module is not None:
            m = rec.get("entry_module") or CONTROL_MODULE
            if m not in (CONTROL_MODULE, V1_MODULE):
                m = CONTROL_MODULE
            if m != module:
                continue
        if symbol is not None and rec.get("symbol") != symbol:
            continue
        if since is not None or until is not None:
            closed_at = rec.get("closed_at")
            if closed_at is None:
                continue
            if since is not None and closed_at < since:
                continue
            if until is not None and closed_at > until:
                continue
        rows.append((_export_ts(rec), rec.get("id") or key, rec))
    rows.sort(key=lambda t: (t[0], t[1]))
    if after_ts is not None:
        if after_id is not None:
            rows = [t for t in rows
                    if t[0] > after_ts
                    or (t[0] == after_ts and t[1] > after_id)]
        else:
            rows = [t for t in rows if t[0] > after_ts]
    return [rec for _, _, rec in rows[:limit]]


# The status row is the engine's attestation that the scan is live:
# the dashboard's own Config never carries PREDICTIVE_ZONES_ENABLED
# (the flag is set on the engine service only), so the page must
# source `enabled` from the row, never from a local Config read.
def enabled_from_status_row(last, now):
    """True only when the engine-written status row attests the
    scan is live: present, fresh (<= STATUS_FRESH_S old), and not
    explicitly stamped disabled."""
    if not isinstance(last, dict):
        return False
    at = last.get("at")
    if not at or (now - at) > STATUS_FRESH_S:
        return False
    return last.get("enabled", True) is not False


def status(db, c, cfg, now):
    """Production-verification surface: enablement, the arming
    stamp, per-symbol feed state, and the scorecard."""
    card = scorecard(db, c, cfg)
    last = {}
    try:
        last = db.get(c, STATUS_KEY, {}) or {}
    except Exception:
        last = {}
    return {
        "enabled": bool(getattr(cfg, "predictive_zones", False)),
        "at": now,
        "last_eval_at": last.get("at"),
        "first_armed_date": last.get("first_armed_date"),
        "symbols": last.get("symbols"),
        "totals": card["totals"],
        "arms": card["arms"],
        "headline_arm": card["headline_arm"],
        "by_module": card["by_module"],
        "confluence": card["confluence"],
        "early_quit": card["early_quit"],
        "discord_delivery": card["discord_delivery"],
        "verdict": card["verdict"],
        "early_flag": card["early_flag"],
        "basis": ("Shadow evidence only: Josh's Zero-Lag Predictive "
                  "Zones Section 7 triggers on 15-min bars (MES/MNQ/"
                  "MGC micros, all sessions), scored on three "
                  "parallel exit arms — Arm C (his own management) "
                  "is the headline. No trades, no sends."),
    }


# ---------------------------------------------------------------- scan --

def _find_rec(feed, key):
    if feed.open_rec is not None and feed.open_rec["id"] == key:
        return feed.open_rec
    if feed.v1_open_rec is not None and feed.v1_open_rec["id"] == key:
        return feed.v1_open_rec
    return feed.tracking.get(key)


def scan(db, c, cfg, now=None):
    """Throttled engine pass: poll new 1-min bars per symbol, run
    the feed (triggers, arm walks, post-exit tracking), persist
    records + feed state, queue/reconcile TRACKING cards, and write
    the status row every pass so the book's liveness is verifiable
    from the page. Runs inside the caller's transaction (the
    pre-ICT unit boundary); failures roll back this book alone."""
    now = now or time.time()
    if not getattr(cfg, "predictive_zones", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, SCANNED_KEY, now)
    status_row = db.get(c, STATUS_KEY, {}) or {}
    armed_from = status_row.get("armed_from") or now
    summaries = {}
    live_keys = set()
    opened_total = 0
    for alias in SYMBOLS:
        root = future_spec(alias)["root"]
        feed = Feed.from_state(db.get(c, FEED_PREFIX + alias, {}) or {},
                               alias)
        if feed.armed_from is None:
            feed.armed_from = armed_from
        # Live sends (2026-12-22 override): fold any dispatch
        # outcomes stamped on the stored rows since the last pass
        # into the feed's record copies, once, at load — during the
        # pass the feed copies are authoritative, and the persist
        # below must never re-read the row over a same-pass stamp.
        for held_rec in ([feed.open_rec] if feed.open_rec else []) \
                + ([feed.v1_open_rec] if feed.v1_open_rec else []) \
                + list(feed.tracking.values()):
            _refresh_live_block(db, c, cfg, held_rec)
        bars, gap = poll_bars(db, c, alias, root, feed.last_ts)
        dirty = set()
        for bar in bars:
            for kind, rec in feed.process_bar(bar):
                dirty.add(rec["id"])
                if kind == "opened":
                    opened_total += 1
                    rec["discord"] = _queue_card(
                        db, c, cfg, rec, "entry", now)
                    # Live sends (2026-12-22 override): queue the
                    # C2 entry send in this same transaction. Inert
                    # unless armed — see the live-send section.
                    _maybe_queue_entry_send(db, c, cfg, rec, now)
                elif kind == "arm_closed":
                    # A C2 arm close is the live position's exit
                    # (it can precede the record's own close while
                    # arms A/C still run). Inert unless armed.
                    _note_c2_close(db, c, cfg, rec, now)
                elif kind == "closed":
                    rec["discord_close"] = _queue_card(
                        db, c, cfg, rec, "close", now)
        held = ([feed.open_rec] if feed.open_rec else []) \
            + ([feed.v1_open_rec] if feed.v1_open_rec else []) \
            + list(feed.tracking.values())
        for rec in held:
            live_keys.add(rec["id"])
            for block in ("discord", "discord_close"):
                if _reconcile_card(db, c, cfg, rec, block):
                    dirty.add(rec["id"])
        for key in dirty:
            rec = _find_rec(feed, key)
            if rec is not None:
                db.put(c, key, rec)
        db.put(c, FEED_PREFIX + alias, feed.to_state())
        summaries[alias] = {
            "last_bar_ts": feed.last_ts,
            "counts": feed.counts,
            "open": (1 if feed.open_rec else 0)
                    + (1 if feed.v1_open_rec else 0),
            "tracking": len(feed.tracking),
            "gap": bool(gap)}
    # Reconcile cards on recent records the feeds no longer hold
    # (closed and past their flatten): the row is the only copy, so
    # updating it directly cannot be clobbered by a feed write.
    try:
        all_records = db.prefix(c, PREFIX)
    except Exception:
        all_records = {}
    recent_rows = sorted(
        ((k, r) for k, r in all_records.items()
         if isinstance(r, dict) and k not in live_keys),
        key=lambda kv: kv[1].get("entry_time") or 0, reverse=True)[:20]
    for key, rec in recent_rows:
        changed = False
        for block in ("discord", "discord_close"):
            if _reconcile_card(db, c, cfg, rec, block):
                changed = True
        if changed:
            db.put(c, key, rec)
    card = scorecard(db, c, cfg)
    db.put(c, STATUS_KEY, {
        "at": now, "date": _day(now), "enabled": True,
        "armed_from": armed_from,
        "first_armed_date": (status_row.get("first_armed_date")
                             or _day(armed_from)),
        "symbols": summaries, "totals": card["totals"]})
    return {"ran": True, "opened": opened_total, "symbols": summaries,
            "totals": card["totals"]}


# ---------------------------------------------------------------------------
# Live sends (2026-12-22, Josh's explicit override of the never-live
# verdict gate for ARM C2 ONLY — the full record, terms, and
# limitations live in
# files/predictive-zones-c2-live-send-override-2026-12-22.md).
#
# Scope, exactly: positions of the C2 arm (the ATR-adaptive trail)
# on MES/MNQ/MGC, 2 micros each, sent to TradersPost (Tradeify/
# Tradovate) through the established compass/traderspost.py
# machinery — same payload builder, same send-once claim, same
# per-firm audit. Arms A and C send NOTHING. The arm is the unit of
# scope: C2 positions from BOTH entry modules (control and the MNQ
# hypothesis V1) send — the C2 figures Josh approved (279 trades,
# +$9,311.73 at the 2026-12-22 read) are the pooled C2 across
# modules, as the scorecard reports them.
#
# Gate: PREDICTIVE_ZONES_C2_SENDS_ENABLED
# (cfg.predictive_zones_c2_sends_enabled, default OFF), independent
# of TRADERSPOST_SENDS_ENABLED. With the flag off, every function
# in this section is inert: nothing is queued, stamped, or
# recorded, and the shadow book above behaves byte-identically to
# the pre-override build.
#
# Mechanics mirror the Futures Sweep live-send pattern (audit #4):
# sends are QUEUED as state rows inside the scan transaction (no
# network I/O in the tick) and DISPATCHED after the tick commits by
# dispatch_live_sends(), which engine.py calls beside the existing
# dispatches. This book keeps its OWN outbox prefix: the shared
# traderspost outbox is dispatched under the master gate, which
# would consume these rows without sending them. The send-once
# claim inside traderspost.send_signal / send_close_signal (keyed
# 'entry:<record id>' / 'close:<record id>') is the shared
# idempotency layer across both outboxes.
#
# Lifecycle mapping (this book's shape differs from the sweep's):
# the live position is the RECORD; it opens when the record opens
# (the C2 arm shares the record's entry and initial stop) and exits
# when the C2 ARM closes — which can precede the record's own close
# while arms A/C still run. A record whose C2 arm is 'excluded' at
# entry (no ATR) has no C2 position and queues nothing. The entry
# payload carries the initial stop and NO target (target=None →
# build_payload's trailer rule substitutes the far 10R target): C2
# has no take-profit, the trail is the exit, enforced by the close
# send when the shadow arm exits — stop, trail-stop, session
# flatten, whatever the reason. A data_gap C2 close still sends its
# exit (a live position must close); its modeled net still applies
# to the guard (the data_gap exclusion is a scoring rule, not a
# safety rule).
#
# Records are dual-homed in this book — the feed state embeds the
# open/tracking record copies AND each record persists as its own
# state row. Dispatch stamps outcomes on the ROW between scans, so
# the feed copy is stale by one dispatch cycle: scan() folds the
# stored row's live_send block back into the feed copy once at feed
# load (_refresh_live_block) — and ONLY there, because during a
# pass the feed copy is authoritative: a mid-pass re-read would
# revert stamps the pass itself just made. A scan write can thus
# never clobber a dispatch outcome, nor a refresh a same-pass stamp
# (the exits() snapshot lesson, both directions).
#
# Kill switch ($1,500, frozen by the override record): the sent
# positions' cumulative MODELED P&L AT THE SEND SIZE is tracked
# against its high-water mark in LIVE_STATE_KEY. This book's shadow
# already models the send size (record qty 2 micros ==
# LIVE_SEND_QTY), so the arm's modeled pnl IS the P&L at send size;
# the guard applies net x (LIVE_SEND_QTY / record qty) — a factor
# of 1 today — rather than the sweep's x qty (its shadow models 1
# contract). When the drawdown from the high-water mark reaches
# $1,500 the state is persisted as stopped, an alert fires on the
# futures Discord route, and new entries stop being sent. EXITS
# FOR ALREADY-OPEN SENT POSITIONS STILL SEND — the choice is
# deliberate: a blocked exit would strand a live position past the
# strategy's own session flatten, while an exit only reduces risk.
# There is NO fill-confirmation loop: a send is recorded when
# TradersPost accepts the webhook, and the guard runs on the shadow
# book's modeled fills at the send size, not broker fills (the
# override record states this limitation in plain words).
#
# Audit: every send and every skipped send for an in-scope position
# is recorded in the events stream (kind predictive_zones, payloads
# marked live_send=True) and stamped on the record itself
# (live_send block), so the sends are auditable from the events
# export and the record ledger alike.

LIVE_SEND_ARM = 'C2'
LIVE_SEND_QTY = 2
KILL_SWITCH_DD = 1500.0
SEND_OUTBOX_PREFIX = 'predictive_zones_tp_outbox:'
LIVE_STATE_KEY = 'predictive_zones:live_send_state'
LIVE_DETECTOR = 'predictive-zones'
EVENT_KIND = 'predictive_zones'
EVENT_SOURCE = 'predictive-zones-c2-live-v1'
PUSH_KIND = 'predictive_zones_push'
MAX_PUSH_ATTEMPTS = 10


def sends_armed(cfg):
    """The arm's own arming flag (PREDICTIVE_ZONES_C2_SENDS_ENABLED).
    Default OFF for any cfg without the field, so an unset env can
    never send."""
    return bool(getattr(cfg, 'predictive_zones_c2_sends_enabled',
                        False))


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


def _send_event(db, c, rec, kind, now, extra=None):
    """A live-send record in the book's event stream: the standard
    envelope plus the live_send marker the audit reads."""
    from .store import identity
    body = {'live_send': True, 'record_id': rec['id'],
            'symbol': rec.get('symbol'), 'root': rec.get('root'),
            'event': kind, 'at': now}
    body.update(extra or {})
    db.append(c, EVENT_KIND, EVENT_SOURCE, rec.get('symbol'), now,
              body, key=identity(EVENT_KIND, rec['id'], kind))


def _live_trade(rec):
    """The traderspost trade dict for a C2 position: the established
    build_payload input shape. signal_price is the trigger bar's
    close, which in this book IS the modeled entry fill (entries
    book at the 15-min close). stop is the initial stop every arm
    shares at entry; target is deliberately None — C2 has no
    take-profit (the trail is the exit), so the payload takes
    build_payload's trailer form (far 10R target) exactly as the
    house trailer legs do. entry_price_source is deliberately
    unset — the modeled fill is not a send-time quote, so the
    payload keeps the ABSOLUTE bracket form, never the relative
    form."""
    return {'id': rec['id'], 'detector': LIVE_DETECTOR,
            'symbol': rec.get('root'), 'side': rec.get('direction'),
            'signal_price': rec.get('entry'),
            'entry': rec.get('entry'),
            'stop': rec.get('stop_initial'), 'target': None,
            'qty': LIVE_SEND_QTY, 'is_first_leg': True,
            'tick': future_spec(rec['symbol'])['tick']
            if rec.get('symbol') else None}


def _stamp_live_send(rec, **fields):
    """Fold fields into the record's live_send block (in memory —
    persistence is the caller's: the scan's dirty-record write
    inside the scan transaction, or _dispatch_one_send's own put
    outside it)."""
    live = dict(rec.get('live_send') or {})
    live.update(fields)
    rec['live_send'] = live
    return live


def _refresh_live_block(db, c, cfg, rec):
    """Fold the stored row's live_send block into the feed's copy
    of the record (see the section header: dispatch stamps the row
    between scans). No-op — and no read — when the book was never
    armed and the record carries no block, so the pre-override
    book's scan behaviour is untouched."""
    if not sends_armed(cfg) and 'live_send' not in rec:
        return
    stored = db.get(c, rec['id'])
    if isinstance(stored, dict) \
            and isinstance(stored.get('live_send'), dict):
        rec['live_send'] = stored['live_send']


def _queue_send_row(db, c, row):
    db.put(c, SEND_OUTBOX_PREFIX + row['signal_id'], row)


def _maybe_queue_entry_send(db, c, cfg, rec, now):
    """Entry hook, called from scan() for every freshly opened
    record. Inert unless armed. A record whose C2 arm is not open
    (excluded at entry — no ATR) has no C2 position and queues
    nothing. In scope, exactly one of three outcomes is recorded on
    the record and in the event stream: queued for dispatch, or
    skipped with its reason (kill switch tripped / payload
    invalid)."""
    if not sends_armed(cfg):
        return
    arm = (rec.get('arms') or {}).get(LIVE_SEND_ARM) or {}
    if arm.get('status') != 'open':
        return
    from . import traderspost
    st = _live_state(db, c)
    if st.get('stopped'):
        _stamp_live_send(rec, status='skipped',
                         reason='kill_switch_tripped', at=now)
        _send_event(db, c, rec, 'live_send_entry_skipped', now,
                    {'send_kind': 'entry', 'ok': False,
                     'reason': 'kill_switch_tripped'})
        return
    trade = _live_trade(rec)
    if not traderspost.build_payload(None, trade):
        _stamp_live_send(rec, status='skipped',
                         reason='invalid_payload', at=now)
        _send_event(db, c, rec, 'live_send_entry_skipped', now,
                    {'send_kind': 'entry', 'ok': False,
                     'reason': 'invalid_payload'})
        return
    key = traderspost.signal_key_for_trade(trade)
    _queue_send_row(db, c, {
        'signal_id': key, 'kind': 'entry', 'status': 'queued',
        'queued_at': now, 'record_id': rec['id'],
        'root': rec.get('root'), 'trade': trade})
    _stamp_live_send(rec, status='queued', signal_id=key, at=now)
    _send_event(db, c, rec, 'live_send_entry_queued', now,
                {'send_kind': 'entry', 'signal_id': key})


def _guard_apply(st, net):
    """Apply one sent position's modeled net to the guard state:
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


def _note_c2_close(db, c, cfg, rec, now):
    """Close hook, called from scan() on every arm_closed event.
    Acts only when the C2 arm has closed on a record that carries a
    live_send block. For a sent (or send-queued) position: apply
    the modeled net to the kill-switch guard (tripping persists
    the stopped state, writes the health row, queues the Discord
    alert, and records the trip in the event stream), then queue
    the exit send — exits send even when the switch has tripped,
    by the frozen choice recorded in the override. For a position
    whose entry never sent, the exit is recorded as skipped: there
    is nothing to close. Idempotent: a position whose exit is
    already recorded is never re-processed."""
    if not sends_armed(cfg):
        return
    # No row refresh here: dispatch never runs concurrently with a
    # scan, so the feed copy — refreshed once at feed load — is
    # current; re-reading the row mid-pass would revert stamps made
    # earlier in this same pass (a bar that closes several arms
    # emits one arm_closed event per arm, and this hook must see
    # its own exit_status stamp on the repeats).
    arm = (rec.get('arms') or {}).get(LIVE_SEND_ARM) or {}
    if arm.get('status') != 'closed':
        return
    live = rec.get('live_send') or {}
    status = live.get('status')
    if status is None or live.get('exit_status'):
        return
    if status in ('skipped', 'failed'):
        # The entry never reached the broker, so there is no exit
        # to send; the skip is recorded so the position's audit
        # trail is complete at close.
        _stamp_live_send(rec, exit_status='skipped',
                         exit_detail='entry send status is %s'
                         % status)
        _send_event(db, c, rec, 'live_send_exit_skipped', now,
                    {'send_kind': 'exit', 'ok': False,
                     'reason': 'entry_not_sent',
                     'entry_status': status})
        return
    from . import traderspost
    # The shadow book already models the send size (record qty ==
    # LIVE_SEND_QTY micros), so the arm's modeled net IS the live
    # book's net; the ratio form keeps the guard honest if either
    # size ever changes. The $1,500 threshold is Josh's approved
    # setting (see the section header).
    qty_model = rec.get('qty') or QTY
    net = round((arm.get('pnl') or 0.0) * LIVE_SEND_QTY
                / qty_model, 2)
    st = _live_state(db, c)
    tripped = _guard_apply(st, net)
    if tripped:
        st['stopped'] = True
        st['stopped_at'] = now
        st['stop_reason'] = 'drawdown_from_high_water >= $1500'
    db.put(c, LIVE_STATE_KEY, st)
    if tripped:
        drawdown = round(st['hwm'] - st['cum_pnl'], 2)
        prev = db.get(c, 'health:predictive_zones_live') or {}
        db.put(c, 'health:predictive_zones_live',
               {**prev, 'name': 'predictive_zones_live',
                'status': 'tripped',
                'detail': 'kill switch tripped: drawdown $%.2f from '
                          'high-water mark (cum $%.2f, hwm $%.2f)'
                          % (drawdown, st['cum_pnl'], st['hwm']),
                'checked_at': now})
        _queue_alert_row(c, db, {
            'record_id': rec['id'], 'type': 'kill_switch',
            'bar_ts': arm.get('exited_at') or now,
            'cum_pnl': st['cum_pnl'], 'hwm': st['hwm'],
            'drawdown': drawdown, 'limit': KILL_SWITCH_DD})
        _send_event(db, c, rec, 'live_kill_switch_tripped', now,
                    {'cum_pnl': st['cum_pnl'], 'hwm': st['hwm'],
                     'drawdown': drawdown, 'limit': KILL_SWITCH_DD})
    key = traderspost.close_key(rec['id'])
    _queue_send_row(db, c, {
        'signal_id': key, 'kind': 'close', 'status': 'queued',
        'queued_at': now, 'record_id': rec['id'],
        'root': rec.get('root'), 'reason': arm.get('exit_reason')})
    _stamp_live_send(rec, exit_status='queued', exit_signal_id=key)
    _send_event(db, c, rec, 'live_send_exit_queued', now,
                {'send_kind': 'exit', 'signal_id': key,
                 'reason': arm.get('exit_reason')})


def _load_record(db, c, record_id):
    row = db.get(c, record_id)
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
    """Dispatch queued Predictive Zones C2 live sends. Call OUTSIDE
    any DB transaction — engine.py calls this right after the tick
    commits, beside the existing TradersPost dispatch. Inert
    (returns 0, reads nothing) unless the arm is armed.

    Entries go through traderspost.send_signal with the arm's own
    gate (gate=True: PREDICTIVE_ZONES_C2_SENDS_ENABLED replaces the
    master gate for this arm only); closes through
    send_close_signal with ref = the record id (send-once). A close
    whose entry never sent is NOT transmitted — the recorded entry
    outcome decides — and is recorded as skipped. Every outcome is
    written onto the record, the outbox row, and the book's event
    stream.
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
    # Entries before closes on a queued_at tie: a position that
    # opened and C2-closed inside one scan pass queues both rows
    # with the same timestamp, and its close may only dispatch after
    # its entry's outcome is recorded.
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


def _dispatch_one_send(cfg, db, row):
    """Dispatch one queued send row (see dispatch_live_sends). A
    failure on one row never strands the others: the caller catches,
    finishes the row as failed, and moves on."""
    from . import traderspost
    record_id = row.get('record_id')
    try:
        with db.tx() as c:
            rec = _load_record(db, c, record_id)
    except Exception:
        rec = None
    if rec is None:
        _finish_send_row(db, row, False, 'record missing')
        return
    now = time.time()
    if row.get('kind') == 'entry':
        ok, msg = traderspost.send_signal(
            cfg, db, row.get('trade') or {}, gate=True)
        with db.tx() as c:
            cur = _load_record(db, c, record_id)
            if cur is not None:
                _stamp_live_send(
                    cur, status='sent' if ok else 'failed',
                    detail=str(msg)[:300], dispatched_at=now)
                db.put(c, cur['id'], cur)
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
        _queue_live_card(db, 'live_entry', rec, row, ok, msg, now)
        return
    entry_status = (rec.get('live_send') or {}).get('status')
    if entry_status != 'sent':
        msg = ('exit not sent: entry send status is %s'
               % entry_status)
        with db.tx() as c:
            cur = _load_record(db, c, record_id)
            if cur is not None:
                _stamp_live_send(
                    cur, exit_status='skipped', exit_detail=msg)
                db.put(c, cur['id'], cur)
                _send_event(db, c, cur,
                            'live_send_exit_skipped', now,
                            {'send_kind': 'exit', 'ok': False,
                             'reason': 'entry_not_sent',
                             'detail': msg})
        _finish_send_row(db, row, False, msg)
        return
    ok, msg = traderspost.send_close_signal(
        cfg, db, row.get('root', ''), ref=record_id, gate=True)
    with db.tx() as c:
        cur = _load_record(db, c, record_id)
        if cur is not None:
            _stamp_live_send(
                cur, exit_status='sent' if ok else 'failed',
                exit_detail=str(msg)[:300],
                exit_dispatched_at=now)
            db.put(c, cur['id'], cur)
            _send_event(db, c, cur,
                        'live_send_exit', now,
                        {'send_kind': 'exit', 'ok': bool(ok),
                         'detail': str(msg)[:300],
                         'signal_id': row['signal_id'],
                         'reason': row.get('reason')})
    _finish_send_row(db, row, ok, msg)
    _queue_live_card(db, 'live_exit', rec, row, ok, msg, now)


def _queue_live_card(db, card_type, rec, row, ok, detail, now):
    """Queue the Discord live-order card for one dispatched C2
    send (2026-12-23): the book's TRACKING cards are measurements
    and the real sends had no card at all, so a reader could not
    tell an order from a shadow — this card is the loud marker for
    an actual TradersPost dispatch, queued on the book's own push
    outbox (the kill-switch alert's path) for sends that were
    ATTEMPTED (sent or failed); skips never reach dispatch and get
    no card. bar_ts is the dispatch time, so the outbox identity
    dedupes per dispatch and can never collide with the record's
    kill-switch row. Strictly a notification: fully
    exception-isolated, so a queue failure can never change the
    send outcome, the record stamps, or the send-row finish."""
    try:
        arm = (rec.get('arms') or {}).get(LIVE_SEND_ARM) or {}
        payload = {'type': card_type,
                   'record_id': rec.get('id')
                   or row.get('record_id', ''),
                   'bar_ts': int(now), 'sent_at': now,
                   'ok': bool(ok), 'detail': str(detail)[:300],
                   'symbol': row.get('root') or rec.get('root'),
                   'arm': LIVE_SEND_ARM,
                   'side': rec.get('direction')}
        if card_type == 'live_entry':
            trade = row.get('trade') or {}
            payload['entry'] = trade.get('signal_price',
                                         rec.get('entry'))
            payload['stop'] = trade.get('stop',
                                        rec.get('stop_initial'))
        else:
            payload['reason'] = row.get('reason') \
                or arm.get('exit_reason')
            payload['exit'] = arm.get('exit')
            pnl = arm.get('pnl')
            qty_model = rec.get('qty') or QTY
            payload['net_live'] = (
                round(pnl * LIVE_SEND_QTY / qty_model, 2)
                if pnl is not None else None)
        with db.tx() as c:
            _queue_alert_row(c, db, payload)
    except Exception:
        pass


# ------------------------------------------------- kill-switch alert --
# The trip alert rides the book's own narrow outbox to the futures
# Discord route (the futures_sweep_push pattern): queued inside the
# scan transaction, drained by run_push below. The book's display
# TRACKING cards keep their separate ICT-channel path, untouched.
# The C2 live-order cards (queued by _queue_live_card above) ride
# this same outbox and drainer — ALERT_FORMATTERS carries all
# three payload types.

def _money(x):
    if x is None:
        return '—'
    return ('+$' if x >= 0 else '-$') + format(abs(x), ',.2f')


def format_kill_switch_message(payload):
    """The live-send kill switch tripping (2026-12-22 override): an
    OPERATIONAL alert on the futures route, not a shadow alert — it
    fires only when C2 live sends were armed and the sent book's
    modeled drawdown from its high-water mark reached the $1,500
    limit. New entries stop; exits for open sent positions still
    send (see the live-send section)."""
    lines = [
        '🛑 **PREDICTIVE ZONES C2 LIVE SENDS STOPPED — KILL SWITCH '
        'TRIPPED**',
        'Sent book (arm C2, MES/MNQ/MGC, 2 micros): cumulative '
        'modeled P&L at send size `%s`, high-water mark `%s` — '
        'drawdown `%s` reached the `$1,500` limit.' % (
            _money(payload.get('cum_pnl')), _money(payload.get('hwm')),
            _money(payload.get('drawdown'))),
        'New live entries are STOPPED. Exits for already-open sent '
        'positions still send. Re-arming is manual only.',
        '_Modeled P&L of sent positions (no fill confirmation) — '
        'override record: predictive-zones-c2-live-send-override-'
        '2026-12-22._',
    ]
    return {'content': '\n'.join(lines)[:1900],
            'username': 'Predictive Zones Live',
            'allowed_mentions': {'parse': []}}


def _fmt_num(v, digits=2):
    try:
        return '%.*f' % (digits, float(v))
    except (TypeError, ValueError):
        return '—'


def _ct_stamp(ts):
    """'Wed 08:57 CT' for a unix timestamp — the live-order cards
    carry their dispatch time so a reader can match the card to
    the send (and to the broker's own order timestamps)."""
    try:
        return datetime.fromtimestamp(float(ts), CT).strftime(
            '%a %H:%M CT')
    except (TypeError, ValueError, OverflowError, OSError):
        return '?'


EXIT_REASON_LABEL = {'trail_stop': 'ATR trail stop',
                     'stop': 'initial stop',
                     'session_flatten': 'session flatten'}


def format_live_entry_message(payload):
    """A REAL Predictive Zones C2 entry send (2026-12-23): the
    loud counterpart to the book's TRACKING cards. Every shadow
    card is a measurement and the actual TradersPost sends had no
    card at all, so from Discord alone a reader could not tell
    which alerts were orders — this card is posted only when a
    live C2 entry send is dispatched (sent or failed), in plain
    words."""
    ok = bool(payload.get('ok'))
    lines = [
        '🔴 **REAL ORDER SENT — PREDICTIVE ZONES C2 ENTRY**' if ok
        else '⚠️ **REAL ORDER FAILED — PREDICTIVE ZONES C2 ENTRY**',
        '%s %s · arm C2 · %d micros' % (
            str(payload.get('side', '?')).upper(),
            payload.get('symbol', '?'), LIVE_SEND_QTY),
        'Entry (modeled) `$%s` · initial stop `$%s` · no '
        'take-profit — the ATR trail is the exit' % (
            _fmt_num(payload.get('entry')),
            _fmt_num(payload.get('stop'))),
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
            'username': 'Predictive Zones Live',
            'allowed_mentions': {'parse': []}}


def format_live_exit_message(payload):
    """A REAL Predictive Zones C2 exit send (2026-12-23): the exit
    counterpart to format_live_entry_message — posted only when a
    live exit send is dispatched (sent or failed) for a position
    whose entry actually sent. Prices and P&L are the book's
    modeled figures at the send size, not broker fills."""
    ok = bool(payload.get('ok'))
    raw = payload.get('reason')
    reason = EXIT_REASON_LABEL.get(
        raw, str(raw or '?').replace('_', ' '))
    lines = [
        '🔴 **REAL ORDER SENT — PREDICTIVE ZONES C2 EXIT**' if ok
        else '⚠️ **REAL ORDER FAILED — PREDICTIVE ZONES C2 EXIT**',
        '%s · arm C2 · reason: %s' % (payload.get('symbol', '?'),
                                      reason),
        'Modeled exit `$%s` · modeled P&L **%s** at send size '
        '(%d micros)' % (
            _fmt_num(payload.get('exit')),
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
            'username': 'Predictive Zones Live',
            'allowed_mentions': {'parse': []}}


ALERT_FORMATTERS = {'kill_switch': format_kill_switch_message,
                    'live_entry': format_live_entry_message,
                    'live_exit': format_live_exit_message}


def _queue_alert_row(c, db, payload):
    """Insert one kill-switch alert into the book's own outbox on
    the caller's connection (the scan transaction: the alert
    commits or rolls back with the record write it describes)."""
    from .store import identity, predictive_zones_push_outbox
    row_id = identity('pz-push-v1', payload.get('record_id', ''),
                      payload.get('type', ''),
                      payload.get('bar_ts', 0))
    c.execute(db.insert(predictive_zones_push_outbox).values(
        id=row_id, status='pending', created=time.time(),
        payload=payload, delivery={'attempts': 0})
        .on_conflict_do_nothing(index_elements=['id']))
    return row_id


def push_destination(cfg):
    """The futures route destination (url, mode) via the routing
    layer's own resolver; url None when the route is unconfigured."""
    from .alert_routes import destination
    url, mode = destination(cfg, 'futures')
    return (url if url else None), mode


def deliver_one_push(db, client, url, now=None,
                     max_attempts=MAX_PUSH_ATTEMPTS):
    """Attempt one pending kill-switch alert. Mirrors the fixed
    ict_push / futures_sweep drainer semantics: any local failure
    fails the row with the cause recorded — never strands a row in
    'sending', never raises into the loop. Returns True if a row
    was attempted."""
    import re

    import httpx
    from sqlalchemy import select, update

    from .store import predictive_zones_push_outbox as outbox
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
        formatter = ALERT_FORMATTERS[job['payload'].get('type')]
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
        job['delivery']['error'] = '%s: %s' % (
            type(e).__name__, str(e)[:200])

    if status == 'pending' \
            and job['delivery'].get('attempts', 0) >= max_attempts:
        status = 'failed'

    with db.tx() as c:
        c.execute(update(outbox)
                  .where(outbox.c.id == job['id'])
                  .values(status=status, delivery=job['delivery']))
    if status == 'delivered':
        db.health(PUSH_KIND, 'delivered',
                  'Predictive Zones kill-switch alert confirmed by '
                  'Discord', now)
    elif status == 'failed':
        db.health(PUSH_KIND, 'error',
                  'kill-switch alert delivery failed: %s'
                  % job['delivery'].get('error',
                                        'attempts exhausted'))
    return True


async def run_push(db, cfg):
    """Drainer loop for the kill-switch alerts (own outbox, futures
    route destination). Never raises out of the loop."""
    import asyncio
    import logging

    import httpx
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        while True:
            try:
                if bool(getattr(cfg, 'predictive_zones', False)):
                    url, mode = push_destination(cfg)
                    if url:
                        await asyncio.to_thread(
                            deliver_one_push, db, client, url)
                    else:
                        db.health(PUSH_KIND, 'not_configured',
                                  'futures route has no webhook; '
                                  'kill-switch alerts stay queued')
            except asyncio.CancelledError:
                raise
            except Exception as e:
                try:
                    db.health(PUSH_KIND, 'error', type(e).__name__)
                except Exception:
                    pass
                logging.getLogger('uvicorn.error').exception(
                    'predictive_zones: alert drain failed')
            await asyncio.sleep(2)
