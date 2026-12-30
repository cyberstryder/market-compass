"""Daily Spread SHADOW SECOND-LOOK measurement (registration
frozen 2026-12-30, Josh: "Register the shadow second-look
measurement"; basis study: files/daily-spread-dead-zone-study-
2026-12-30.md).

The parent book (compass/daily_spread.py, registration frozen
2026-12-13) takes ONE look per day (~09:35 CT); a morning pinned
inside the flip dead zone stands the book down for the whole day.
This module logs, every trading day, a SHADOW second look at
10:30 CT: the book's own direction limb (daily_spread.decide) re-run
against the day's FROZEN flip (the flip stored on that morning's
day record — never a fresh snapshot), the plan the book's own
pick_long_strike would have built, and that shadow trade's outcome
under the book's own exits (TP $2.25, stop 0.50 x debit, flip
invalidation, 14:55 CT hard exit) at the book's 2-contract size.

LOGGING ONLY. This module never trades, never books, never posts
and never touches the parent ledger: it writes only its own state
rows under daily_spread:second_look:<date>, reads the parent's day
record read-only, and reuses the parent's pure/pricing helpers
(decide, pick_long_strike, five_min_bars, first_crossing,
spread_market, compute_pnl) without modifying them or the records
they serve. The parent's decide path and day-row writes are
byte-identical in behavior with this unit running (pinned by
tests/test_daily_spread_second_look.py).

Pricing basis: entries/exits price off the same live quote state
the book reads (entry at spread mid, exits at liquidation value) —
basis "quotes". A price that cannot be sourced from real quotes
carries the parent's honest fallback basis strings instead
(last_known_quote / no_quote_worst_case), never an invented quote.

Read rule (frozen): first read at >= 20 observed trading days AND
>= 5 days on which the second look produced a side, or at the
parent book's verdict date, whichever comes first. A read is
evidence for a possible design proposal — it changes nothing.
"""
import logging
import time
from datetime import datetime

from . import daily_spread as ds
from .market import number, session

log = logging.getLogger(__name__)

VERSION = "daily-spread-second-look-v1"
PREFIX = "daily_spread:second_look:"
SCANNED_KEY = "daily_spread:second_look:scanned_at"
LOOK_MIN = 10 * 60 + 30          # 10:30 CT
SCAN_THROTTLE = 20               # mirrors the parent's throttle
TERMINAL = ("closed", "no_side", "no_flip", "no_bar",
            "expired_no_trigger", "data_gap")


def _look_end(today):
    """Epoch of 10:30 CT on the record's date — the end of the
    5-minute bar whose close is the second look's spot."""
    d = datetime.fromisoformat(today).date()
    return datetime(d.year, d.month, d.day, 10, 30,
                    tzinfo=ds.CT).timestamp()


def _morning(day):
    """The morning's outcome class, from the parent day record's
    own status (registration vocabulary). Refreshed on every pass,
    so the line ends the day carrying the terminal class."""
    if not isinstance(day, dict):
        return {"status": None, "class": "no_day_record",
                "reason": None, "side": None}
    status = day.get("status")
    cls = {"closed": "traded",
           "no_trade": "no_trade",
           "expired_no_trigger": "selected_no_fill",
           "data_gap": "selected_no_fill"}.get(status,
                                                "in_progress")
    return {"status": status, "class": cls,
            "reason": day.get("reason"), "side": day.get("side")}


def _base(today, now, day):
    return {"date": today, "version": VERSION, "look_at": now,
            "look_min": LOOK_MIN,
            "flip": number(day.get("flip")) if day else None,
            "morning_spot": number(day.get("spot")) if day else None,
            "morning": _morning(day),
            "status": "deciding", "side": None, "reason": None,
            "spot_1030": None}


def _decide(db, c, cfg, now, today, day, hours):
    """The 10:30 decision, built once per day from the day's frozen
    flip and the completed 5-minute bar ending 10:30 CT."""
    rec = _base(today, now, day)
    flip = rec["flip"]
    if flip is None:
        rec.update({"status": "no_flip", "reason": "no_frozen_flip"})
        return rec
    bars5 = ds.five_min_bars(ds._bars(db, c), hours[0], hours[1], now)
    look_end = _look_end(today)
    bar = next((b for b in bars5 if b["end"] == look_end), None)
    if bar is None:
        rec.update({"status": "no_bar", "reason": "no_1030_bar"})
        return rec
    spot = bar["c"]
    rec["spot_1030"] = spot
    side, reason = ds.decide(spot, flip)
    if side is None:
        # "dead_zone" here means STILL in the band at 10:30.
        rec.update({"status": "no_side", "reason": reason})
        return rec
    rec["side"] = side
    contracts = ds._chain_contracts(db, c, today)
    strikes = [number(o.get("strike")) for o in contracts
               if str(o.get("type") or "").lower() == side]
    long_strike = ds.pick_long_strike(strikes, spot, side)
    rec["long_strike"] = long_strike
    rec["short_strike"] = long_strike - ds.WIDTH if side == "put" \
        else long_strike + ds.WIDTH
    rec["trigger"] = long_strike
    rec["expiry"] = today
    ds._resolve_symbols(db, c, rec)
    rec["bars_after"] = look_end  # trigger bars complete after 10:30
    rec["status"] = "pending_trigger"
    return rec


def _close_shadow(rec, now, reason, exit_value, basis):
    pnl = ds.compute_pnl(exit_value, rec["entry"]["debit"])
    rec["status"] = "closed"
    rec["exit"] = {"reason": reason, "value": exit_value,
                   "basis": basis, "at": now, "pnl": pnl,
                   "pricing": "quotes"}
    return pnl


def _monitor_trigger(db, c, now, rec, hours, summary):
    """The parent's trigger mechanics (daily_spread._monitor_trigger)
    mirrored onto the shadow record — no ledger, no posts."""
    ds._resolve_symbols(db, c, rec)
    bars5 = ds.five_min_bars(ds._bars(db, c), hours[0], hours[1], now)
    if not rec.get("trigger_bar_end"):
        bar = ds.first_crossing(bars5, rec["side"], rec["trigger"],
                                rec.get("bars_after", rec["look_at"]))
        if bar:
            rec["trigger_bar_end"] = bar["end"]
            rec["trigger_close"] = bar["c"]
            rec["triggered_at"] = now
            summary["actions"].append("shadow_triggered")
    if rec.get("trigger_bar_end"):
        market = ds.spread_market(db, c, rec, now)
        if market:
            rec["entry"] = {
                "debit": market["debit_mid"],
                "debit_ask_crossed": market["debit_ask_crossed"],
                "at": now, "trigger_bar_end": rec["trigger_bar_end"],
                "trigger_close": rec["trigger_close"],
                "pricing": "quotes"}
            rec["status"] = "open"
            rec["last_liq"] = market["liq"]
            rec["last_liq_ts"] = now
            rec["exit_bars_after"] = max(
                b["end"] for b in bars5) if bars5 \
                else rec["trigger_bar_end"]
            summary["actions"].append("shadow_filled")
            return
    if ds._ct_minutes(now) >= ds.TRIGGER_CUTOFF_MIN:
        rec["status"] = "data_gap" if rec.get("trigger_bar_end") \
            else "expired_no_trigger"
        rec["ended_at"] = now
        summary["actions"].append("shadow_" + rec["status"])


def _monitor_exit(db, c, now, rec, hours, summary):
    """The parent's exit mechanics (daily_spread._monitor_exit)
    mirrored onto the shadow record — same order (hard exit,
    invalidation, TP/stop), same bases, no ledger, no posts."""
    entry = rec["entry"]
    market = ds.spread_market(db, c, rec, now)
    if market:
        rec["last_liq"] = market["liq"]
        rec["last_liq_ts"] = now
    liq = market["liq"] if market else None
    if ds._ct_minutes(now) >= ds.HARD_EXIT_MIN:
        if liq is not None:
            _close_shadow(rec, now, "hard_exit", liq, "fresh_quote")
        elif rec.get("last_liq") is not None:
            _close_shadow(rec, now, "hard_exit", rec["last_liq"],
                          "last_known_quote")
        else:
            _close_shadow(rec, now, "hard_exit", 0.0,
                          "no_quote_worst_case")
        summary["actions"].append("shadow_hard_exit")
        return
    bars5 = ds.five_min_bars(ds._bars(db, c), hours[0], hours[1], now)
    against = "call" if rec["side"] == "put" else "put"
    bar = ds.first_crossing(bars5, against, rec["flip"],
                            rec.get("exit_bars_after", entry["at"]))
    if bar:
        value = liq if liq is not None else rec.get("last_liq")
        if value is None:
            value = 0.0
            basis = "no_quote_worst_case"
        else:
            basis = "fresh_quote" if liq is not None \
                else "last_known_quote"
        rec["invalidation_bar_end"] = bar["end"]
        _close_shadow(rec, now, "invalidation", value, basis)
        summary["actions"].append("shadow_invalidation")
        return
    if liq is not None:
        if liq >= ds.TP_VALUE:
            _close_shadow(rec, now, "tp", liq, "fresh_quote")
            summary["actions"].append("shadow_tp")
        elif liq <= ds.STOP_FRAC * entry["debit"]:
            _close_shadow(rec, now, "stop", liq, "fresh_quote")
            summary["actions"].append("shadow_stop")


def _close_orphans(db, c, now, today, summary):
    """A prior day left non-terminal (engine down across the hard
    exit): force it terminal, the parent's orphan convention, so a
    shadow line never strands."""
    for key, rec in db.prefix(c, PREFIX).items():
        if not isinstance(rec, dict) or rec.get("date") == today:
            continue
        if rec.get("status") == "open":
            value = rec.get("last_liq")
            rec["exit"] = {
                "reason": "hard_exit_missed",
                "value": value if value is not None else 0.0,
                "basis": "orphan_last_known" if value is not None
                         else "no_quote_worst_case",
                "at": now,
                "pnl": ds.compute_pnl(
                    value if value is not None else 0.0,
                    rec["entry"]["debit"]),
                "pricing": "quotes"}
            rec["status"] = "closed"
            db.put(c, key, rec)
            summary["actions"].append("shadow_orphan_closed")
        elif rec.get("status") == "pending_trigger":
            rec["status"] = "expired_no_trigger"
            rec["ended_at"] = now
            db.put(c, key, rec)
            summary["actions"].append("shadow_orphan_expired")


# -------------------------------------------------------------- export --

def export_second_looks(db, c, since=None, until=None,
                        after_date=None, limit=100):
    """Date-cursor-paged RAW shadow-line reads, the sibling of
    daily_spread.export_days, served by the same admin
    daily-spread-export endpoint. Rows exactly as stored; the
    frozen read rule (>= 20 observed days AND >= 5 side-days, or
    the parent's verdict date) is the CALLER's to apply.
    Read-only."""
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    rows = []
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        date = rec.get("date") or key[len(PREFIX):]
        if since is not None and date < since:
            continue
        if until is not None and date > until:
            continue
        rows.append((date, rec))
    rows.sort(key=lambda t: t[0])
    if after_date is not None:
        rows = [t for t in rows if t[0] > after_date]
    return [rec for _, rec in rows[:limit]]


# ---------------------------------------------------------------- scan --

def scan(db, c, cfg, now=None):
    """Engine unit beside the parent book: the 10:30 shadow
    decision, then trigger/exit monitoring of the shadow line.
    Runs in its own transaction (the engine's per-unit isolation);
    failures roll back this measurement alone. Writes ONLY
    daily_spread:second_look:* rows."""
    now = now or time.time()
    if not getattr(cfg, "daily_spread", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, SCANNED_KEY, now)
    today = ds._ct_day(now)
    summary = {"ran": True, "date": today, "actions": []}
    hours = session(today)
    if not hours:
        return summary
    _close_orphans(db, c, now, today, summary)
    day = db.get(c, ds.DAY_PREFIX + today)
    if not isinstance(day, dict):
        day = None
    key = PREFIX + today
    rec = db.get(c, key)
    if not isinstance(rec, dict):
        rec = None
    if rec is None:
        # No decision before the parent's day record exists (its
        # flip is the measurement's input) or before 10:30 CT.
        if day is None or ds._ct_minutes(now) < LOOK_MIN:
            return summary
        rec = _decide(db, c, cfg, now, today, day, hours)
        summary["actions"].append("shadow_decided_" + rec["status"])
        db.put(c, key, rec)
    else:
        # Keep the morning class current with the parent's day.
        morning = _morning(day)
        if rec.get("morning") != morning:
            rec["morning"] = morning
            db.put(c, key, rec)
    if rec.get("status") == "pending_trigger":
        _monitor_trigger(db, c, now, rec, hours, summary)
        db.put(c, key, rec)
    elif rec.get("status") == "open":
        _monitor_exit(db, c, now, rec, hours, summary)
        db.put(c, key, rec)
    summary["status"] = rec.get("status") if rec else "pre_look"
    return summary
