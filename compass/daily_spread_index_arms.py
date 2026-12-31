"""Daily Spread QQQ and IWM SHADOW ARMS (registrations frozen
2026-12-30, Josh: "Register QQQ + IWM shadow arms, widths matched
to SPY by % of spot"; files/daily-spread-qqq-shadow-arm-
registration-2026-12-30.md and files/daily-spread-iwm-shadow-arm-
registration-2026-12-30.md).

The parent book (compass/daily_spread.py, registration frozen
2026-12-13) runs one SPY 3-wide vertical per day off the
TraderMatrix GEX flip. These arms race the instrument question
beside it: the parent's identical signal and mechanics on QQQ's
and IWM's OWN tmgex rows (the engine poller maintains tmgex:QQQ
and tmgex:IWM in the same shape and cadence as tmgex:SPY), with
the spread WIDTH matched to the parent's by percentage of spot:

    width = the listed strike-grid width closest to 0.41% of that
    morning's spot (the parent's 3 points on SPY ~ 0.41%); ties go
    to the smaller width. Recomputed every morning — a percentage
    rule, not a fixed point count. TP is 75% of the arm's own
    width; the stop is 0.50 x the arm's own debit; selection,
    dead zone (0.15% of the flip), trigger (a completed 5-minute
    close through the long strike, cutoff 14:00 CT), flip
    invalidation and the 14:55 CT hard exit are the parent's,
    unchanged. Size 2 contracts. No debit cap, as in the parent.

SHADOW ONLY — logging and paper scoring. These arms never trade
and never touch the parent book's records: each arm writes only
its own state rows (daily_spread:qqq_arm:* / daily_spread:iwm_arm:*)
and its own ledger, reads the parent's ledger read-only for the
head-to-head comparison, and queues behind the parent's existing
daily_spread flag. A pass on an arm's frozen verdict (>= 40 traded
days AND >= 8 weeks, net > 0, PF >= 1.20, both halves positive;
early flag -$1,500) is a proposal to Josh, nothing more.

POSTS (Josh, 2026-12-31 — "I'd like the alerts for QQQ and IWM
to go as well"): at selection each arm queues ONE morning plan
post into the parent's own push outbox, rendered by the parent's
format_message under the arm's own name. Same channel, same
DAILY_SPREAD_PUSH_ENABLED delivery gate as the parent's post —
the arms add no channel, no flag and no send path of their own,
and the post changes nothing about selection, booking or
scoring.

Reuse, stated plainly (the registrations name this divergence
risk): the parent's PURE limbs are reused unmodified — decide(),
pick_long_strike(), five_min_bars(), first_crossing(),
_fresh_quote(), compute_pnl(), _pf(), _verdict(). The parent's
SPY-bound helpers are NOT reused, because they are hardcoded to
SPY in ways that would silently corrupt an arm: spread_market()
clamps liquidation value to SPY's WIDTH (3.0), and _bars(),
_chain_contracts(), _resolve_symbols(), _strongest_magnet() and
_request_chain_refresh() all read/write SPY keys. This module
implements its own equivalents of those, parameterized by
instrument and the arm's own width, against the same rules. Any
future fix to the parent's mechanics must be mirrored here
deliberately.

Pricing basis: entries price at the spread mid off live quote
state rows, exits at the real liquidation value (long bid - short
ask) clamped to [0, own width] — the parent's basis, real quotes.
A price that cannot be sourced carries the parent's honest
fallback basis strings (last_known_quote / no_quote_worst_case),
never an invented quote.
"""
import logging
import time

from . import daily_spread as ds
from .market import number, session

log = logging.getLogger(__name__)

VERSIONS = {"QQQ": "daily-spread-qqq-arm-v1",
            "IWM": "daily-spread-iwm-arm-v1"}
SYMBOLS = tuple(VERSIONS)
WIDTH_PCT = 0.0041         # the parent's 3 points on SPY ~ 0.41%
TP_FRAC = 0.75             # TP at 75% of own width (parent fraction)
QTY = ds.QTY               # 2 contracts, as the parent
TERMINAL = ds.TERMINAL


def _prefix(sym):
    return "daily_spread:%s_arm:" % sym.lower()


def _day_prefix(sym):
    return _prefix(sym) + "day:"


def _ledger_key(sym):
    return _prefix(sym) + "ledger"


def _status_key(sym):
    return _prefix(sym) + "status"


def _scanned_key(sym):
    return _prefix(sym) + "scanned_at"


def _last_day_key(sym):
    return _prefix(sym) + "last_day"


# --------------------------------------------------------- width --

def width_for(strikes, spot, side, long_strike):
    """The frozen width rule: the listed strike-grid width closest
    to WIDTH_PCT x spot. Candidates are the distances from the long
    strike to the other listed strikes on the trade side; ties go
    to the smaller width. Returns (width, short_strike) or
    (None, None) when the grid offers no second strike."""
    strikes = sorted({s for s in (strikes or []) if s and s > 0})
    if side == "put":
        cands = [(long_strike - s, s) for s in strikes
                 if s < long_strike]
    else:
        cands = [(s - long_strike, s) for s in strikes
                 if s > long_strike]
    if not cands:
        return None, None
    target = WIDTH_PCT * spot
    width, short = min(cands, key=lambda t: (abs(t[0] - target), t[0]))
    return width, short


# ------------------------------------------------------------ bars --

def _bars(db, c, symbol):
    """Today-relevant 1-minute bars for `symbol`, ascending — the
    parent's _bars with the symbol parameterized (bar_window rows
    first, recent 'bar' events as fallback)."""
    out = []
    window = db.get(c, "bar_window:" + symbol, []) or []
    for row in window:
        try:
            ts, o, h, l, cl = row[0], row[1], row[2], row[3], row[4]
        except (IndexError, TypeError):
            continue
        if None in (ts, o, h, l, cl):
            continue
        out.append({"ts": ts, "o": o, "h": h, "l": l, "c": cl})
    if out:
        return sorted(out, key=lambda b: b["ts"])
    for r in db.recent(c, "bar", symbol, limit=800):
        p = r.get("payload") or {}
        if None in (r.get("ts"), p.get("o"), p.get("h"), p.get("l"),
                    p.get("c")):
            continue
        out.append({"ts": r["ts"], "o": p["o"], "h": p["h"],
                    "l": p["l"], "c": p["c"]})
    return sorted(out, key=lambda b: b["ts"])


# ----------------------------------------------------------- chain --

def _chain_contracts(db, c, symbol, expiry):
    try:
        chain = db.get(c, "chain:" + symbol) or {}
    except Exception:
        return []
    return [o for o in (chain.get("contracts") or [])
            if isinstance(o, dict) and o.get("expiry") == expiry]


def _resolve_symbols(db, c, symbol, rec):
    """Both legs' quote symbols from the arm's chain snapshot; falls
    back to the deterministic OCC build (the parent's build,
    symbol-parameterized). True when both are set."""
    if rec.get("long_symbol") and rec.get("short_symbol"):
        return True
    expiry = rec["expiry"]
    want = {(rec["long_strike"], rec["side"]),
            (rec["short_strike"], rec["side"])}
    found = {}
    for o in _chain_contracts(db, c, symbol, expiry):
        key = (number(o.get("strike")),
               str(o.get("type") or "").lower())
        if key in want and o.get("symbol"):
            found[key] = o["symbol"]
    ymd = expiry.replace("-", "")[2:]
    for strike, side in want:
        key = (strike, side)
        if key not in found:
            found[key] = "%s%s%s%s" % (
                symbol, ymd, "C" if side == "call" else "P",
                format(int(round(strike * 1000)), "08d"))
    rec["long_symbol"] = found.get((rec["long_strike"], rec["side"]))
    rec["short_symbol"] = found.get((rec["short_strike"], rec["side"]))
    return bool(rec["long_symbol"] and rec["short_symbol"])


def _spread_market(db, c, rec, width, now):
    """The parent's spread_market with the liquidation clamp set to
    the ARM's width (the parent's clamps to SPY's 3.0 and must not
    be reused). debit_mid is the booked entry basis;
    debit_ask_crossed the sensitivity line; liq the real
    liquidation value exits price on."""
    lq = ds._fresh_quote(db, c, rec.get("long_symbol"), now)
    sq = ds._fresh_quote(db, c, rec.get("short_symbol"), now)
    if not lq or not sq:
        return None
    debit_mid = (lq["bid"] + lq["ask"]) / 2 - (sq["bid"] + sq["ask"]) / 2
    if debit_mid <= 0:
        return None
    liq_raw = lq["bid"] - sq["ask"]
    return {"long": lq, "short": sq,
            "debit_mid": round(debit_mid, 4),
            "debit_ask_crossed": round(lq["ask"] - sq["bid"], 4),
            "liq": round(min(max(liq_raw, 0.0), width), 4),
            "liq_raw": round(liq_raw, 4)}


def _strongest_magnet(db, c, symbol, spot, side, now):
    """The parent's magnet read against apex:<symbol> — the plan's
    thesis, recorded as evidence, never a gate. None when the row
    carries no usable levels for this instrument."""
    try:
        apex = db.get(c, "apex:" + symbol) or {}
    except Exception:
        return None
    if now - (number(apex.get("received")) or 0) > ds.APEX_STALE_S:
        return None
    best = None
    for r in apex.get("levels") or []:
        if not isinstance(r, dict) or r.get("kind") != "apex":
            continue
        px, score = number(r.get("price")), number(r.get("score"))
        if px is None or score is None:
            continue
        if side == "put" and px >= spot:
            continue
        if side == "call" and px <= spot:
            continue
        rank = (score, -abs(px - spot))
        if best is None or rank > best[0]:
            best = (rank, {"price": px, "score": score})
    return best[1] if best else None


def _request_chain_refresh(db, c, symbol, now, expires_at):
    """The parent's rendezvous row, for the arm's own symbol: the
    pending chain lane serves it first and seeds quotes for the
    near-the-money contracts this arm trades."""
    db.put(c, "chain_refresh_request:" + symbol, {
        "symbol": symbol, "priority": 100, "at": now,
        "reason": "daily_spread_arm_quote", "chain_age_seconds": None,
        "expires_at": expires_at})


# --------------------------------------------------------- selection --

def _base_record(sym, today, now):
    return {"date": today, "version": VERSIONS[sym], "arm": sym,
            "underlying": sym, "selected_at": now,
            "status": "pending_trigger", "side": None,
            "expiry": today}


def _try_selection(db, c, cfg, now, today, sym):
    """One selection attempt for one arm, mirroring the parent's:
    (record, definitive) — a stale GEX snapshot is not definitive
    and the caller retries inside the selection window."""
    gex = db.get(c, "tmgex:" + sym, {}) or {}
    received = number(gex.get("received")) or 0
    spot, flip = number(gex.get("spot")), number(gex.get("flip_src"))
    if not gex or now - received > ds.GEX_STALE_S or spot is None \
            or flip is None:
        return None, False
    rec = _base_record(sym, today, now)
    rec.update({"spot": spot, "flip": flip,
                "total_gex": number(gex.get("total_gex")),
                "gex_bias": gex.get("bias"),
                "gex_received": received,
                "gex_source_ts": gex.get("source_ts")})
    side, reason = ds.decide(spot, flip)
    if side is None:
        rec.update({"status": "no_trade", "reason": reason})
        return rec, True
    rec["side"] = side
    contracts = _chain_contracts(db, c, sym, today)
    strikes = [number(o.get("strike")) for o in contracts
               if str(o.get("type") or "").lower() == side]
    long_strike = ds.pick_long_strike(strikes, spot, side)
    width, short_strike = width_for(strikes, spot, side, long_strike)
    if width is None:
        # No second listed strike on the trade side: the plan
        # cannot be built on this grid today.
        rec.update({"status": "no_trade", "reason": "no_grid"})
        return rec, True
    rec["long_strike"] = long_strike
    rec["short_strike"] = short_strike
    rec["width"] = width
    rec["width_target"] = round(WIDTH_PCT * spot, 4)
    rec["tp_value"] = round(TP_FRAC * width, 4)
    rec["trigger"] = long_strike
    rec["magnet"] = _strongest_magnet(db, c, sym, spot, side, now)
    _resolve_symbols(db, c, sym, rec)
    market = _spread_market(db, c, rec, width, now)
    rec["debit_est"] = market["debit_mid"] if market else None
    rec["bars_after"] = now
    _request_chain_refresh(db, c, sym, now, now + 3600)
    return rec, True


def _arm_plan_payload(rec):
    """The arm's morning-post payload, mirroring the parent's
    _plan_payload field for field where the plan carries it (the
    arm's width and TP ride along — they vary by arm where the
    parent's are constants). The parent's format_message renders
    the 'arm_morning' type; delivery is the parent's drainer
    under the same gate as the parent's own post."""
    return {"type": "arm_morning", "arm": rec["arm"],
            "date": rec["date"], "at": rec["selected_at"],
            "plan": None if rec["status"] == "no_trade" else {
                "side": rec["side"], "long": rec["long_strike"],
                "short": rec["short_strike"],
                "width": rec["width"], "tp": rec["tp_value"],
                "debit": rec.get("debit_est"),
                "trigger": rec["trigger"], "flip": rec["flip"],
                "spot": rec["spot"],
                "total_gex": rec.get("total_gex"),
                "magnet": rec.get("magnet")},
            "no_trade_reason": rec.get("reason")
            if rec["status"] == "no_trade" else None,
            "spot": rec.get("spot"), "flip": rec.get("flip")}


# ------------------------------------------------------------ ledger --

def _ledger(db, c, sym):
    led = db.get(c, _ledger_key(sym))
    return led if isinstance(led, dict) and "trades" in led \
        else ds.empty_ledger()


def _pct_width(pnl, width):
    """P&L as % of width value — the frozen head-to-head unit:
    pnl / (width x $100 x 2 contracts) x 100."""
    if not width:
        return None
    return round(pnl / (width * ds.MULT * QTY) * 100, 2)


def _stamp_last_day(db, c, sym, rec):
    """The arm's own accounting line (its own key — the parent's
    last-day row is never written by an arm)."""
    status = rec["status"]
    if status == "closed":
        entry = {"date": rec["date"], "kind": "trade",
                 "label": {"tp": "TP", "stop": "stop",
                           "invalidation": "invalidation",
                           "hard_exit": "EOD exit",
                           "hard_exit_missed": "EOD exit (late)"}.get(
                               rec["exit"]["reason"],
                               rec["exit"]["reason"]),
                 "pnl": rec["exit"]["pnl"]}
    elif status == "expired_no_trigger":
        entry = {"date": rec["date"], "kind": "no_fill",
                 "label": "no fill (trigger never printed)",
                 "pnl": None}
    elif status == "data_gap":
        entry = {"date": rec["date"], "kind": "no_fill",
                 "label": "no fill (trigger unpriced — data gap)",
                 "pnl": None}
    else:
        entry = {"date": rec["date"], "kind": "no_trade",
                 "label": "no trade (%s)" % rec.get("reason", "—"),
                 "pnl": None}
    db.put(c, _last_day_key(sym), entry)


def _close_position(db, c, now, sym, rec, reason, exit_value, basis):
    debit = rec["entry"]["debit"]
    pnl = ds.compute_pnl(exit_value, debit)
    pnl_ask = ds.compute_pnl(exit_value,
                             rec["entry"]["debit_ask_crossed"])
    rec["status"] = "closed"
    rec["exit"] = {"reason": reason, "value": exit_value,
                   "basis": basis, "at": now, "pnl": pnl,
                   "pnl_ask_crossed": pnl_ask}
    led = _ledger(db, c, sym)
    led["trades"] += 1
    if pnl > 0:
        led["wins"] += 1
        led["gross_profit"] = round((led["gross_profit"] or 0) + pnl, 2)
    elif pnl < 0:
        led["losses"] += 1
        led["gross_loss"] = round((led["gross_loss"] or 0) + pnl, 2)
    led["net"] = round((led["net"] or 0) + pnl, 2)
    led["net_ask_crossed"] = round((led["net_ask_crossed"] or 0)
                                   + pnl_ask, 2)
    if not led.get("first_trade_date"):
        led["first_trade_date"] = rec["date"]
    hist = led.get("history") or []
    hist.append({"date": rec["date"], "pnl": pnl, "reason": reason,
                 "width": rec.get("width"),
                 "pnl_pct_width": _pct_width(pnl, rec.get("width"))})
    led["history"] = hist
    db.put(c, _ledger_key(sym), led)
    _stamp_last_day(db, c, sym, rec)
    return pnl


# ------------------------------------------------------- position mgmt --

def _monitor_trigger(db, c, now, sym, rec, hours, summary):
    """The parent's trigger mechanics on the arm's own bars, chain
    and quotes — no ledger writes, no posts."""
    _resolve_symbols(db, c, sym, rec)
    bars5 = ds.five_min_bars(_bars(db, c, sym), hours[0], hours[1],
                             now)
    if not rec.get("trigger_bar_end"):
        bar = ds.first_crossing(bars5, rec["side"], rec["trigger"],
                                rec.get("bars_after",
                                        rec["selected_at"]))
        if bar:
            rec["trigger_bar_end"] = bar["end"]
            rec["trigger_close"] = bar["c"]
            rec["triggered_at"] = now
            summary["actions"].append("triggered")
    if rec.get("trigger_bar_end"):
        market = _spread_market(db, c, rec, rec["width"], now)
        if market:
            rec["entry"] = {
                "debit": market["debit_mid"],
                "debit_ask_crossed": market["debit_ask_crossed"],
                "at": now,
                "trigger_bar_end": rec["trigger_bar_end"],
                "trigger_close": rec["trigger_close"],
                "long_quote": market["long"],
                "short_quote": market["short"]}
            rec["status"] = "open"
            rec["last_liq"] = market["liq"]
            rec["last_liq_ts"] = now
            rec["exit_bars_after"] = max(
                b["end"] for b in bars5) if bars5 \
                else rec["trigger_bar_end"]
            summary["actions"].append("filled")
            return
        if now - (rec.get("last_refresh_req") or 0) > 60:
            rec["last_refresh_req"] = now
            _request_chain_refresh(db, c, sym, now, now + 900)
    if ds._ct_minutes(now) >= ds.TRIGGER_CUTOFF_MIN:
        rec["status"] = "data_gap" if rec.get("trigger_bar_end") \
            else "expired_no_trigger"
        rec["ended_at"] = now
        _stamp_last_day(db, c, sym, rec)
        summary["actions"].append(rec["status"])


def _monitor_exit(db, c, now, sym, rec, hours, summary):
    """The parent's exit mechanics on the arm's record — same order
    (hard exit, invalidation, TP/stop), same bases, TP at 75% of
    the ARM's width."""
    entry = rec["entry"]
    market = _spread_market(db, c, rec, rec["width"], now)
    if market:
        rec["last_liq"] = market["liq"]
        rec["last_liq_ts"] = now
    liq = market["liq"] if market else None
    if ds._ct_minutes(now) >= ds.HARD_EXIT_MIN:
        if liq is not None:
            _close_position(db, c, now, sym, rec, "hard_exit", liq,
                            "fresh_quote")
        elif rec.get("last_liq") is not None:
            _close_position(db, c, now, sym, rec, "hard_exit",
                            rec["last_liq"], "last_known_quote")
        else:
            _close_position(db, c, now, sym, rec, "hard_exit", 0.0,
                            "no_quote_worst_case")
        summary["actions"].append("hard_exit")
        return
    bars5 = ds.five_min_bars(_bars(db, c, sym), hours[0], hours[1],
                             now)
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
        _close_position(db, c, now, sym, rec, "invalidation", value,
                        basis)
        summary["actions"].append("invalidation")
        return
    if liq is not None:
        if liq >= rec["tp_value"]:
            _close_position(db, c, now, sym, rec, "tp", liq,
                            "fresh_quote")
            summary["actions"].append("tp")
        elif liq <= ds.STOP_FRAC * entry["debit"]:
            _close_position(db, c, now, sym, rec, "stop", liq,
                            "fresh_quote")
            summary["actions"].append("stop")


def _close_orphans(db, c, now, sym, today, summary):
    """The parent's orphan convention, on the arm's own prefix: a
    prior day left non-terminal closes before today's selection so
    the arm's ledger never strands."""
    for key, rec in db.prefix(c, _day_prefix(sym)).items():
        if not isinstance(rec, dict) or rec.get("date") == today:
            continue
        if rec.get("status") == "open":
            value = rec.get("last_liq")
            _close_position(db, c, now, sym, rec, "hard_exit_missed",
                            value if value is not None else 0.0,
                            "orphan_last_known" if value is not None
                            else "no_quote_worst_case")
            db.put(c, key, rec)
            summary["actions"].append("orphan_closed")
        elif rec.get("status") == "pending_trigger":
            rec["status"] = "expired_no_trigger"
            rec["ended_at"] = now
            _stamp_last_day(db, c, sym, rec)
            db.put(c, key, rec)
            summary["actions"].append("orphan_expired")


# -------------------------------------------------------------- export --

def export_arm(db, c, sym, since=None, until=None, after_date=None,
               limit=100):
    """Date-cursor-paged RAW arm day-record reads, the sibling of
    daily_spread.export_days, served by the same admin
    daily-spread-export endpoint in its 'index_arms' section. Rows
    exactly as stored; the frozen verdict and head-to-head rules
    are the CALLER's to apply. Read-only."""
    prefix = _day_prefix(sym)
    try:
        records = db.prefix(c, prefix)
    except Exception:
        records = {}
    rows = []
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        date = rec.get("date") or key[len(prefix):]
        if since is not None and date < since:
            continue
        if until is not None and date > until:
            continue
        rows.append((date, rec))
    rows.sort(key=lambda t: t[0])
    if after_date is not None:
        rows = [t for t in rows if t[0] > after_date]
    return [rec for _, rec in rows[:limit]]


def arm_snapshot(db, c, sym, today=None):
    """The arm's stored ledger exactly as kept, plus its PF and
    (when a date is supplied) its frozen-verdict block — the same
    _verdict the parent's status row carries. Read-only."""
    led = _ledger(db, c, sym)
    out = {"ledger": led, "pf": ds._pf(led)}
    if today:
        out["verdict"] = ds._verdict(led, today)
    return out


def head_to_head(db, c, sym):
    """The frozen comparison basis (registrations, 2026-12-30):
    each arm traded day paired with the parent SPY book's result
    on the SAME date, in dollars at 2 contracts AND in % of width
    value (pnl / (width x $100 x 2) x 100; the parent's width is
    its fixed 3.0). Read-only: the parent ledger is read, never
    written."""
    arm_hist = {h["date"]: h
                for h in _ledger(db, c, sym).get("history") or []}
    par_hist = {h["date"]: h
                for h in ds._ledger(db, c).get("history") or []}
    days = []
    for date in sorted(set(arm_hist) & set(par_hist)):
        a, p = arm_hist[date], par_hist[date]
        days.append({
            "date": date, "arm_pnl": a["pnl"],
            "parent_pnl": p["pnl"], "arm_width": a.get("width"),
            "arm_pct_width": a.get("pnl_pct_width"),
            "parent_pct_width": _pct_width(p["pnl"], ds.WIDTH)})
    return {"symbol": sym, "matched_days": len(days), "days": days,
            "arm_only_days": len(set(arm_hist) - set(par_hist)),
            "parent_only_days": len(set(par_hist) - set(arm_hist)),
            "arm_net_matched": round(
                sum(d["arm_pnl"] for d in days), 2),
            "parent_net_matched": round(
                sum(d["parent_pnl"] for d in days), 2),
            "arm_pct_width_matched": round(
                sum(d["arm_pct_width"] or 0 for d in days), 2),
            "parent_pct_width_matched": round(
                sum(d["parent_pct_width"] or 0 for d in days), 2)}


# ---------------------------------------------------------------- scan --

def scan_arm(db, c, cfg, now, sym):
    """One arm's engine unit: selection, trigger and exit
    monitoring, own ledger. Runs inside the caller's transaction
    (the engine gives each arm its own unit, so one arm's failure
    rolls back that arm alone). Writes ONLY the arm's own rows,
    plus the arm's morning plan post into the parent's shared
    push outbox at selection; no sends happen here — the
    parent's drainer delivers under its gate."""
    now = now or time.time()
    if not getattr(cfg, "daily_spread", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, _scanned_key(sym), 0) or 0) < ds.SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, _scanned_key(sym), now)
    today = ds._ct_day(now)
    summary = {"ran": True, "arm": sym, "date": today, "actions": []}
    hours = session(today)
    if not hours:
        db.put(c, _status_key(sym), {
            "at": now, "date": today, "enabled": True,
            "arm": sym, "version": VERSIONS[sym],
            "today_status": "no_session"})
        return summary
    _close_orphans(db, c, now, sym, today, summary)
    key = _day_prefix(sym) + today
    rec = db.get(c, key)
    if not isinstance(rec, dict):
        rec = None
    mins = ds._ct_minutes(now)
    if rec is None and mins >= ds.SELECT_MIN:
        if mins < ds.SELECT_CUTOFF_MIN:
            rec, definitive = _try_selection(db, c, cfg, now, today,
                                             sym)
            if not definitive:
                summary["actions"].append("selection_waiting_data")
                rec = None
        else:
            rec = _base_record(sym, today, now)
            rec.update({"status": "no_trade",
                        "reason": "selection_window_missed"})
            summary["actions"].append("selection_window_missed")
        if rec is not None:
            if rec.get("status") == "no_trade":
                _stamp_last_day(db, c, sym, rec)
            db.put(c, key, rec)
            # The parent's point in its own flow: the morning plan
            # post queues to the parent's outbox the moment the
            # selection finalizes (trade and no-trade days alike).
            ds._queue_post(db, c, "arm_morning_" + sym.lower(),
                           today, _arm_plan_payload(rec), now)
            summary["actions"].append("morning_post")
    if rec is not None and rec.get("status") == "pending_trigger":
        _monitor_trigger(db, c, now, sym, rec, hours, summary)
        db.put(c, key, rec)
    elif rec is not None and rec.get("status") == "open":
        _monitor_exit(db, c, now, sym, rec, hours, summary)
        db.put(c, key, rec)
    led = _ledger(db, c, sym)
    db.put(c, _status_key(sym), {
        "at": now, "date": today, "enabled": True, "arm": sym,
        "version": VERSIONS[sym],
        "today_status": rec.get("status") if rec else "pre_selection",
        "today": ({k: rec.get(k) for k in
                   ("side", "long_strike", "short_strike", "width",
                    "tp_value", "trigger", "flip", "spot", "reason")}
                  if rec else None),
        "ledger": {"trades": led["trades"], "wins": led["wins"],
                   "losses": led["losses"], "net": led["net"],
                   "pf": ds._pf(led),
                   "net_ask_crossed": led["net_ask_crossed"]},
        "verdict": ds._verdict(led, today),
        "actions": summary["actions"]})
    summary["status"] = rec.get("status") if rec else "pre_selection"
    return summary


def scan(db, c, cfg, now=None):
    """Both arms in one call (tests and manual runs; the engine
    wires each arm as its own unit via scan_arm)."""
    now = now or time.time()
    return {sym: scan_arm(db, c, cfg, now, sym) for sym in SYMBOLS}
