"""Daily Spread paper book (registration frozen 2026-12-13, Josh).

Our implementation of the daily SPY spread format LoR3zz publishes in
his Discord (his own paper record runs on approximated fills; this
book prices everything off live OPRA quotes, so its running total is
the stricter ruler). One SPY vertical debit spread per trading day:

- Selection ~09:35 CT from the TraderMatrix GEX snapshot the Dec-10
  poller maintains (tmgex:SPY — the vendor GEX product expressed in
  SPY space, the traded instrument's own levels; tmgex:SPX is the
  same snapshot in index points and is read only for the XSP
  information line). Spot vs the gamma flip decides direction; the
  flip is FROZEN at selection for the whole day. Spot within 0.15%
  of the flip is a no-trade day (dead zone).
- Structure: 3-wide, same-day expiry (0DTE), 2 contracts. Long
  strike = the listed strike at the trigger level (nearest strike
  at/inside spot at selection, on the trade side); short strike =
  long -/+ 3 points. Target thesis = strongest score magnet on the
  trade side (apex:SPY levels) — recorded as the "why", never a gate.
- Entry is conditional: a completed 5-minute SPY close beyond the
  trigger level, booked at the spread's mid off live quotes, with
  the ask-crossed debit recorded alongside as the sensitivity line.
  No trigger (or a trigger that never prices) by 14:00 CT = no trade.
- Exits price on the real liquidation value (long-leg bid minus
  short-leg ask): TP at >= $2.25, stop at <= 0.50 x entry debit,
  invalidation on a 5-min close back through the frozen flip, hard
  exit 14:55 CT. Nothing is ever held overnight.
- Posts go to the Spy-plays Discord webhook (DAILY_SPREAD_WEBHOOK_URL,
  engine env only — never in code or state) through this book's own
  durable outbox, drained outside the tick: one morning message —
  on a selection day, the plan in the TradingView companion script's
  box format (one labelled line per script input, then the trigger
  and invalidation in plain words, yesterday's result + running
  total below; PENDING TRIGGER until it fills); no-trade days keep
  the short form — then a fill post in the same plain style (the
  booked entry debit first, with the instruction to move it into
  the script's Est. Debit box — the stop runs off the entry debit,
  not the selection estimate) and exit posts as they happen.

TRACKING only — paper fills against quoted markets, no orders, no
sends. Flag: DAILY_SPREAD_ENABLED (default OFF). Verdict (frozen):
>=40 traded days AND >=8 weeks, net > 0, PF >= 1.20, both halves
positive; early flag at cumulative < -$1,500 (report only).
"""
import asyncio
import logging
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from .market import number, session
from .store import daily_spread_push_outbox as outbox, identity

log = logging.getLogger(__name__)
CT = ZoneInfo("America/Chicago")

VERSION = "daily-spread-v1"
UNDERLYING = "SPY"
QTY = 2
WIDTH = 3.0
MULT = 100
TP_VALUE = 2.25            # 75% of the 3-wide width, per registration
STOP_FRAC = 0.50           # stop at half the entry debit
DEAD_ZONE = 0.0015         # spot within 0.15% of the flip: no trade
SELECT_MIN = 9 * 60 + 35   # 09:35 CT, minutes after CT midnight
SELECT_CUTOFF_MIN = 11 * 60
TRIGGER_CUTOFF_MIN = 14 * 60        # 14:00 CT
HARD_EXIT_MIN = 14 * 60 + 55        # 14:55 CT
GEX_STALE_S = 900          # mirrors tm_gex.STALE_S
APEX_STALE_S = 1800
QUOTE_FRESH_S = 120        # mirrors zero_dte_paper's quote standard
SCAN_THROTTLE = 20
MAX_ATTEMPTS = 10
WEBHOOK_RE = r"https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_.-]+"

DAY_PREFIX = "daily_spread:day:"
LEDGER_KEY = "daily_spread:ledger"
STATUS_KEY = "daily_spread:status"
SCANNED_KEY = "daily_spread:scanned_at"
LAST_DAY_KEY = "daily_spread:last_day"
TERMINAL = ("closed", "no_trade", "expired_no_trigger", "data_gap")


# ------------------------------------------------------------- time --

def _ct(now):
    return datetime.fromtimestamp(now, CT)


def _ct_minutes(now):
    dt = _ct(now)
    return dt.hour * 60 + dt.minute


def _ct_day(now):
    """The book's trading day, anchored to Chicago — the same clock as
    the selection window. market.day() is the NEW YORK date: at 23:00
    CT it already reads tomorrow while CT minutes sit past the
    selection cutoff, which pre-locked 2026-12-14's record as a
    no_trade the night before its morning (first-morning diagnosis,
    2026-12-14). With the Chicago date, a day record can only be
    created on its own Chicago morning."""
    return _ct(now).date().isoformat()


def _ct_hhmm(ts):
    return _ct(ts).strftime("%H:%M") + " CT"


# ------------------------------------------------------------ money --

def _usd(v, cents=False):
    """Signed dollar string in his post format: +$3,213 / -$108."""
    if v is None:
        return "$—"
    if cents:
        return ("+$" if v > 0 else "-$" if v < 0 else "$") + \
            format(abs(v), ",.2f")
    return ("+$" if v > 0 else "-$" if v < 0 else "$") + \
        format(int(round(abs(v))), ",")


def _px(v):
    return "—" if v is None else format(v, ",.2f")


# ------------------------------------------------------------- bars --

def _bars(db, c):
    """Today-relevant SPY 1-minute bars, ascending [{ts,o,h,l,c}].

    Same two sources apex_magnet reads: the collectors' bar_window
    rows ([ts,o,h,l,c,v,...]) first, recent 'bar' events as fallback.
    """
    out = []
    window = db.get(c, "bar_window:" + UNDERLYING, []) or []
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
    for r in db.recent(c, "bar", UNDERLYING, limit=800):
        p = r.get("payload") or {}
        if None in (r.get("ts"), p.get("o"), p.get("h"), p.get("l"),
                    p.get("c")):
            continue
        out.append({"ts": r["ts"], "o": p["o"], "h": p["h"],
                    "l": p["l"], "c": p["c"]})
    return sorted(out, key=lambda b: b["ts"])


def five_min_bars(bars, open_ts, close_ts, now):
    """Aggregate 1-minute bars into completed 5-minute bars aligned
    to the session open. A bucket is returned only once its full
    5 minutes have elapsed (end <= now)."""
    buckets = {}
    for b in bars:
        if b["ts"] < open_ts or b["ts"] >= close_ts:
            continue
        start = open_ts + int((b["ts"] - open_ts) // 300) * 300
        cur = buckets.get(start)
        if cur is None:
            buckets[start] = {"start": start, "end": start + 300,
                              "o": b["o"], "h": b["h"], "l": b["l"],
                              "c": b["c"]}
        else:
            cur["h"] = max(cur["h"], b["h"])
            cur["l"] = min(cur["l"], b["l"])
            cur["c"] = b["c"]
    return [buckets[k] for k in sorted(buckets)
            if buckets[k]["end"] <= now]


def first_crossing(bars5, side, level, after_end):
    """First completed 5-min bar ending after `after_end` whose close
    is beyond `level` in the trade's direction (put: close < level;
    call: close > level). Used for both the entry trigger (level =
    trigger strike) and invalidation (level = frozen flip, direction
    reversed by the caller passing the opposite side)."""
    for b in bars5:
        if b["end"] <= after_end:
            continue
        if side == "put" and b["c"] < level:
            return b
        if side == "call" and b["c"] > level:
            return b
    return None


# ----------------------------------------------------------- quotes --

def _quote(db, c, symbol):
    """Quote row for an option symbol, tolerating the internal 'O:'
    prefix convention either way the chain spelled it."""
    if not symbol:
        return None
    q = db.get(c, "quote:" + symbol)
    if not q and not symbol.startswith("O:"):
        q = db.get(c, "quote:O:" + symbol)
    if not q and symbol.startswith("O:"):
        q = db.get(c, "quote:" + symbol[2:])
    return q if isinstance(q, dict) else None


def _fresh_quote(db, c, symbol, now, max_age=QUOTE_FRESH_S):
    q = _quote(db, c, symbol)
    if not q:
        return None
    bid, ask = number(q.get("bid")), number(q.get("ask"))
    ts = number(q.get("ts")) or 0
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return None
    if now - ts > max_age:
        return None
    return {"bid": bid, "ask": ask, "ts": ts}


def spread_market(db, c, rec, now):
    """The spread's market off both legs' fresh quotes, or None.

    debit_mid: (long mid - short mid) — the booked entry basis.
    debit_ask_crossed: (long ask - short bid) — the sensitivity line.
    liq: (long bid - short ask) — the real liquidation value exits
    price on, clamped to the spread's possible range [0, WIDTH]."""
    lq = _fresh_quote(db, c, rec.get("long_symbol"), now)
    sq = _fresh_quote(db, c, rec.get("short_symbol"), now)
    if not lq or not sq:
        return None
    debit_mid = (lq["bid"] + lq["ask"]) / 2 - (sq["bid"] + sq["ask"]) / 2
    if debit_mid <= 0:
        return None
    liq_raw = lq["bid"] - sq["ask"]
    return {"long": lq, "short": sq,
            "debit_mid": round(debit_mid, 4),
            "debit_ask_crossed": round(lq["ask"] - sq["bid"], 4),
            "liq": round(min(max(liq_raw, 0.0), WIDTH), 4),
            "liq_raw": round(liq_raw, 4)}


def _request_chain_refresh(db, c, now, expires_at):
    """The identical rendezvous row Engine.request_chain_refresh and
    trend_day write: the pending chain lane serves it first and
    seeds quotes for the near-the-money contracts this book trades."""
    db.put(c, "chain_refresh_request:" + UNDERLYING, {
        "symbol": UNDERLYING, "priority": 100, "at": now,
        "reason": "daily_spread_quote", "chain_age_seconds": None,
        "expires_at": expires_at})


# --------------------------------------------------------- selection --

def pick_long_strike(strikes, spot, side):
    """Nearest listed strike at/inside spot on the trade side:
    puts take the highest strike <= spot, calls the lowest >= spot.
    Falls back to the $1 grid when no chain strikes are available."""
    strikes = sorted(s for s in (strikes or []) if s and s > 0)
    if side == "put":
        inside = [s for s in strikes if s <= spot]
        return inside[-1] if inside else float(int(spot // 1))
    inside = [s for s in strikes if s >= spot]
    return inside[0] if inside else float(-(-spot // 1))


def decide(spot, flip):
    """Direction limb, pure: ('put'|'call'|None, reason)."""
    if spot is None or flip is None or spot <= 0 or flip <= 0:
        return None, "bad_levels"
    if abs(spot - flip) <= DEAD_ZONE * flip:
        return None, "dead_zone"
    return ("put" if spot < flip else "call"), None


def _chain_contracts(db, c, expiry):
    try:
        chain = db.get(c, "chain:" + UNDERLYING) or {}
    except Exception:
        return []
    return [o for o in (chain.get("contracts") or [])
            if isinstance(o, dict) and o.get("expiry") == expiry]


def _resolve_symbols(db, c, rec):
    """Resolve both legs' quote symbols from today's chain snapshot;
    falls back to the deterministic OCC build (SPY strikes are $1
    apart at these expiries). Returns True when both are set."""
    if rec.get("long_symbol") and rec.get("short_symbol"):
        return True
    expiry = rec["expiry"]
    want = {(rec["long_strike"], rec["side"]),
            (rec["short_strike"], rec["side"])}
    found = {}
    for o in _chain_contracts(db, c, expiry):
        key = (number(o.get("strike")),
               str(o.get("type") or "").lower())
        if key in want and o.get("symbol"):
            found[key] = o["symbol"]
    ymd = expiry.replace("-", "")[2:]
    for strike, side in want:
        key = (strike, side)
        if key not in found:
            found[key] = "SPY%s%s%s" % (
                ymd, "C" if side == "call" else "P",
                format(int(round(strike * 1000)), "08d"))
    rec["long_symbol"] = found.get((rec["long_strike"], rec["side"]))
    rec["short_symbol"] = found.get((rec["short_strike"], rec["side"]))
    return bool(rec["long_symbol"] and rec["short_symbol"])


def _strongest_magnet(db, c, spot, side, now):
    """Strongest apex score magnet on the trade side of spot from the
    apex:SPY levels (highest score; nearest wins ties), or None. The
    magnet is the plan's thesis, recorded as evidence — never a gate."""
    try:
        apex = db.get(c, "apex:" + UNDERLYING) or {}
    except Exception:
        return None
    if now - (number(apex.get("received")) or 0) > APEX_STALE_S:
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


def _xsp_line(db, c, side, now):
    """XSP equivalent strikes (information only, as in his posts):
    the same strike rule applied in SPX/10 space from tmgex:SPX."""
    row = db.get(c, "tmgex:SPX", {}) or {}
    if now - (number(row.get("received")) or 0) > GEX_STALE_S:
        return None
    spot = number(row.get("spot"))
    if not spot:
        return None
    level = spot / 10.0
    long_strike = pick_long_strike([], level, side)
    short_strike = long_strike - WIDTH if side == "put" \
        else long_strike + WIDTH
    return {"long": long_strike, "short": short_strike}


def _base_record(today, now):
    return {"date": today, "version": VERSION, "selected_at": now,
            "status": "pending_trigger", "side": None, "expiry": today}


def _try_selection(db, c, cfg, now, today):
    """One selection attempt. Returns (record, definitive): while the
    GEX snapshot is stale the attempt is not definitive — the caller
    retries on later passes inside the selection window instead of
    locking in a no-trade day on a transient vendor gap."""
    gex = db.get(c, "tmgex:" + UNDERLYING, {}) or {}
    received = number(gex.get("received")) or 0
    spot, flip = number(gex.get("spot")), number(gex.get("flip_src"))
    if not gex or now - received > GEX_STALE_S or spot is None \
            or flip is None:
        return None, False
    rec = _base_record(today, now)
    rec.update({"spot": spot, "flip": flip,
                "total_gex": number(gex.get("total_gex")),
                "gex_bias": gex.get("bias"),
                "gex_received": received,
                "gex_source_ts": gex.get("source_ts")})
    side, reason = decide(spot, flip)
    if side is None:
        rec.update({"status": "no_trade", "reason": reason})
        return rec, True
    rec["side"] = side
    contracts = _chain_contracts(db, c, today)
    strikes = [number(o.get("strike")) for o in contracts
               if str(o.get("type") or "").lower() == side]
    long_strike = pick_long_strike(strikes, spot, side)
    rec["long_strike"] = long_strike
    rec["short_strike"] = long_strike - WIDTH if side == "put" \
        else long_strike + WIDTH
    rec["trigger"] = long_strike
    rec["magnet"] = _strongest_magnet(db, c, spot, side, now)
    rec["xsp"] = _xsp_line(db, c, side, now)
    _resolve_symbols(db, c, rec)
    market = spread_market(db, c, rec, now)
    rec["debit_est"] = market["debit_mid"] if market else None
    rec["bars_after"] = now  # trigger bars must complete after selection
    _request_chain_refresh(db, c, now, now + 3600)
    return rec, True


# ------------------------------------------------------------ ledger --

def empty_ledger():
    return {"trades": 0, "wins": 0, "losses": 0, "net": 0.0,
            "gross_profit": 0.0, "gross_loss": 0.0,
            "net_ask_crossed": 0.0, "history": [],
            "first_trade_date": None}


def _ledger(db, c):
    led = db.get(c, LEDGER_KEY)
    return led if isinstance(led, dict) and "trades" in led \
        else empty_ledger()


def _pf(led):
    gl = abs(led.get("gross_loss") or 0)
    return round((led.get("gross_profit") or 0) / gl, 3) if gl > 0 \
        else None


def _verdict(led, today):
    hist = led.get("history") or []
    halves = None
    if len(hist) >= 2:
        mid = len(hist) // 2
        halves = [round(sum(h["pnl"] for h in hist[:mid]), 2),
                  round(sum(h["pnl"] for h in hist[mid:]), 2)]
    weeks = None
    if led.get("first_trade_date"):
        try:
            d0 = datetime.fromisoformat(led["first_trade_date"]).date()
            d1 = datetime.fromisoformat(today).date()
            weeks = round((d1 - d0).days / 7, 1)
        except ValueError:
            weeks = None
    return {"traded_days": led.get("trades", 0), "weeks": weeks,
            "net": round(led.get("net") or 0, 2), "pf": _pf(led),
            "halves": halves,
            "early_flag": (led.get("net") or 0) < -1500}


def _stamp_last_day(db, c, rec):
    """The accounting line the next morning's post leads with."""
    status = rec["status"]
    if status == "closed":
        entry = {"date": rec["date"], "kind": "trade",
                 "label": {"tp": "TP", "stop": "stop",
                           "invalidation": "invalidation",
                           "hard_exit": "EOD exit",
                           "hard_exit_missed": "EOD exit (late)"}.get(
                               rec["exit"]["reason"], rec["exit"]["reason"]),
                 "pnl": rec["exit"]["pnl"]}
    elif status == "expired_no_trigger":
        entry = {"date": rec["date"], "kind": "no_fill",
                 "label": "no fill (trigger never printed)", "pnl": None}
    elif status == "data_gap":
        entry = {"date": rec["date"], "kind": "no_fill",
                 "label": "no fill (trigger unpriced — data gap)",
                 "pnl": None}
    else:
        entry = {"date": rec["date"], "kind": "no_trade",
                 "label": "no trade (%s)" % rec.get("reason", "—"),
                 "pnl": None}
    db.put(c, LAST_DAY_KEY, entry)


# ------------------------------------------------------------- export --

def export_days(db, c, since=None, until=None, after_date=None,
                limit=100):
    """Date-cursor-paged RAW day-record reads for the admin
    daily-spread-export endpoint (2026-12-25, Josh: 'Build the
    path'). Until this endpoint, NO HTTP surface at any auth level
    served this book's rows: the records are state rows under
    DAY_PREFIX (not events), /api/state's snapshots exclude the
    prefix, and the engine-written STATUS_KEY carries only the
    current day's ledger summary — so the book's figures could never
    be recounted from its own records (blind spot documented
    2026-12-17, the same gap predictive-zones-export closed for
    that book). Rows are returned exactly as stored (every field,
    unaggregated); the frozen verdict rule (>= 40 traded days AND
    >= 8 weeks: net > 0, PF >= 1.20, halves positive) is the
    CALLER's to apply — the ledger's history carries every closed
    trade's pnl. One record exists per CT date, keyed by that date,
    so the cursor is the date itself: page by feeding back
    next_after_date until it comes back null. since/until window on
    the record date. Read-only: the recording path is untouched."""
    try:
        records = db.prefix(c, DAY_PREFIX)
    except Exception:
        records = {}
    rows = []
    for key, rec in records.items():
        if not isinstance(rec, dict):
            continue
        date = rec.get("date") or key[len(DAY_PREFIX):]
        if since is not None and date < since:
            continue
        if until is not None and date > until:
            continue
        rows.append((date, rec))
    rows.sort(key=lambda t: t[0])
    if after_date is not None:
        rows = [t for t in rows if t[0] > after_date]
    return [rec for _, rec in rows[:limit]]


def ledger_snapshot(db, c):
    """The stored ledger exactly as kept, plus its PF (the ledger
    stores gross profit/loss; PF is derived, as in the STATUS_KEY
    summary). Read-only."""
    led = _ledger(db, c)
    return {"ledger": led, "pf": _pf(led)}


# -------------------------------------------------------------- posts --

def _queue_post(db, c, kind, date, payload, now):
    row_id = identity("daily-spread-push-v1", kind, date)
    c.execute(db.insert(outbox).values(
        id=row_id, status="pending", created=now,
        payload=payload, delivery={"attempts": 0})
        .on_conflict_do_nothing(index_elements=["id"]))


def _plan_payload(rec, last_day, total):
    return {"type": "morning", "date": rec["date"],
            "at": rec["selected_at"], "last_day": last_day,
            "total": total,
            "plan": None if rec["status"] == "no_trade" else {
                "side": rec["side"], "long": rec["long_strike"],
                "short": rec["short_strike"], "debit": rec.get("debit_est"),
                "trigger": rec["trigger"], "flip": rec["flip"],
                "spot": rec["spot"], "total_gex": rec.get("total_gex"),
                "magnet": rec.get("magnet"), "xsp": rec.get("xsp")},
            "no_trade_reason": rec.get("reason")
            if rec["status"] == "no_trade" else None,
            "spot": rec.get("spot"), "flip": rec.get("flip")}


def _pine_v2_lines(direction, flip, magnet_price, trigger, at):
    """The Pine v2 companion's per-day inputs as one block, in the
    script's Inputs-box order (Josh, 2026-12-31): the four values
    type top-to-bottom straight from the post — Direction, Gamma
    Flip, Magnet Target, Trigger Level, Plan Live From. A level
    the day did not record prints 0, the script's "unused" value."""
    return [
        "Pine v2 inputs (top to bottom):",
        "Direction: %s" % direction,
        "Gamma Flip ($): %.2f" % (flip or 0),
        "Magnet Target ($): %.2f" % (magnet_price or 0),
        "Trigger Level ($): %.2f" % (trigger or 0),
        "Plan Live From (CT, HHMM): %d"
        % int(_ct(at).strftime("%H%M")),
    ]


def _plan_post_lines(plan, recap, selected_at):
    """The selection post in Daily Spread Plan script-box format
    (Josh, 2026-12-15): one labelled line per input box of the
    TradingView companion script, under the exact box labels, so the
    levels type straight from the alert into the script — no prose
    to decode. Yesterday's recap moves below the boxes."""
    # The script only judges trigger/invalidation closes at or after
    # the plan existed; the box carries the day's selection time in
    # CT as an HHMM integer (935 on a normal day).
    live_from = int(_ct(selected_at).strftime("%H%M"))
    side = plan["side"]
    put = side == "put"
    opt = "P" if put else "C"
    flip = plan["flip"]
    magnet = plan.get("magnet")
    debit = plan.get("debit")
    gex = plan.get("total_gex")
    gamma_txt = ("full negative gamma" if (gex or 0) < 0
                 else "positive gamma")
    if magnet:
        target_txt = "$%g score-%g magnet target" % (
            magnet["price"], magnet["score"])
    else:
        target_txt = "no score magnet on the trade side"
    lines = [
        "%s SPY %s SPREAD — PENDING TRIGGER" % (
            "🔴" if put else "🟢",
            "BEAR PUT" if put else "BULL CALL"),
        "",
        "Type these into the Daily Spread Plan script "
        "(SPY 5-min chart):",
        "Direction: %s" % ("Bear Put Spread" if put
                           else "Bull Call Spread"),
        "Gamma Flip ($): %s" % _px(flip),
        # The script reads 0 as "no magnet line" — the honest box
        # value when the day has no magnet on the trade side.
        "Magnet Target ($): %g" % (magnet["price"] if magnet else 0),
        "Trigger Level ($): %g" % plan["trigger"],
        "Long Strike: %g" % plan["long"],
        "Short Strike: %g" % plan["short"],
        "Contracts: %d" % QTY,
        "Est. Debit ($): %s" % ("%.2f" % debit if debit else "—"),
        "Plan Live From (CT, HHMM): %d" % live_from,
        "TP Spread Value ($): %.2f" % TP_VALUE,
        "Stop (x Debit): %g" % STOP_FRAC,
        "",
    ]
    if put:
        lines.append(
            "Trigger: 5-min close below $%g holding. Invalidation: "
            "reclaim/hold above $%s (the flip)."
            % (plan["trigger"], _px(flip)))
        why_txt = "%s below flip, %s" % (gamma_txt, target_txt)
    else:
        lines.append(
            "Trigger: 5-min close above $%g holding. Invalidation: "
            "lose/hold below $%s (the flip)."
            % (plan["trigger"], _px(flip)))
        why_txt = "%s above flip, %s" % (gamma_txt, target_txt)
    xsp = plan.get("xsp")
    if xsp:
        lines.append("XSP twin: buy %g%s / sell %g%s."
                     % (xsp["long"], opt, xsp["short"], opt))
    lines.append("Why: %s." % why_txt)
    if recap:
        lines.append(recap)
    lines.append("Paper trade — research only.")
    lines.append("")
    lines.extend(_pine_v2_lines(
        "Bear Put Spread" if put else "Bull Call Spread", flip,
        magnet["price"] if magnet else 0, plan["trigger"],
        selected_at))
    return lines


def _arm_plan_post_lines(plan, sym, selected_at):
    """A QQQ/IWM shadow arm's selection post (Josh, 2026-12-31 —
    "I'd like the alerts for QQQ and IWM to go as well"): the
    parent's plan post mirrored on the arm's own levels — same
    boxes, same order, the arm's own width and TP — under the
    arm's own name in the header, the chart line and the closer,
    so it can never be read as the SPY parent post or as the
    other arm. Queued by the arm into this book's own outbox and
    delivered (or held) by the same DAILY_SPREAD_PUSH_ENABLED
    gate as the parent's post; no XSP twin (an SPY-only line)."""
    live_from = int(_ct(selected_at).strftime("%H%M"))
    side = plan["side"]
    put = side == "put"
    flip = plan["flip"]
    magnet = plan.get("magnet")
    debit = plan.get("debit")
    gex = plan.get("total_gex")
    gamma_txt = ("full negative gamma" if (gex or 0) < 0
                 else "positive gamma")
    if magnet:
        target_txt = "$%g score-%g magnet target" % (
            magnet["price"], magnet["score"])
    else:
        target_txt = "no score magnet on the trade side"
    lines = [
        "%s %s %s SPREAD — PENDING TRIGGER (SHADOW ARM)" % (
            "🔴" if put else "🟢", sym,
            "BEAR PUT" if put else "BULL CALL"),
        "",
        "Type these into the Daily Spread Plan script "
        "(%s 5-min chart):" % sym,
        "Direction: %s" % ("Bear Put Spread" if put
                           else "Bull Call Spread"),
        "Gamma Flip ($): %s" % _px(flip),
        # The script reads 0 as "no magnet line" — the honest box
        # value when the day has no magnet on the trade side.
        "Magnet Target ($): %g" % (magnet["price"] if magnet else 0),
        "Trigger Level ($): %g" % plan["trigger"],
        "Long Strike: %g" % plan["long"],
        "Short Strike: %g" % plan["short"],
        "Spread Width ($): %g" % plan["width"],
        "Contracts: %d" % QTY,
        "Est. Debit ($): %s" % ("%.2f" % debit if debit else "—"),
        "Plan Live From (CT, HHMM): %d" % live_from,
        "TP Spread Value ($): %.2f" % plan["tp"],
        "Stop (x Debit): %g" % STOP_FRAC,
        "",
    ]
    if put:
        lines.append(
            "Trigger: 5-min close below $%g holding. Invalidation: "
            "reclaim/hold above $%s (the flip)."
            % (plan["trigger"], _px(flip)))
        why_txt = "%s below flip, %s" % (gamma_txt, target_txt)
    else:
        lines.append(
            "Trigger: 5-min close above $%g holding. Invalidation: "
            "lose/hold below $%s (the flip)."
            % (plan["trigger"], _px(flip)))
        why_txt = "%s above flip, %s" % (gamma_txt, target_txt)
    lines.append("Why: %s." % why_txt)
    lines.append("Shadow arm — paper trade, research only.")
    lines.append("")
    lines.extend(_pine_v2_lines(
        "Bear Put Spread" if put else "Bull Call Spread", flip,
        magnet["price"] if magnet else 0, plan["trigger"],
        selected_at))
    return lines


def _fill_post_lines(payload):
    """The fill post in the selection post's plain style (Josh,
    2026-12-15): the booked debit leads, because it — not the
    selection estimate — is the number that belongs in the script's
    Est. Debit box. The book's stop runs off the ENTRY debit priced
    at the trigger, so the post says to update the box and states
    the stop that sets."""
    put = payload["side"] == "put"
    opt = "P" if put else "C"
    debit = payload["debit"]
    return [
        "FILLED %s — DAILY SPREAD (PAPER) — SPY %s spread %g%s/%g%s"
        % (_ct_hhmm(payload["at"]),
           "bear put" if put else "bull call",
           payload["long"], opt, payload["short"], opt),
        "Booked debit: $%.2f (2 ct = $%d)"
        % (debit, int(round(debit * MULT * QTY))),
        "Update the script's Est. Debit ($) box to %.2f — stop is "
        "now $%.2f (%.2f x booked debit)"
        % (debit, STOP_FRAC * debit, STOP_FRAC),
        "Trigger: 5-min close $%s through $%g at %s"
        % (_px(payload["trigger_close"]), payload["trigger"],
           _ct_hhmm(payload["trigger_ts"])),
        "Ask-crossed debit (sensitivity): $%.2f"
        % payload["debit_ask_crossed"],
    ]


def format_message(payload):
    """Discord body for one outbox payload, in his post format."""
    ptype = payload.get("type")
    if ptype == "morning":
        last = payload.get("last_day")
        recap = None
        if last:
            if last.get("kind") == "trade":
                recap = ("Yesterday's paper: %s, %s (2 ct). "
                         "Paper total: %s."
                         % (last["label"], _usd(last["pnl"]),
                            _usd(payload.get("total"))))
            else:
                recap = ("Yesterday's paper: %s. Paper total: %s."
                         % (last["label"],
                            _usd(payload.get("total"))))
        plan = payload.get("plan")
        head = _ct_hhmm(payload.get("at") or time.time())
        if plan is None:
            lines = []
            if recap:
                lines.append(recap)
            reason = payload.get("no_trade_reason")
            why = {"dead_zone": "spot $%s inside the flip dead zone "
                                "(flip $%s ±0.15%%)"
                                % (_px(payload.get("spot")),
                                   _px(payload.get("flip"))),
                   "stale_gex": "TraderMatrix GEX snapshot stale at "
                                "selection",
                   "selection_window_missed": "selection window "
                                "missed (no selection by 11:00 CT)",
                   "bad_levels": "GEX snapshot carried no usable "
                                "spot/flip"}.get(
                                    reason, reason or "no plan")
            lines.append("%s — DAILY SPREAD (PAPER) — No trade today: "
                         "%s. Paper trade — research only."
                         % (head, why))
            # The v2 block still prints: the recorded flip carries
            # over, but a no-trade day records no magnet and no
            # trigger (selection stops at decide()), so both print
            # 0 — the script's "unused" value, and "No Trade" keeps
            # the script off for the day regardless.
            lines.append("")
            lines.extend(_pine_v2_lines(
                "No Trade", payload.get("flip"), 0, 0,
                payload.get("at") or time.time()))
        else:
            lines = _plan_post_lines(
                plan, recap, payload.get("at") or time.time())
        content = "\n".join(lines)
    elif ptype == "arm_morning":
        # A QQQ/IWM shadow arm's morning post, rendered here
        # because this book's drainer (run_push) is the arms' only
        # delivery path — the same outbox, the same
        # DAILY_SPREAD_PUSH_ENABLED gate as the parent's post.
        sym = payload.get("arm") or "?"
        plan = payload.get("plan")
        head = _ct_hhmm(payload.get("at") or time.time())
        if plan is None:
            reason = payload.get("no_trade_reason")
            why = {"dead_zone": "spot $%s inside the flip dead zone "
                                "(flip $%s ±0.15%%)"
                                % (_px(payload.get("spot")),
                                   _px(payload.get("flip"))),
                   "selection_window_missed": "selection window "
                                "missed (no selection by 11:00 CT)",
                   "bad_levels": "GEX snapshot carried no usable "
                                "spot/flip",
                   "no_grid": "no second listed strike on the "
                                "trade side (the spread cannot be "
                                "built on today's grid)"}.get(
                                    reason, reason or "no plan")
            lines = ["%s — DAILY SPREAD (PAPER) — %s SHADOW ARM — "
                     "No trade today: %s. Paper trade — research "
                     "only." % (head, sym, why),
                     ""]
            lines.extend(_pine_v2_lines(
                "No Trade", payload.get("flip"), 0, 0,
                payload.get("at") or time.time()))
        else:
            lines = _arm_plan_post_lines(
                plan, sym, payload.get("at") or time.time())
        content = "\n".join(lines)
    elif ptype == "fill":
        content = "\n".join(_fill_post_lines(payload))
    elif ptype == "exit":
        side_word = "bear put" if payload["side"] == "put" \
            else "bull call"
        opt = "P" if payload["side"] == "put" else "C"
        label = {"tp": "TP", "stop": "STOP",
                 "invalidation": "INVALIDATION",
                 "hard_exit": "EOD EXIT",
                 "hard_exit_missed": "EOD EXIT (late)"}.get(
                     payload["reason"], payload["reason"].upper())
        content = (
            "EXIT (%s) %s — DAILY SPREAD (PAPER) — SPY %s spread "
            "%g%s/%g%s closed @ $%.2f spread value · P&L %s (2 ct) · "
            "Paper total: %s"
            % (label, _ct_hhmm(payload["at"]), side_word,
               payload["long"], opt, payload["short"], opt,
               payload["exit_value"], _usd(payload["pnl"]),
               _usd(payload["total"])))
    else:
        content = "Daily Spread: %s" % payload
    return {"content": content[:1900], "username": "Market Compass",
            "allowed_mentions": {"parse": []}}


def deliver_one(db, client, url, now=None, max_attempts=MAX_ATTEMPTS):
    """Attempt one pending post (connors/day-board drainer semantics:
    claim in a tx, POST outside it, 429/5xx retry with backoff, other
    failures recorded on the row). Returns True if a row was attempted."""
    if not url or not re.fullmatch(WEBHOOK_RE, url or ""):
        return False
    now = time.time() if now is None else now
    with db.tx() as c:
        row = c.execute(select(outbox).where(outbox.c.status == "pending")
                        .order_by(outbox.c.created).limit(1)
                        ).mappings().first()
        if not row:
            return False
        d = dict(row["delivery"])
        if d.get("next_attempt") and now < d["next_attempt"]:
            return False
        d["attempts"] = d.get("attempts", 0) + 1
        c.execute(outbox.update().where(outbox.c.id == row["id"])
                  .values(status="sending", delivery=d))
        job = dict(row, delivery=d)
    status = "failed"
    try:
        resp = client.post(url, params={"wait": "true"},
                           json=format_message(job["payload"]))
        if 200 <= resp.status_code < 300:
            status = "delivered"
        elif resp.status_code == 429:
            status = "pending"
            try:
                delay = max(1, min(3600,
                                   float(resp.json().get("retry_after",
                                                         30))))
            except Exception:
                delay = 30
            job["delivery"]["next_attempt"] = now + delay
        elif resp.status_code >= 500:
            status = "pending"
            job["delivery"]["next_attempt"] = now + 30
    except httpx.HTTPError:
        status = "pending"
        job["delivery"]["next_attempt"] = now + 30
    except Exception as e:
        job["delivery"]["error"] = "%s: %s" % (type(e).__name__,
                                               str(e)[:200])
    if status == "pending" and job["delivery"].get("attempts", 0) \
            >= max_attempts:
        status = "failed"
    with db.tx() as c:
        c.execute(outbox.update().where(outbox.c.id == job["id"])
                  .values(status=status, delivery=job["delivery"]))
    if status == "delivered":
        db.health("daily_spread_push", "delivered",
                  "Daily Spread post confirmed by Discord", now)
    elif status == "failed":
        db.health("daily_spread_push", "error",
                  "Daily Spread post failed: %s"
                  % job["delivery"].get("error", "attempts exhausted"),
                  now)
    return True


async def run_push(db, cfg):
    """Drainer loop for the Spy-plays posts. Never raises out."""
    last_warn = 0.0
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        while True:
            try:
                if bool(getattr(cfg, "daily_spread", False)) and \
                        bool(getattr(cfg, "daily_spread_push_enabled", False)):
                    url = getattr(cfg, "daily_spread_webhook", "") or ""
                    if re.fullmatch(WEBHOOK_RE, url):
                        await asyncio.to_thread(deliver_one, db, client,
                                                url)
                    elif time.time() - last_warn > 300:
                        last_warn = time.time()
                        db.health("daily_spread_push", "not_configured",
                                  "DAILY_SPREAD_WEBHOOK_URL unset or "
                                  "invalid on the engine; posts stay "
                                  "queued")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                try:
                    db.health("daily_spread_push", "error",
                              type(e).__name__)
                except Exception:
                    pass
            await asyncio.sleep(2)


# ------------------------------------------------------- position mgmt --

def compute_pnl(exit_value, debit):
    return round((exit_value - debit) * MULT * QTY, 2)


def _close_position(db, c, cfg, now, rec, reason, exit_value, basis):
    debit = rec["entry"]["debit"]
    pnl = compute_pnl(exit_value, debit)
    pnl_ask = compute_pnl(exit_value, rec["entry"]["debit_ask_crossed"])
    rec["status"] = "closed"
    rec["exit"] = {"reason": reason, "value": exit_value, "basis": basis,
                   "at": now, "pnl": pnl, "pnl_ask_crossed": pnl_ask}
    led = _ledger(db, c)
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
    hist.append({"date": rec["date"], "pnl": pnl, "reason": reason})
    led["history"] = hist
    db.put(c, LEDGER_KEY, led)
    _stamp_last_day(db, c, rec)
    _queue_post(db, c, "exit", rec["date"], {
        "type": "exit", "date": rec["date"], "at": now,
        "side": rec["side"], "long": rec["long_strike"],
        "short": rec["short_strike"], "reason": reason,
        "exit_value": exit_value, "pnl": pnl, "total": led["net"]}, now)
    return pnl


def _finish_day(db, c, rec):
    """Terminal no-fill/no-trade bookkeeping (ledger untouched)."""
    _stamp_last_day(db, c, rec)


def _monitor_trigger(db, c, cfg, now, rec, hours, summary):
    _resolve_symbols(db, c, rec)
    bars5 = five_min_bars(_bars(db, c), hours[0], hours[1], now)
    if not rec.get("trigger_bar_end"):
        bar = first_crossing(bars5, rec["side"], rec["trigger"],
                             rec.get("bars_after", rec["selected_at"]))
        if bar:
            rec["trigger_bar_end"] = bar["end"]
            rec["trigger_close"] = bar["c"]
            rec["triggered_at"] = now
            summary["actions"].append("triggered")
    if rec.get("trigger_bar_end"):
        market = spread_market(db, c, rec, now)
        if market:
            rec["entry"] = {
                "debit": market["debit_mid"],
                "debit_ask_crossed": market["debit_ask_crossed"],
                "at": now, "trigger_bar_end": rec["trigger_bar_end"],
                "trigger_close": rec["trigger_close"],
                "long_quote": market["long"],
                "short_quote": market["short"]}
            rec["status"] = "open"
            rec["last_liq"] = market["liq"]
            rec["last_liq_ts"] = now
            rec["exit_bars_after"] = max(
                b["end"] for b in bars5) if bars5 \
                else rec["trigger_bar_end"]
            _queue_post(db, c, "fill", rec["date"], {
                "type": "fill", "date": rec["date"], "at": now,
                "side": rec["side"], "long": rec["long_strike"],
                "short": rec["short_strike"], "debit": market["debit_mid"],
                "debit_ask_crossed": market["debit_ask_crossed"],
                "trigger": rec["trigger"],
                "trigger_close": rec["trigger_close"],
                "trigger_ts": rec["trigger_bar_end"]}, now)
            summary["actions"].append("filled")
            return
        if now - (rec.get("last_refresh_req") or 0) > 60:
            rec["last_refresh_req"] = now
            _request_chain_refresh(db, c, now, now + 900)
    if _ct_minutes(now) >= TRIGGER_CUTOFF_MIN:
        rec["status"] = "data_gap" if rec.get("trigger_bar_end") \
            else "expired_no_trigger"
        rec["ended_at"] = now
        _finish_day(db, c, rec)
        summary["actions"].append(rec["status"])


def _monitor_exit(db, c, cfg, now, rec, hours, summary):
    entry = rec["entry"]
    market = spread_market(db, c, rec, now)
    if market:
        rec["last_liq"] = market["liq"]
        rec["last_liq_ts"] = now
    liq = market["liq"] if market else None
    # Hard exit dominates once the clock passes 14:55 CT: price on the
    # freshest liquidation value we have, basis stamped honestly.
    if _ct_minutes(now) >= HARD_EXIT_MIN:
        if liq is not None:
            _close_position(db, c, cfg, now, rec, "hard_exit", liq,
                            "fresh_quote")
        elif rec.get("last_liq") is not None:
            _close_position(db, c, cfg, now, rec, "hard_exit",
                            rec["last_liq"], "last_known_quote")
        else:
            _close_position(db, c, cfg, now, rec, "hard_exit", 0.0,
                            "no_quote_worst_case")
        summary["actions"].append("hard_exit")
        return
    # Invalidation: a completed 5-min close back through the frozen
    # flip against the position (mirror-image crossing).
    bars5 = five_min_bars(_bars(db, c), hours[0], hours[1], now)
    against = "call" if rec["side"] == "put" else "put"
    bar = first_crossing(bars5, against, rec["flip"],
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
        _close_position(db, c, cfg, now, rec, "invalidation", value,
                        basis)
        summary["actions"].append("invalidation")
        return
    # TP / stop on fresh liquidation values only.
    if liq is not None:
        if liq >= TP_VALUE:
            _close_position(db, c, cfg, now, rec, "tp", liq,
                            "fresh_quote")
            summary["actions"].append("tp")
        elif liq <= STOP_FRAC * entry["debit"]:
            _close_position(db, c, cfg, now, rec, "stop", liq,
                            "fresh_quote")
            summary["actions"].append("stop")


def _close_orphans(db, c, cfg, now, today, summary):
    """A prior day left non-terminal (engine down across the hard
    exit): force it terminal before today's selection so the ledger
    and the accounting line never strand. An open orphan closes at
    its last known liquidation value (or zero — the contracts have
    expired, so last-known is the only honest basis left)."""
    for key, rec in db.prefix(c, DAY_PREFIX).items():
        if not isinstance(rec, dict) or rec.get("date") == today:
            continue
        if rec.get("status") == "open":
            value = rec.get("last_liq")
            _close_position(db, c, cfg, now, rec, "hard_exit_missed",
                            value if value is not None else 0.0,
                            "orphan_last_known" if value is not None
                            else "no_quote_worst_case")
            db.put(c, key, rec)
            summary["actions"].append("orphan_closed")
        elif rec.get("status") == "pending_trigger":
            rec["status"] = "expired_no_trigger"
            rec["ended_at"] = now
            _finish_day(db, c, rec)
            db.put(c, key, rec)
            summary["actions"].append("orphan_expired")


# ---------------------------------------------------------------- scan --

def scan(db, c, cfg, now=None):
    """Engine pre-ICT unit: selection, trigger and exit monitoring,
    ledger and posts. Runs inside the caller's transaction; failures
    roll back this book alone. No HTTP happens here — posts queue to
    the outbox and the drainer (run_push) delivers them."""
    now = now or time.time()
    if not getattr(cfg, "daily_spread", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, SCANNED_KEY, now)
    today = _ct_day(now)
    summary = {"ran": True, "date": today, "actions": []}
    hours = session(today)
    if not hours:
        db.put(c, STATUS_KEY, {"at": now, "date": today, "enabled": True,
                               "version": VERSION,
                               "today_status": "no_session"})
        return summary
    _close_orphans(db, c, cfg, now, today, summary)
    key = DAY_PREFIX + today
    rec = db.get(c, key)
    if not isinstance(rec, dict):
        rec = None
    mins = _ct_minutes(now)
    if rec is None and mins >= SELECT_MIN:
        if mins < SELECT_CUTOFF_MIN:
            rec, definitive = _try_selection(db, c, cfg, now, today)
            if not definitive:
                summary["actions"].append("selection_waiting_data")
                rec = None
        else:
            rec = _base_record(today, now)
            rec.update({"status": "no_trade",
                        "reason": "selection_window_missed"})
            summary["actions"].append("selection_window_missed")
        if rec is not None:
            if rec.get("status") == "no_trade":
                _finish_day(db, c, rec)
            db.put(c, key, rec)
            last_day = db.get(c, LAST_DAY_KEY)
            if not isinstance(last_day, dict) \
                    or last_day.get("date") == today:
                last_day = None
            led = _ledger(db, c)
            _queue_post(db, c, "morning", today,
                        _plan_payload(rec, last_day, led["net"]), now)
            summary["actions"].append("morning_post")
    if rec is not None and rec.get("status") == "pending_trigger":
        _monitor_trigger(db, c, cfg, now, rec, hours, summary)
        db.put(c, key, rec)
    elif rec is not None and rec.get("status") == "open":
        _monitor_exit(db, c, cfg, now, rec, hours, summary)
        db.put(c, key, rec)
    led = _ledger(db, c)
    db.put(c, STATUS_KEY, {
        "at": now, "date": today, "enabled": True, "version": VERSION,
        "today_status": rec.get("status") if rec else "pre_selection",
        "today": ({k: rec.get(k) for k in
                   ("side", "long_strike", "short_strike", "trigger",
                    "flip", "spot", "reason")} if rec else None),
        "ledger": {"trades": led["trades"], "wins": led["wins"],
                   "losses": led["losses"], "net": led["net"],
                   "pf": _pf(led),
                   "net_ask_crossed": led["net_ask_crossed"]},
        "verdict": _verdict(led, today),
        "actions": summary["actions"]})
    summary["status"] = rec.get("status") if rec else "pre_selection"
    return summary
