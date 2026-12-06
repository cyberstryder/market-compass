"""Call–Put IV-Spread Selection — SHADOW forward accrual (2026-12-06).

Survey Candidate 4 (files/swing-techniques-survey-2026-12-06.md),
frozen in files/iv-spread-forward-registration-2026-12-06.md.
The chain archive only reaches back to 2026-10-26, so no honest
backtest verdict exists — this book IS the test: a forward accrual
on forward-accruing chain_open snapshots, started at arming with
no backfill, ever.

The signal (Cremers & Weinbaum 2010, level form; An et al. 2014
monthly form): matched call/put pairs at the same strike and
expiry should carry the same IV under put-call parity; a name
whose calls are systematically richer than its puts is being
leaned on by informed flow. Per name, from the sort session's
chain_open snapshot: the open-interest-weighted mean of
(iv_call - iv_put) over matched pairs. Monthly sort over the
162-name list; top quintile LONG, bottom quintile SHORT; entry at
the sort session's close; exit 20 sessions later; scored on the
signed SPY-relative return at the house $10k-notional convention.

Measurement only — shadow records under `shadow:iv-spread-`,
placebo baskets under `shadow:iv-spread-placebo-`, cohort markers
and the status row under `iv_spread:*`. No alerts, no paper
trades, no live sends, no options pricing. Data gaps are counted,
never dropped, and excluded from PF (house rule). The scorer is
gated by cfg.iv_spread_shadow (env IV_SPREAD_ENABLED, default
OFF): it arms only with the registration frozen and the build
production-verified. The first eligible cohort is the first
monthly sort session strictly after the arming date recorded in
the status row — December 2026's sort is never used.
"""
import math
import random
import time
from bisect import bisect_left
from datetime import date as _date
from datetime import timedelta

from .live_combo_scorecard import combo_stats
from .market import day as _day, number
from .swings_c2 import daily_series, master_sessions

PREFIX = "shadow:iv-spread-"
PLACEBO_PREFIX = "shadow:iv-spread-placebo-"
COHORT_PREFIX = "iv_spread:cohort:"
STATUS_KEY = "iv_spread:status"
SCANNED_KEY = "iv_spread:scanned_at"
SCAN_THROTTLE = 120

# Frozen at registration (2026-12-06). Do not tune.
HOLD_SESSIONS = 20
EARNINGS_WINDOW_SESSIONS = 5
MIN_PAIRS = 5
NOTIONAL = 10000.0
PLACEBO_DRAWS = 25
EXIT_GRACE_SESSIONS = 5
VERDICT_MIN_COHORTS = 12
VERDICT_MIN_SCORED = 500
VERDICT_MIN_PF = 1.20
VERDICT_MIN_T = 2.0
EARLY_FLAG_NET = -20000.0
EARLY_FLAG_MIN_COHORTS = 3


def _num(v):
    n = number(v)
    return n


# ------------------------------------------------------------ signal --

def iv_spread_signal(payload):
    """OI-weighted call-minus-put IV spread over matched pairs in a
    chain_open payload. Pure. Returns {'signal', 'pairs',
    'oi_weight'} or None when the payload cannot support the signal
    (< MIN_PAIRS weighted pairs)."""
    if not isinstance(payload, dict):
        return None
    contracts = payload.get("contracts") or []
    pairs = {}
    for o in contracts:
        if not isinstance(o, dict):
            continue
        expiry = o.get("expiry")
        strike = _num(o.get("strike"))
        iv = _num(o.get("iv"))
        typ = str(o.get("type") or "").lower()
        if not expiry or strike is None or iv is None or iv <= 0:
            continue
        if typ not in ("call", "put"):
            continue
        oi = _num(o.get("oi")) or 0.0
        slot = pairs.setdefault((str(expiry), strike), {})
        slot[typ] = (iv, oi)
    num = 0.0
    den = 0.0
    n = 0
    for slot in pairs.values():
        if "call" not in slot or "put" not in slot:
            continue
        w = slot["call"][1] + slot["put"][1]
        if w <= 0:
            continue
        num += w * (slot["call"][0] - slot["put"][0])
        den += w
        n += 1
    if n < MIN_PAIRS or den <= 0:
        return None
    return {"signal": num / den, "pairs": n, "oi_weight": den}


def quintiles(ranked):
    """ranked: [(symbol, signal)] descending. Returns (longs,
    shorts) symbol lists of floor(n/5) each (empty when < 5)."""
    k = len(ranked) // 5
    if k <= 0:
        return [], []
    syms = [s for s, _ in ranked]
    return syms[:k], syms[-k:]


def placebo_draw(eligible, k, cohort, draw_idx):
    """One deterministic placebo basket: 2k names sampled without
    replacement from the eligible pool (first k long, rest short),
    seeded from the cohort + draw index so the draw is frozen."""
    rng = random.Random(f"iv-spread-placebo:{cohort}:{draw_idx}")
    picks = rng.sample(list(eligible), 2 * k)
    return picks[:k], picks[k:]


def signed_rel_pnl(side, entry, exit_close, spy_entry, spy_exit):
    """Signed SPY-relative return fraction and $ P&L at NOTIONAL.
    Pure; None when any price is unusable."""
    if not entry or not exit_close or not spy_entry or not spy_exit:
        return None
    if entry <= 0 or spy_entry <= 0:
        return None
    rel = (exit_close / entry - 1.0) - (spy_exit / spy_entry - 1.0)
    if side == "short":
        rel = -rel
    return rel, rel * NOTIONAL


# ------------------------------------------------------------- store --

def universe_symbols():
    """The 162-name list (compass/watchlist.txt via universe.py)."""
    try:
        from .universe import saved_watchlist
        names = saved_watchlist()
        return [str(s).upper() for s in names if s]
    except Exception:
        return []


def _chain_open_payload(db, c, symbol, date_str, now):
    """The chain_open archive payload for `symbol` dated exactly
    `date_str` (the trend_day / overnight_omc export pattern). None
    when the snapshot has not landed or carries no such payload."""
    try:
        after = 0
        while True:
            rows = db.export_events(c, "chain_open", symbol=symbol,
                                    since=now - 100 * 86400,
                                    after_id=after, limit=200)
            if not rows:
                return None
            for r in rows:
                payload = r.get("payload") if isinstance(r, dict) else None
                if isinstance(payload, dict) \
                        and (payload.get("date") or "") == date_str:
                    return payload
                after = r["id"]
            if len(rows) < 200:
                return None
    except Exception:
        return None


def _closes_by_date(db, c, symbol, sessions):
    """{session_date: close} from the stored daily bars."""
    out = {}
    try:
        for b in daily_series(db, c, symbol, sessions):
            out[b["date"]] = b["c"]
    except Exception:
        pass
    return out


def _earnings_exclusions(db, c, sessions, sort_date):
    """(excluded_symbols, coverage): names with a stored earnings
    print within +/-EARNINGS_WINDOW_SESSIONS sessions of the sort
    session, from the intel:earnings:* full-calendar copies (the
    OMC S10 union pattern). Coverage is False when no row in the
    surrounding calendar window carries the full-calendar field."""
    sort_idx = bisect_left(sessions, sort_date)
    if sort_idx >= len(sessions) or sessions[sort_idx] != sort_date:
        return set(), False
    excluded = set()
    coverage = False
    d0 = _date.fromisoformat(sort_date) - timedelta(days=14)
    d1 = _date.fromisoformat(sort_date) + timedelta(days=14)
    d = d0
    while d <= d1:
        row = None
        try:
            row = db.get(c, f"intel:earnings:{d.isoformat()}")
        except Exception:
            row = None
        if isinstance(row, dict) and "all_earnings" in row:
            coverage = True
            for ev in row.get("all_earnings") or []:
                if not isinstance(ev, dict):
                    continue
                sym = str(ev.get("symbol") or "").upper()
                edate = str(ev.get("date") or "")
                if not sym or not edate:
                    continue
                i = bisect_left(sessions, edate)
                dists = []
                if i < len(sessions):
                    dists.append(abs(i - sort_idx))
                if i > 0:
                    dists.append(abs(i - 1 - sort_idx))
                if dists and min(dists) <= EARNINGS_WINDOW_SESSIONS:
                    excluded.add(sym)
        d += timedelta(days=1)
    return excluded, coverage


# ---------------------------------------------------------- formation --

def form_cohort(db, c, cfg, now, sessions, armed_date):
    """Form the cohort for one month (the month of `sessions`'
    latest month not yet formed and eligible). Returns a summary
    dict or None when nothing is due. Date-pinned: signals and
    entries always read the sort session's own snapshot and close,
    whenever this pass runs."""
    today = _day(now)
    months = []
    for d in sessions:
        m = d[:7]
        if not months or months[-1] != m:
            months.append(m)
    for month in months:
        sort_date = next(d for d in sessions if d[:7] == month)
        if sort_date <= armed_date or sort_date > today:
            continue
        if db.get(c, COHORT_PREFIX + month):
            continue
        return _form_one(db, c, now, sessions, month, sort_date)
    return None


def _form_one(db, c, now, sessions, month, sort_date):
    closes_cache = {}

    def closes(sym):
        if sym not in closes_cache:
            closes_cache[sym] = _closes_by_date(db, c, sym, sessions)
        return closes_cache[sym]

    spy_entry = closes("SPY").get(sort_date)
    excluded, coverage = _earnings_exclusions(db, c, sessions, sort_date)
    ranked = []
    ineligible = {}
    for sym in universe_symbols():
        payload = _chain_open_payload(db, c, sym, sort_date, now)
        if payload is None:
            ineligible[sym] = "no_snapshot"
            continue
        sig = iv_spread_signal(payload)
        if sig is None:
            ineligible[sym] = "no_signal"
            continue
        if sym in excluded:
            ineligible[sym] = "earnings_window"
            continue
        ranked.append((sym, sig))
    ranked.sort(key=lambda t: t[1]["signal"], reverse=True)
    longs, shorts = quintiles([(s, g["signal"]) for s, g in ranked])
    marker = {"month": month, "sort_date": sort_date, "formed_at": now,
              "eligible": len(ranked), "ineligible": ineligible,
              "earnings_excluded": sorted(excluded),
              "earnings_coverage": coverage,
              "k": len(longs), "longs": longs, "shorts": shorts}
    if spy_entry is None:
        marker["status"] = "data_gap"
        marker["reason"] = "spy_entry_missing"
        db.put(c, COHORT_PREFIX + month, marker)
        return marker
    if not longs:
        marker["status"] = "no_cohort"
        marker["reason"] = "too_few_eligible"
        db.put(c, COHORT_PREFIX + month, marker)
        return marker
    marker["status"] = "formed"
    db.put(c, COHORT_PREFIX + month, marker)
    sig_by_sym = {s: g for s, g in ranked}
    for side, syms in (("long", longs), ("short", shorts)):
        for sym in syms:
            entry = closes(sym).get(sort_date)
            rec = {"underlying": sym, "cohort": month,
                   "sort_date": sort_date, "entry_date": sort_date,
                   "side": side,
                   "signal": sig_by_sym[sym]["signal"],
                   "pairs": sig_by_sym[sym]["pairs"],
                   "oi_weight": sig_by_sym[sym]["oi_weight"],
                   "earnings_coverage": coverage,
                   "opened_at": now}
            if entry is None:
                rec.update({"status": "closed", "data_gap": True,
                            "reason": "no_entry_bar"})
            else:
                rec.update({"status": "open", "entry_close": entry,
                            "spy_entry_close": spy_entry})
            db.put(c, PREFIX + f"{month}-{sym}", rec)
    pool = [s for s, _ in ranked]
    for i in range(PLACEBO_DRAWS):
        pl, ps = placebo_draw(pool, len(longs), month, i)
        positions = []
        n_gap = 0
        for side, syms in (("long", pl), ("short", ps)):
            for sym in syms:
                entry = closes(sym).get(sort_date)
                if entry is None:
                    n_gap += 1
                    continue
                positions.append({"symbol": sym, "side": side,
                                  "entry_close": entry})
        db.put(c, PLACEBO_PREFIX + f"{month}-{i:02d}",
               {"cohort": month, "draw": i, "sort_date": sort_date,
                "entry_date": sort_date, "status": "open",
                "positions": positions, "n_entry_gap": n_gap,
                "spy_entry_close": spy_entry, "opened_at": now})
    return marker


# ------------------------------------------------------------- update --

def _exit_close(closes_map, sessions, entry_date, today_idx):
    """(exit_date, close, fallback) once the frozen exit session has
    arrived; ('pending', None, False) before it; ('gap', None,
    False) when the exit bar is still missing past the grace
    window."""
    try:
        i = sessions.index(entry_date)
    except ValueError:
        return "gap", None, False
    if i + HOLD_SESSIONS >= len(sessions):
        return "pending", None, False
    exit_date = sessions[i + HOLD_SESSIONS]
    if exit_date in closes_map:
        return exit_date, closes_map[exit_date], False
    # Last available close on/before the exit session, after entry.
    cands = [d for d in closes_map if entry_date < d <= exit_date]
    if cands:
        d = max(cands)
        return d, closes_map[d], True
    if today_idx - (i + HOLD_SESSIONS) >= EXIT_GRACE_SESSIONS:
        return "gap", None, False
    return "pending", None, False


def update(db, c, now):
    """Score open positions and placebo baskets whose frozen exit
    session has arrived. Returns the number closed this pass."""
    sessions = master_sessions(now)
    if not sessions:
        return 0
    today = _day(now)
    if sessions[-1] > today:
        sessions = [d for d in sessions if d <= today]
    if not sessions:
        return 0
    today_idx = len(sessions) - 1
    spy_closes = _closes_by_date(db, c, "SPY", sessions)
    closed = 0
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    for key, rec in records.items():
        if key.startswith(PLACEBO_PREFIX):
            continue
        if not isinstance(rec, dict) or rec.get("status") != "open":
            continue
        closes_map = _closes_by_date(db, c, rec["underlying"], sessions)
        state, xclose, fallback = _exit_close(
            closes_map, sessions, rec["entry_date"], today_idx)
        if state == "pending":
            continue
        if state == "gap":
            rec.update({"status": "closed", "data_gap": True,
                        "reason": "exit_bar_missing", "closed_at": now})
            db.put(c, key, rec)
            closed += 1
            continue
        spy_exit = spy_closes.get(state)
        if spy_exit is None:
            cands = [d for d in spy_closes
                     if rec["entry_date"] < d <= sessions[
                         sessions.index(rec["entry_date"])
                         + HOLD_SESSIONS]]
            if cands:
                spy_exit = spy_closes[max(cands)]
        if spy_exit is None:
            if today_idx - (sessions.index(rec["entry_date"])
                            + HOLD_SESSIONS) >= EXIT_GRACE_SESSIONS:
                rec.update({"status": "closed", "data_gap": True,
                            "reason": "spy_exit_missing",
                            "closed_at": now})
                db.put(c, key, rec)
                closed += 1
            continue
        got = signed_rel_pnl(rec["side"], rec["entry_close"], xclose,
                             rec["spy_entry_close"], spy_exit)
        if got is None:
            rec.update({"status": "closed", "data_gap": True,
                        "reason": "bad_prices", "closed_at": now})
            db.put(c, key, rec)
            closed += 1
            continue
        rel, pnl = got
        rec.update({"status": "closed", "exit_date": state,
                    "exit_close": xclose, "spy_exit_close": spy_exit,
                    "exit_fallback": fallback, "rel": rel, "pnl": pnl,
                    "closed_at": now})
        db.put(c, key, rec)
        closed += 1
    try:
        baskets = db.prefix(c, PLACEBO_PREFIX)
    except Exception:
        baskets = {}
    for key, b in baskets.items():
        if not isinstance(b, dict) or b.get("status") != "open":
            continue
        entry_date = b["entry_date"]
        try:
            i = sessions.index(entry_date)
        except ValueError:
            continue
        if i + HOLD_SESSIONS >= len(sessions):
            continue
        exit_date = sessions[i + HOLD_SESSIONS]
        pnls, rels, n_gap = [], [], 0
        pending = False
        for pos in b.get("positions") or []:
            closes_map = _closes_by_date(db, c, pos["symbol"], sessions)
            state, xclose, _fb = _exit_close(
                closes_map, sessions, entry_date, today_idx)
            if state == "pending":
                pending = True
                break
            if state == "gap":
                n_gap += 1
                continue
            spy_exit = spy_closes.get(state)
            if spy_exit is None:
                n_gap += 1
                continue
            got = signed_rel_pnl(pos["side"], pos["entry_close"],
                                 xclose, b["spy_entry_close"], spy_exit)
            if got is None:
                n_gap += 1
                continue
            rels.append(got[0])
            pnls.append(got[1])
        if pending:
            continue
        if not pnls:
            b.update({"status": "closed", "data_gap": True,
                      "reason": "no_scoreable_positions",
                      "closed_at": now})
        else:
            b.update({"status": "closed", "exit_date": exit_date,
                      "net": round(sum(pnls), 2),
                      "mean_rel": sum(rels) / len(rels),
                      "n_scored": len(pnls), "n_gap": n_gap,
                      "closed_at": now})
        db.put(c, key, b)
        closed += 1
    return closed


# ---------------------------------------------------------- scorecard --

def _t_stat(values):
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    if var <= 0:
        return None
    return mean / (math.sqrt(var) / math.sqrt(n))


def _p95(values):
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


def scorecard(db, c, cfg=None):
    """Running read for this book alone: book stats on the frozen
    ruler, leg split, halves, placebo distribution, verdict
    progress against the frozen clock, and the early flag."""
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    totals = {"positions": 0, "open": 0, "data_gaps": 0}
    scored, longs, shorts, recent = [], [], [], []
    cohorts_scored = set()
    for key, rec in records.items():
        if key.startswith(PLACEBO_PREFIX):
            continue
        if not isinstance(rec, dict):
            continue
        totals["positions"] += 1
        if rec.get("status") == "open":
            totals["open"] += 1
        if rec.get("data_gap"):
            totals["data_gaps"] += 1
        elif rec.get("status") == "closed" \
                and _num(rec.get("pnl")) is not None:
            scored.append(rec)
            (longs if rec.get("side") == "long" else shorts).append(rec)
            if rec.get("cohort"):
                cohorts_scored.add(rec["cohort"])
        recent.append(rec)
    stats = combo_stats(scored)
    t = _t_stat([r["rel"] for r in scored if _num(r.get("rel")) is not None])
    by_exit = sorted(scored, key=lambda r: r.get("exit_date") or "")
    half = len(by_exit) // 2
    halves = {"first": combo_stats(by_exit[:half]),
              "second": combo_stats(by_exit[half:])}
    try:
        baskets = db.prefix(c, PLACEBO_PREFIX)
    except Exception:
        baskets = {}
    basket_nets = []
    baskets_open = 0
    for b in baskets.values():
        if not isinstance(b, dict):
            continue
        if b.get("status") == "open":
            baskets_open += 1
        elif b.get("status") == "closed" and not b.get("data_gap") \
                and _num(b.get("net")) is not None:
            basket_nets.append(b["net"])
    p95 = _p95(basket_nets)
    try:
        markers = db.prefix(c, COHORT_PREFIX)
    except Exception:
        markers = {}
    cohorts_formed = sum(1 for m in markers.values()
                         if isinstance(m, dict)
                         and m.get("status") == "formed")
    recent.sort(key=lambda r: r.get("entry_date") or "", reverse=True)
    early_flag = (len(cohorts_scored) >= EARLY_FLAG_MIN_COHORTS
                  and stats["net"] <= EARLY_FLAG_NET)
    return {
        "totals": totals,
        "book": stats,
        "t_stat": t,
        "halves": halves,
        "legs": {"long": combo_stats(longs),
                 "short": combo_stats(shorts)},
        "placebo": {"baskets_scored": len(basket_nets),
                    "baskets_open": baskets_open,
                    "mean_net": (round(sum(basket_nets) / len(basket_nets), 2)
                                 if basket_nets else None),
                    "p95_net": p95,
                    "real_net_above_p95": (p95 is not None
                                           and stats["net"] > p95)},
        "cohorts": {"formed": cohorts_formed,
                    "scored": len(cohorts_scored)},
        "verdict": {
            "bar": {"min_cohorts": VERDICT_MIN_COHORTS,
                    "min_scored": VERDICT_MIN_SCORED,
                    "min_pf": VERDICT_MIN_PF,
                    "min_t": VERDICT_MIN_T,
                    "placebo_p95": True},
            "cohorts_scored": len(cohorts_scored),
            "cohorts_needed": max(0, VERDICT_MIN_COHORTS
                                  - len(cohorts_scored)),
            "scored": stats["trades"],
            "scored_needed": max(0, VERDICT_MIN_SCORED - stats["trades"]),
            "pf_met": stats["pf"] is not None
                      and stats["pf"] >= VERDICT_MIN_PF,
            "t_met": t is not None and t >= VERDICT_MIN_T,
            "halves_met": (halves["first"]["net"] > 0
                           and halves["second"]["net"] > 0),
            "ready": (len(cohorts_scored) >= VERDICT_MIN_COHORTS
                      and stats["trades"] >= VERDICT_MIN_SCORED),
        },
        "early_flag": {"tripped": early_flag,
                       "net_floor": EARLY_FLAG_NET,
                       "min_cohorts": EARLY_FLAG_MIN_COHORTS},
        "recent": [{
            "underlying": r.get("underlying"),
            "cohort": r.get("cohort"),
            "side": r.get("side"),
            "signal": r.get("signal"),
            "entry_date": r.get("entry_date"),
            "exit_date": r.get("exit_date"),
            "rel": r.get("rel"),
            "pnl": r.get("pnl") if not r.get("data_gap") else None,
            "data_gap": bool(r.get("data_gap")),
            "status": r.get("status"),
        } for r in recent[:8]],
        "note": ("Measurement only — shadow positions on the "
                 "underlying, no alerts, no bookings, no options "
                 "priced. data_gap records are excluded from PF "
                 "(house rule). Verdict at >= 12 cohorts AND >= 500 "
                 "scored: net > 0, PF >= 1.20, both halves positive, "
                 "t >= 2.0, and net above the placebo baskets' 95th "
                 "percentile."),
    }


# The status row is the engine's attestation that the scan is
# live: the dashboard's own Config never carries IV_SPREAD_ENABLED
# (the flag is set on the engine service only), so the page must
# source `enabled` from the row, never from a local Config read.
STATUS_FRESH_S = 300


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
    """Production-verification surface: enablement, the arming date
    the scan recorded, cohort state, and the scorecard totals."""
    card = scorecard(db, c, cfg)
    last = {}
    try:
        last = db.get(c, STATUS_KEY, {}) or {}
    except Exception:
        last = {}
    return {
        "enabled": bool(getattr(cfg, "iv_spread_shadow", False)),
        "at": now,
        "last_eval_at": last.get("at"),
        "first_armed_date": last.get("first_armed_date"),
        "last_formation": last.get("last_formation"),
        "totals": card["totals"],
        "book": card["book"],
        "t_stat": card["t_stat"],
        "halves": card["halves"],
        "legs": card["legs"],
        "placebo": card["placebo"],
        "cohorts": card["cohorts"],
        "verdict": card["verdict"],
        "early_flag": card["early_flag"],
        "basis": ("Shadow evidence only: monthly call-put IV-spread "
                  "quintiles on the 162-name list, scored on "
                  "20-session SPY-relative underlying holds. No "
                  "trades, no alerts, no options priced."),
    }


# ---------------------------------------------------------------- scan --

def scan(db, c, cfg, now=None):
    """Throttled engine pass: record the arming date on first run,
    form any due cohort (date-pinned), score due exits, and write
    the status row every pass so the book's liveness is verifiable
    from the page."""
    now = now or time.time()
    if not getattr(cfg, "iv_spread_shadow", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, SCANNED_KEY, now)
    last = db.get(c, STATUS_KEY, {}) or {}
    armed_date = last.get("first_armed_date") or _day(now)
    sessions = master_sessions(now)
    formed = None
    try:
        formed = form_cohort(db, c, cfg, now, sessions, armed_date)
    except Exception:
        formed = None
    closed = update(db, c, now)
    db.put(c, STATUS_KEY, {
        "at": now, "date": _day(now), "enabled": True,
        "first_armed_date": armed_date,
        "last_formation": ({"month": formed.get("month"),
                            "status": formed.get("status")}
                           if formed else last.get("last_formation"))})
    return {"ran": True, "formed": bool(formed), "closed": closed}
