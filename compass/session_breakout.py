"""Session Breakout — two forward SHADOW families in one book.

Commissioned by Josh 2026-12-07 (freeze both entry sets from the
2026-12-07 frozen test as separate forward-shadow families).
Registration: files/session-breakout-forward-registration-2026-12-07.md
(FROZEN 2026-12-07). TRACKING only — this module books shadow
records; it never places an order, never touches TradersPost, queues
no Discord cards, and the send gate stays OFF.

The frozen test (files/session-breakout-trail-result-2026-12-07.md,
61 evening sessions 2026-09-13 -> 2026-12-06, 2 contracts, PZ cost
conventions) asked what picks up multi-hour overnight trend legs:

  - Family A (evening range break) + Arm C trail: +$1,695.24,
    PF 1.122 pooled — FAIL. The identical entries under the control
    exit (fixed 1xATR stop, no trail, 08:30 ET flatten) passed
    pooled: +$11,315.00, PF 1.337, both halves positive. The trail's
    measured cost on trend entries was -$9,619.76 pooled.
  - Family B (prior-day range break, the test's sensitivity arm):
    control +$6,384.19, PF 1.282 pooled. Family B is frozen here on
    Josh's explicit post-results decision (2026-12-07); its verdict
    stands on forward data alone (registration disclosure).

Both families therefore accrue forward in this book, each scored on
identical entries under two exit configurations:

  - CONTROL (headline): stop = entry -/+ 1.0 x ATR(14) on 15-min
    bars (Wilder), NO trail, NO target; exit on stop touch (1-min
    walk) or the 08:30 ET flatten.
  - ARM C (standing comparison): the shipped Predictive Zones Arm C
    mechanics verbatim — one trail step at 0.5R confirmed excursion
    to entry + 0.5R, effective the next 1-min bar; no target.

Frozen verdict, per family, on CONTROL, pooled across symbols
(per-symbol reads alongside): at >= 50 scored trades AND >= 8 weeks
since first arming — net > 0, PF >= 1.20, both halves positive.
Early flag: family cumulative control net <= -$1,500 at any weekly
read. A pass is a promotion proposal to Josh, never a send.

Records live under `shadow:session-breakout-`; per-symbol feed
state persists under `session_breakout:feed:<alias>` on the
futures_shadow_common poll substrate (bar_window first, bar-events
backfill behind it), so a restart resumes mid-trade. The scan runs
as its own pre-ICT unit in its own transaction; a fault here cannot
touch the tick's other sections.
"""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .futures_shadow_common import poll_bars
from .instruments import future_spec
from .live_combo_scorecard import combo_stats
from .market import day as _day, number

ET = ZoneInfo("America/New_York")

PREFIX = "shadow:session-breakout-"
FEED_PREFIX = "session_breakout:feed:"
STATUS_KEY = "session_breakout:status"
SCANNED_KEY = "session_breakout:scanned_at"
SCAN_THROTTLE = 30

SYMBOLS = ("MES.c.0", "MNQ.c.0", "MGC.v.0", "MCL.v.0")
QTY = 2
BAR_S = 900  # 15-min signal bars

# Frozen at registration (2026-12-07). Do not tune.
VERDICT_MIN_TRADES = 50
VERDICT_MIN_WEEKS = 8
VERDICT_MIN_PF = 1.20
EARLY_FLAG_NET = -1500.0
TRAIL_TRIGGER_R = 0.5   # Arm C: excursion that arms the one trail step
TRAIL_LOCK_R = 0.5      # Arm C: the step locks entry + 0.5R
RANGE_MIN_BARS = 110    # study session-validity rule for Family A
STATUS_FRESH_S = 300

FAMILIES = ("A", "B")
CONFIGS = ("CONTROL", "C")


def _num(x):
    return number(x)


def _round2(x):
    return round(x, 2) if x is not None else None


# ------------------------------------------------------------ time math --

def bucket_start(ts):
    """Clock-aligned 15-min bucket start (ET is a whole-hour offset,
    so epoch alignment == ET :00/:15/:30/:45 alignment)."""
    return ts - (ts % BAR_S)


def _et(ts):
    return datetime.fromtimestamp(ts, ET)


def _et_ts(d, hh, mm):
    return datetime(d.year, d.month, d.day, hh, mm,
                    tzinfo=ET).timestamp()


def evening_date(ts):
    """ET date (a `date`) of the evening session containing ts, or
    None outside the session window [18:00 ET, next-day 08:30 ET)."""
    dt = _et(ts)
    mins = dt.hour * 60 + dt.minute
    if mins >= 18 * 60:
        return dt.date()
    if mins < 8 * 60 + 30:
        return dt.date() - timedelta(days=1)
    return None


def session_bounds(d):
    """(start, range_end, flatten) epoch ts for evening session d."""
    return (_et_ts(d, 18, 0), _et_ts(d, 20, 0),
            _et_ts(d + timedelta(days=1), 8, 30))


def in_rth_window(ts):
    """True when ts falls in an RTH window [09:30, 16:00) ET. The
    study keyed RTH purely on time-of-day (no weekday check); bars
    only exist when the tape trades."""
    dt = _et(ts)
    mins = dt.hour * 60 + dt.minute
    return 9 * 60 + 30 <= mins < 16 * 60


def evaluate_signals(b15, family_a_levels, family_b_levels):
    """Pure signal check for one completed 15-min bar.

    family_a_levels: (range_h, range_l) or None (Family A trades
    only on bars starting at/after 20:00 ET — the caller gates).
    family_b_levels: (prior_rth_h, prior_rth_l) or None.
    Returns {'A': 'long'|'short'|None, 'B': ...}: close beyond the
    high -> long, close below the low -> short."""
    out = {"A": None, "B": None}
    c = b15["c"]
    for fam, levels in (("A", family_a_levels),
                        ("B", family_b_levels)):
        if levels is None:
            continue
        hi, lo = levels
        if c > hi:
            out[fam] = "long"
        elif c < lo:
            out[fam] = "short"
    return out


# ---------------------------------------------------------------- feed --

def _blank_cfg(**extra):
    cfg = {"status": "open", "exit": None, "exited_at": None,
           "exit_reason": None, "pnl": None, "data_gap": False}
    cfg.update(extra)
    return cfg


def _blank_night(d):
    return {"date": d.isoformat(), "range_h": None, "range_l": None,
            "range_bars": 0, "b_h": None, "b_l": None, "b_date": None,
            "a_taken": [], "b_taken": []}


class Feed:
    """Streaming per-symbol state machine: 1-min bars in, completed
    15-min bars evaluated for both families' break signals, pending
    entries filled at the next 15-min bar's open, open records
    walked on 1-min bars under both exit configurations. State
    round-trips through to_state / from_state so the engine can
    persist it across restarts. process_bar returns change events:
    ('opened'|'closed'|'updated', record)."""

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
        self.rth_cur = None
        self.rth_last = None
        self.night = None
        self.open_rec = {"A": None, "B": None}
        self.pending = {"A": None, "B": None}
        self.closed = {}
        self.last_close = None
        self.last_close_ts = None
        self.counts = {"signals_a": 0, "opened_a": 0,
                       "suppressed_a": 0, "signals_b": 0,
                       "opened_b": 0, "suppressed_b": 0,
                       "no_atr": 0, "stale_pending": 0}

    # -- persistence ----------------------------------------------------

    def to_state(self):
        return {"alias": self.alias, "last_ts": self.last_ts,
                "armed_from": self.armed_from, "bucket": self.bucket,
                "bars15": self.bars15[-30:], "atrw": self.atrw,
                "rth_cur": self.rth_cur, "rth_last": self.rth_last,
                "night": self.night, "open_rec": self.open_rec,
                "pending": self.pending,
                "last_close": self.last_close,
                "last_close_ts": self.last_close_ts,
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
        f.rth_cur = state.get("rth_cur")
        f.rth_last = state.get("rth_last")
        f.night = state.get("night")
        f.open_rec = state.get("open_rec") or {"A": None, "B": None}
        f.pending = state.get("pending") or {"A": None, "B": None}
        f.last_close = state.get("last_close")
        f.last_close_ts = state.get("last_close_ts")
        f.counts = state.get("counts") or {
            "signals_a": 0, "opened_a": 0, "suppressed_a": 0,
            "signals_b": 0, "opened_b": 0, "suppressed_b": 0,
            "no_atr": 0, "stale_pending": 0}
        for k in ("signals_a", "opened_a", "suppressed_a",
                  "signals_b", "opened_b", "suppressed_b",
                  "no_atr", "stale_pending"):
            f.counts.setdefault(k, 0)
        return f

    # -- RTH accumulation (Family B levels) -------------------------------

    def _rth_update(self, bar):
        ts = bar["ts"]
        # Finalize a completed RTH day once the tape moves past it.
        if self.rth_cur is not None:
            cur_d = datetime.fromisoformat(
                self.rth_cur["date"]).date()
            if ts >= _et_ts(cur_d, 16, 0) and not (
                    in_rth_window(ts)
                    and _et(ts).date() == cur_d):
                self.rth_last = self.rth_cur
                self.rth_cur = None
        if in_rth_window(ts):
            d = _et(ts).date().isoformat()
            if self.rth_cur is None or self.rth_cur["date"] != d:
                if self.rth_cur is not None:
                    self.rth_last = self.rth_cur
                self.rth_cur = {"date": d, "h": bar["h"],
                                "l": bar["l"]}
            else:
                self.rth_cur["h"] = max(self.rth_cur["h"], bar["h"])
                self.rth_cur["l"] = min(self.rth_cur["l"], bar["l"])

    # -- night (evening session) state -------------------------------------

    def _night_update(self, bar):
        d = evening_date(bar["ts"])
        if d is None:
            return
        if self.night is None or self.night["date"] != d.isoformat():
            night = _blank_night(d)
            last = self.rth_last
            if last is not None and last["date"] <= d.isoformat():
                night["b_h"] = last["h"]
                night["b_l"] = last["l"]
                night["b_date"] = last["date"]
            self.night = night
            self.pending = {"A": None, "B": None}
        start, range_end, _flat = session_bounds(d)
        if start <= bar["ts"] < range_end:
            n = self.night
            n["range_h"] = (bar["h"] if n["range_h"] is None
                            else max(n["range_h"], bar["h"]))
            n["range_l"] = (bar["l"] if n["range_l"] is None
                            else min(n["range_l"], bar["l"]))
            n["range_bars"] += 1

    # -- 1-min intake -------------------------------------------------------

    def process_bar(self, bar):
        events = []
        self._rth_update(bar)
        self._night_update(bar)
        bs = bucket_start(bar["ts"])
        new_bucket = False
        if self.bucket is None:
            self.bucket = {"ts": bs, "o": bar["o"], "h": bar["h"],
                           "l": bar["l"], "c": bar["c"],
                           "v": bar.get("v") or 0}
        elif bs != self.bucket["ts"]:
            self._finalize_15m(self.bucket)
            self.bucket = {"ts": bs, "o": bar["o"], "h": bar["h"],
                           "l": bar["l"], "c": bar["c"],
                           "v": bar.get("v") or 0}
            new_bucket = True
        else:
            b = self.bucket
            b["h"] = max(b["h"], bar["h"])
            b["l"] = min(b["l"], bar["l"])
            b["c"] = bar["c"]
            b["v"] += bar.get("v") or 0
        # Occupancy is judged BEFORE this bar's walk: in the study,
        # an entry at a bucket start is blocked when the control
        # exit's bar starts at/after (entry bucket start - 60s), so
        # an exit printed on the entry bar itself does not free the
        # slot for that entry.
        slot_free = {fam: self.open_rec[fam] is None
                     for fam in FAMILIES}
        for fam in FAMILIES:
            if self.open_rec[fam] is not None:
                events.extend(self._walk_open(fam, bar))
        if new_bucket:
            for fam in FAMILIES:
                rec = self._execute_pending(fam, bar, bs, slot_free)
                if rec is not None:
                    events.append(("opened", rec))
                    events.extend(self._walk_open(fam, bar))
        self.last_close = bar["c"]
        self.last_close_ts = bar["ts"]
        self.last_ts = bar["ts"]
        return events

    # -- 15-min pipeline ------------------------------------------------------

    def _finalize_15m(self, b15):
        # Wilder ATR(14) on 15-min bars (SMA seed, then RMA) — the
        # PZ convention, identical to the study's wilder_atr: the
        # value at a bar includes that bar's true range.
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
        self.bars15.append(b15)
        if len(self.bars15) > 120:
            self.bars15.pop(0)
        # Signals only for buckets inside the current evening
        # session (daytime buckets feed ATR and nothing else).
        d = evening_date(b15["ts"])
        if d is None or self.night is None \
                or self.night["date"] != d.isoformat():
            return
        _start, range_end, flat = session_bounds(d)
        entry_time = b15["ts"] + BAR_S
        # Forward-only: buckets whose entry falls at/before the
        # arming stamp are warm-up, never trades; an entry at/after
        # the flatten is skipped (not consumed), as in the study.
        if entry_time <= (self.armed_from or 0) or entry_time >= flat:
            return
        n = self.night
        a_levels = None
        if b15["ts"] >= range_end and n["range_h"] is not None \
                and n["range_bars"] >= RANGE_MIN_BARS:
            a_levels = (n["range_h"], n["range_l"])
        b_levels = None
        if n["b_h"] is not None:
            b_levels = (n["b_h"], n["b_l"])
        sig = evaluate_signals(b15, a_levels, b_levels)
        for fam in FAMILIES:
            direction = sig[fam]
            if direction is None:
                continue
            taken = n["a_taken"] if fam == "A" else n["b_taken"]
            if direction in taken or self.pending[fam] is not None:
                continue
            self.counts["signals_" + fam.lower()] += 1
            if atr_w is None:
                # The study consumes the direction and counts it.
                taken.append(direction)
                self.counts["no_atr"] += 1
                continue
            self.pending[fam] = {
                "direction": direction, "target": entry_time,
                "signal_bar_ts": b15["ts"], "atr": atr_w,
                "levels": (a_levels if fam == "A" else b_levels)}

    def _execute_pending(self, fam, bar, bs, slot_free):
        p = self.pending[fam]
        if p is None:
            return None
        if bs > p["target"]:
            # The entry bucket never printed (tape gap): the study
            # skips without consuming the direction.
            self.pending[fam] = None
            self.counts["stale_pending"] += 1
            return None
        if bs < p["target"]:
            return None
        self.pending[fam] = None
        d = evening_date(bar["ts"])
        if d is None or self.night is None \
                or self.night["date"] != d.isoformat() \
                or bar["ts"] >= session_bounds(d)[2]:
            return None
        if not slot_free[fam]:
            # Blocked by an occupied slot: skipped, NOT consumed
            # (the study's occupancy rule).
            self.counts["suppressed_" + fam.lower()] += 1
            return None
        return self._open_record(fam, p, bar)

    def _open_record(self, fam, p, bar):
        direction = p["direction"]
        s = 1 if direction == "long" else -1
        entry = bar["o"]
        atr = p["atr"]
        stop = entry - s * atr
        risk = abs(entry - stop)
        if risk <= 0:
            return None
        d = evening_date(bar["ts"])
        _start, _range_end, flat = session_bounds(d)
        levels = p["levels"]
        key = "%s%s-%s-%s-%d" % (PREFIX, self.night["date"],
                                 self.alias, fam, bar["ts"])
        rec = {
            "id": key, "kind": "session_breakout_shadow",
            "family": fam,
            "family_name": ("evening_range_break" if fam == "A"
                            else "prior_day_range_break"),
            "symbol": self.alias, "root": self.root,
            "direction": direction, "side": direction,
            "qty": QTY, "multiplier": self.mult, "fee": self.fee,
            "entry": entry, "entry_time": bar["ts"],
            "entered_at": bar["ts"],
            "signal_bar_ts": p["signal_bar_ts"],
            "stop_initial": stop, "risk": _round2(risk),
            "atr": atr,
            "level_hi": levels[0] if levels else None,
            "level_lo": levels[1] if levels else None,
            "prior_rth_date": (self.night["b_date"] if fam == "B"
                               else None),
            "range_bars": (self.night["range_bars"] if fam == "A"
                           else None),
            "flatten_at": flat,
            "session_date": self.night["date"],
            "status": "open", "closed_at": None,
            "configs": {
                "CONTROL": _blank_cfg(stop=stop),
                "C": _blank_cfg(stop=stop, trailed=False,
                                excursion=0.0, pending_stop=None)},
            "created_at": bar["ts"],
        }
        self.open_rec[fam] = rec
        taken = (self.night["a_taken"] if fam == "A"
                 else self.night["b_taken"])
        taken.append(direction)
        self.counts["opened_" + fam.lower()] += 1
        return rec

    # -- 1-min walk -----------------------------------------------------------

    def _pnl(self, rec, px):
        s = 1 if rec["direction"] == "long" else -1
        return round((px - rec["entry"]) * s * rec["multiplier"] * QTY
                     - 2 * rec["fee"] * QTY, 2)

    def _exit_cfg(self, rec, name, px, ts, reason, data_gap=False):
        cfg = rec["configs"][name]
        cfg["status"] = "closed"
        cfg["exit"] = px
        cfg["exited_at"] = ts
        cfg["exit_reason"] = reason
        cfg["data_gap"] = bool(data_gap)
        cfg["pnl"] = self._pnl(rec, px)

    def _close_record(self, fam, rec, ts):
        rec["status"] = "closed"
        rec["closed_at"] = ts
        if self.open_rec[fam] is rec:
            self.open_rec[fam] = None
        # Stash so scan() can persist the final state under the
        # record's own key (the slot no longer holds it).
        self.closed[rec["id"]] = rec

    def _walk_open(self, fam, bar):
        rec = self.open_rec[fam]
        events = []
        s = 1 if rec["direction"] == "long" else -1
        entry = rec["entry"]
        flat = rec["flatten_at"]
        if bar["ts"] >= flat:
            for name in CONFIGS:
                cfg = rec["configs"][name]
                if cfg["status"] != "open":
                    continue
                if self.last_close is None:
                    px, gap = bar["o"], True
                else:
                    px = self.last_close
                    gap = (flat - (self.last_close_ts or 0)) > 900
                self._exit_cfg(rec, name, px, bar["ts"],
                               "session_flatten", gap)
            self._close_record(fam, rec, bar["ts"])
            events.append(("closed", rec))
            return events
        # Arm C's trail move computed from earlier bars takes
        # effect now (stops never move on the bar that created them).
        arm_c = rec["configs"]["C"]
        if arm_c["status"] == "open" \
                and arm_c.get("pending_stop") is not None:
            arm_c["stop"] = arm_c["pending_stop"]
            arm_c["pending_stop"] = None
        # Exit checks (stop wins intrabar, the book's convention).
        exited = False
        for name in CONFIGS:
            cfg = rec["configs"][name]
            if cfg["status"] != "open":
                continue
            stop = cfg["stop"]
            hit = (bar["l"] <= stop) if s > 0 else (bar["h"] >= stop)
            if hit:
                reason = ("trail_stop"
                          if (name == "C" and cfg.get("trailed"))
                          else "stop")
                self._exit_cfg(rec, name, stop, bar["ts"], reason)
                exited = True
        # Arm C excursion / trail update from this bar (effective
        # the NEXT bar) — the shipped PZ Arm C mechanics verbatim.
        if arm_c["status"] == "open":
            exc = (bar["h"] - entry) if s > 0 else (entry - bar["l"])
            arm_c["excursion"] = max(arm_c["excursion"], exc)
            if not arm_c["trailed"] \
                    and arm_c["excursion"] >= TRAIL_TRIGGER_R * rec["risk"]:
                arm_c["pending_stop"] = (entry
                                         + s * TRAIL_LOCK_R * rec["risk"])
                arm_c["trailed"] = True
        if all(rec["configs"][n]["status"] != "open" for n in CONFIGS):
            self._close_record(fam, rec, bar["ts"])
            events.append(("closed", rec))
        elif exited:
            events.append(("updated", rec))
        return events


# ------------------------------------------------------------- scorecard --

def _cfg_stats(pairs):
    """combo_stats + expectancy over (record, config) scored pairs."""
    stats = combo_stats([{"pnl": cfg["pnl"]} for _, cfg in pairs])
    stats["expectancy"] = (round(stats["net"] / stats["trades"], 2)
                           if stats["trades"] else None)
    return stats


def _halves(pairs):
    ordered = sorted(pairs, key=lambda p: p[0].get("entry_time") or 0)
    half = len(ordered) // 2
    return {"first": _cfg_stats(ordered[:half]),
            "second": _cfg_stats(ordered[half:])}


def scorecard(db, c, cfg=None):
    """Running read for this book alone: per family, per exit
    configuration, pooled stats on identical entries plus the
    per-symbol control reads. Scored = closed, non-data_gap
    configurations; data_gap configurations never enter PF (house
    rule). The verdict block is computed in status() (it needs the
    arming stamp and the current time)."""
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    totals = {"records": 0, "open": 0, "closed": 0,
              "data_gap_configs": 0}
    fams = {fam: {"scored": {name: [] for name in CONFIGS},
                  "by_symbol": {}}
            for fam in FAMILIES}
    recent = []
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        totals["records"] += 1
        if rec.get("status") == "open":
            totals["open"] += 1
        elif rec.get("status") == "closed":
            totals["closed"] += 1
        fam = rec.get("family")
        if fam not in fams:
            continue
        fams[fam]["by_symbol"].setdefault(
            rec.get("symbol"), {name: [] for name in CONFIGS})
        cfgs = rec.get("configs") or {}
        for name in CONFIGS:
            cfgx = cfgs.get(name) or {}
            if cfgx.get("data_gap"):
                totals["data_gap_configs"] += 1
            if cfgx.get("status") == "closed" \
                    and not cfgx.get("data_gap") \
                    and _num(cfgx.get("pnl")) is not None:
                fams[fam]["scored"][name].append((rec, cfgx))
                fams[fam]["by_symbol"][rec.get("symbol")][name].append(
                    (rec, cfgx))
        recent.append(rec)
    families_out = {}
    for fam in FAMILIES:
        scored = fams[fam]["scored"]
        fam_out = {"configs": {}, "by_symbol": {}}
        for name in CONFIGS:
            fam_out["configs"][name] = {
                **_cfg_stats(scored[name]),
                "halves": _halves(scored[name])}
        for sym, per in sorted(fams[fam]["by_symbol"].items()):
            fam_out["by_symbol"][sym] = {
                name: _cfg_stats(per[name]) for name in CONFIGS}
        fam_out["trail_contribution"] = _round2(
            fam_out["configs"]["C"]["net"]
            - fam_out["configs"]["CONTROL"]["net"])
        families_out[fam] = fam_out
    recent.sort(key=lambda r: r.get("entry_time") or 0, reverse=True)
    return {
        "totals": totals,
        "families": families_out,
        "headline_config": "CONTROL",
        "recent": [{
            "symbol": r.get("symbol"),
            "family": r.get("family"),
            "direction": r.get("direction"),
            "entry": r.get("entry"),
            "entry_time": r.get("entry_time"),
            "session_date": r.get("session_date"),
            "control_pnl": ((r.get("configs") or {}).get("CONTROL")
                            or {}).get("pnl"),
            "arm_c_pnl": ((r.get("configs") or {}).get("C")
                          or {}).get("pnl"),
            "status": r.get("status"),
        } for r in recent[:8]],
        "note": ("Measurement only — shadow records, no cards, no "
                 "sends. data_gap configurations are excluded from "
                 "PF (house rule). Verdict per family on CONTROL at "
                 ">= 50 scored AND >= 8 weeks since first arming: "
                 "net > 0, PF >= 1.20, both halves positive."),
    }


# The status row is the engine's attestation that the scan is live:
# the dashboard's own Config never carries SESSION_BREAKOUT_ENABLED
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
    stamp, per-symbol feed state, the scorecard, and per-family
    verdict progress + early flags on the CONTROL configuration."""
    card = scorecard(db, c, cfg)
    last = {}
    try:
        last = db.get(c, STATUS_KEY, {}) or {}
    except Exception:
        last = {}
    armed_from = last.get("armed_from")
    weeks_elapsed = (round((now - armed_from) / 604800.0, 2)
                     if armed_from else 0)
    verdict = {}
    early_flag = {}
    for fam in FAMILIES:
        ctl = card["families"][fam]["configs"]["CONTROL"]
        halves = ctl["halves"]
        halves_met = (halves["first"]["net"] > 0
                      and halves["second"]["net"] > 0)
        ready = (ctl["trades"] >= VERDICT_MIN_TRADES
                 and weeks_elapsed >= VERDICT_MIN_WEEKS)
        verdict[fam] = {
            "scored": ctl["trades"],
            "scored_needed": max(0, VERDICT_MIN_TRADES
                                 - ctl["trades"]),
            "weeks_elapsed": weeks_elapsed,
            "weeks_needed": max(0, VERDICT_MIN_WEEKS
                                - int(weeks_elapsed)),
            "pf_met": (ctl["pf"] is not None
                       and ctl["pf"] >= VERDICT_MIN_PF),
            "halves_met": halves_met,
            "ready": ready,
            "passed": bool(ready and ctl["net"] > 0
                           and ctl["pf"] is not None
                           and ctl["pf"] >= VERDICT_MIN_PF
                           and halves_met),
        }
        early_flag[fam] = {
            "tripped": ctl["net"] <= EARLY_FLAG_NET,
            "net": ctl["net"], "net_floor": EARLY_FLAG_NET}
    return {
        "enabled": bool(getattr(cfg, "session_breakout", False)),
        "at": now,
        "last_eval_at": last.get("at"),
        "first_armed_date": last.get("first_armed_date"),
        "symbols": last.get("symbols"),
        "totals": card["totals"],
        "families": card["families"],
        "headline_config": card["headline_config"],
        "verdict": {
            "bar": {"min_trades": VERDICT_MIN_TRADES,
                    "min_weeks": VERDICT_MIN_WEEKS,
                    "min_pf": VERDICT_MIN_PF},
            "per_family": verdict},
        "early_flag": early_flag,
        "recent": card["recent"],
        "basis": ("Shadow evidence only: two session-breakout "
                  "families (A evening-range break, B prior-day-"
                  "range break) on MES/MNQ/MGC/MCL micros, overnight "
                  "sessions, each scored on the control exit "
                  "(headline) and Arm C (comparison). No trades, no "
                  "sends."),
    }


# ---------------------------------------------------------------- scan --

def _find_rec(feed, key):
    for fam in FAMILIES:
        rec = feed.open_rec[fam]
        if rec is not None and rec["id"] == key:
            return rec
    return feed.closed.get(key)


def scan(db, c, cfg, now=None):
    """Throttled engine pass: poll new 1-min bars per symbol, run
    the feed (signals, pending fills, configuration walks), persist
    records + feed state, and write the status row every pass so the
    book's liveness is verifiable from the page. Runs inside the
    caller's transaction (the pre-ICT unit boundary); failures roll
    back this book alone."""
    now = now or time.time()
    if not getattr(cfg, "session_breakout", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, SCANNED_KEY, now)
    status_row = db.get(c, STATUS_KEY, {}) or {}
    armed_from = status_row.get("armed_from") or now
    summaries = {}
    opened_total = 0
    for alias in SYMBOLS:
        root = future_spec(alias)["root"]
        feed = Feed.from_state(db.get(c, FEED_PREFIX + alias, {}) or {},
                               alias)
        if feed.armed_from is None:
            feed.armed_from = armed_from
        bars, gap = poll_bars(db, c, alias, root, feed.last_ts)
        dirty = set()
        for bar in bars:
            for kind, rec in feed.process_bar(bar):
                dirty.add(rec["id"])
                if kind == "opened":
                    opened_total += 1
        for key in dirty:
            rec = _find_rec(feed, key)
            if rec is not None:
                db.put(c, key, rec)
        feed.closed.clear()
        db.put(c, FEED_PREFIX + alias, feed.to_state())
        summaries[alias] = {
            "last_bar_ts": feed.last_ts,
            "counts": feed.counts,
            "open": sum(1 for fam in FAMILIES
                        if feed.open_rec[fam] is not None),
            "gap": bool(gap)}
    card = scorecard(db, c, cfg)
    db.put(c, STATUS_KEY, {
        "at": now, "date": _day(now), "enabled": True,
        "armed_from": armed_from,
        "first_armed_date": (status_row.get("first_armed_date")
                             or _day(armed_from)),
        "symbols": summaries, "totals": card["totals"]})
    return {"ran": True, "opened": opened_total, "symbols": summaries,
            "totals": card["totals"]}
