"""Trend-Day Watcher — SHADOW tracker (approved by Josh, 2026-12-05).

Friday 2026-12-04 exposed the gap this book measures: liquid names
(AXP -2.2%, BX -3.8%, CMCSA -3.4%, CVNA +2.5%, HON -2.3%, AAPL -1.1%)
trended all day and NO intraday monitor fired — the funnel published
zero alerts across all 162 names (its four shapes never formed), stock
sweeps key on prints not movement, Flow Pulse was empty, and gap
alerts only fire at the open. Every intraday stock signal in the stack
is event-shaped; a plain directional trend day matches none of them.

This module is the measurement of that missing condition. It books
shadow trades only — never a paper trade, never a live send, and it
never touches the funnel, sweeps, or any existing book. Per Josh's
2026-12-06 amendment (folded into the original freeze), each priced
trigger ALSO posts one display-copy alert card through the funnel's
publication machinery to #0dte, marked TRACKING: the card changes
nothing about the measurement, its delivery outcome is recorded on
the shadow record itself, and a failed or rejected post never
blocks, delays, or alters the record.
Records live under `shadow:trend-day-` (the scanner_shadow prefix
family) and score on TWO rulers, funnel-style:

  - flatten ruler (primary outcome fields): premium outcome at the
    15:45 ET flatten — bid at flatten vs the trigger-time entry ask.
  - bracket ruler (brk_* fields): first touch of +50% / -50% of the
    entry premium on the bid wins the bracket; unresolved at the
    flatten takes the flatten exit.

Pricing conventions are the funnel shadow book's, imported from
zero_dte_paper so the books can never drift apart: entry = fresh ask
+ SLIPPAGE, exits at bid - SLIPPAGE, FEE per contract per side, stale
or never-requoted exits flagged data_gap (never wins or losses), and
unpriceable triggers recorded as data gaps from birth — counted,
never dropped.

DETECTOR STATUS: FROZEN 2026-12-06 (registration:
files/trend-day-watcher-registration-2026-12-05.md). The design was
revised pre-freeze at Josh's direction — first to the early-catch
two-stage form (09:45 watch set -> range-break / grind triggers),
then the chain crowding screen was added to the watch stage after
the 2026-12-05 forensic dig of our own stored data (the chain_open
archive's positioning separated Friday's faders from the dud HD
before the open; nothing intraday we store did). Everything above
the detector section (recording, scoring, scorecard, status) is
design-independent; the frozen rules live only in the detector
section and its tests. The book is gated by cfg.trend_day_watcher
(env TREND_DAY_WATCHER_ENABLED, default OFF): it arms only when the
registration is frozen and the build is production-verified. First
eligible trade date is the first RTH session after that arming —
no backfill, ever.

AMENDMENT 2026-12-07 (Josh's decision, after the first live
session): the first eligible session produced 41 triggers and 41
data gaps — zero shadow trades. Diagnosis found two failure
layers, both in pricing substrate, neither in the detector:
(1) most of the universe has NO same-day expiry on Mon/Wed
(Friday-weekly expiry calendars), and watch admission never
checked — admission now requires a same-day expiry in the
morning chain_open snapshot (build_watch_with_exclusions; the
exclusion counts ride the status row so the filter is visible);
(2) where a contract existed, no <=60s quote existed, because
this book only ever read quotes passively — open_record now
uses the funnel's chain-refresh rendezvous (the identical
chain_refresh_request row Engine.request_chain_refresh writes;
the pending chain lane serves requests first and the fetch
seeds quotes for the earliest-expiry nearest-the-money
contracts) and holds the trigger pending for a bounded wait
(RENDEZVOUS_WAIT_S) across scan passes. The 60s freshness
standard is unchanged; a wait that expires records the data
gap exactly as before. The verdict clock is unaffected: no
scoreable trade existed before the amendment, and the day's
data_gap records stay excluded by design.
"""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from . import odte_book
from . import zero_dte_paper as zp
from .live_combo_scorecard import combo_stats
from .market import day as _day, number, session as _session
from .store import discord_jobs, events as _events

ET = ZoneInfo("America/New_York")

PREFIX = "shadow:trend-day-"
FEE = zp.FEE
SLIPPAGE = zp.SLIPPAGE
STALE_EXIT_AGE = zp.STALE_EXIT_AGE
FORCE_CLOSE_AFTER_FLATTEN = zp.FORCE_CLOSE_AFTER_FLATTEN
SCAN_THROTTLE = 20

# Trigger-time quote rendezvous (2026-12-07 amendment): how long a
# trigger whose contract has no fresh quote stays pending while
# the chain-refresh rendezvous is served, across scan passes,
# before it resolves as the same data gap it was before the
# amendment. Sized to the pending chain lane's service reality:
# outstanding requests are served first (<=6 fetches per cycle,
# ~10-30s each under RTH load), so 300s covers several lane
# cycles while keeping the entry near the trigger. The wait is
# also capped at the session flatten — a quote arriving after
# 15:45 ET prices nothing.
RENDEZVOUS_WAIT_S = 300

# Frozen-at-registration verdict bar (design-independent: the read
# mechanics live here; the detector design does not change them).
VERDICT_MIN_SCORED = 40
VERDICT_MIN_WEEKS = 8
VERDICT_MIN_PF = 1.20
EARLY_FLAG_NET = -2500.0
EARLY_FLAG_MIN_TRADES = 20

FLATTEN_BEFORE_CLOSE_S = 15 * 60  # 15:45 ET on a 16:00 ET close


def _num(x):
    return number(x)


def flatten_at_for(now):
    """15:45 ET on now's session day (session close - 15 min)."""
    try:
        hours = _session(_day(now))
    except Exception:
        return None
    if not hours:
        return None
    return hours[1] - FLATTEN_BEFORE_CLOSE_S


# ------------------------------------------------------------ recording --

def _nearest_contract(db, c, underlying, option_type, expiry, spot):
    """Nearest-the-money contract of `option_type` expiring `expiry`
    from the chain snapshot — the funnel's chain-row substrate."""
    try:
        chain = db.get(c, "chain:" + underlying) or {}
    except Exception:
        return None
    best = None
    for o in chain.get("contracts") or []:
        if not isinstance(o, dict):
            continue
        if o.get("expiry") != expiry:
            continue
        if str(o.get("type") or "").lower() != option_type:
            continue
        strike = _num(o.get("strike"))
        if strike is None or not o.get("symbol"):
            continue
        rank = (abs(strike - spot), strike)
        if best is None or rank < best[0]:
            best = (rank, o)
    return best[1] if best else None


def _request_chain_refresh(db, c, symbol, now, expires_at):
    """Write the chain-refresh rendezvous row — the identical row
    Engine.request_chain_refresh writes for the funnel's audits
    (compass/engine.py): the pending chain lane serves outstanding
    requests first, and _chain_one deletes the row when its fetch
    lands, seeding quotes for the earliest-expiry
    nearest-the-money contracts (providers.select_contracts) —
    the class of contract this book selects. One row per symbol
    by key; the row never outlives the wait it serves."""
    db.put(c, "chain_refresh_request:" + symbol, {
        "symbol": symbol, "priority": 100, "at": now,
        "reason": "trend_day_trigger_quote",
        "chain_age_seconds": None,
        "expires_at": expires_at})


def _rendezvous_served(db, c, wkey, now):
    """A fresh quote exists for a trigger that was waiting on the
    rendezvous: clear the wait marker and return the stamp the
    record carries. None when the trigger never waited."""
    try:
        wait = db.get(c, wkey)
    except Exception:
        return None
    if not isinstance(wait, dict):
        return None
    since = _num(wait.get("since"))
    try:
        db.delete(c, wkey)
    except Exception:
        pass
    if since is None:
        return {"requested": True, "served": True}
    return {"requested": True, "served": True, "since": since,
            "waited_s": round(now - since, 1)}


def _quote_rendezvous(db, c, now, wkey, underlying, symbol, trigger):
    """Bounded wait for a trigger whose contract exists but has no
    fresh quote (2026-12-07 amendment, layer 2). Returns an info
    dict: {'waiting': True} holds the trigger pending — no record
    is written this pass and later scan passes re-enter
    open_record (evaluate_symbol re-derives the same first
    trigger deterministically); {'waiting': False} means the
    wait expired and the caller records the data gap exactly as
    it did before the amendment. The 60s freshness standard is
    not loosened anywhere in this path — the quote that
    eventually prices the record passes the same _fresh_quote
    check as any other. Every state access is guarded: a
    rendezvous failure degrades to the pre-amendment behaviour
    (an immediate data gap), never an exception."""
    try:
        wait = db.get(c, wkey)
    except Exception:
        wait = None
    first_seen = (_num(wait.get("since"))
                  if isinstance(wait, dict) else None)
    flatten_at = flatten_at_for(now)
    if first_seen is None:
        if flatten_at and now >= flatten_at:
            return {"waiting": False, "requested": False}
        try:
            db.put(c, wkey, {"since": now, "symbol": symbol,
                             "trigger_ts": trigger.get("trigger_ts")})
            _request_chain_refresh(
                db, c, underlying, now,
                min(now + RENDEZVOUS_WAIT_S,
                    flatten_at or now + RENDEZVOUS_WAIT_S))
        except Exception:
            return {"waiting": False, "requested": False}
        return {"waiting": True, "requested": True, "since": now}
    deadline = first_seen + RENDEZVOUS_WAIT_S
    if flatten_at:
        deadline = min(deadline, flatten_at)
    if now < deadline:
        # Still inside the bounded wait. The lane deletes the
        # request row when a fetch lands; if it landed without
        # seeding this contract's quote, re-assert the request
        # so the wait keeps being served.
        try:
            if not db.get(c, "chain_refresh_request:" + underlying):
                _request_chain_refresh(db, c, underlying, now, deadline)
        except Exception:
            pass
        return {"waiting": True, "requested": True,
                "since": first_seen}
    try:
        db.delete(c, wkey)
    except Exception:
        pass
    return {"waiting": False, "requested": True, "served": False,
            "since": first_seen,
            "waited_s": round(now - first_seen, 1)}


def open_record(db, c, cfg, now, underlying, trigger):
    """Open the shadow record for one trigger. `trigger` is the
    detector's output dict (rule, direction, trigger_ts, spot,
    evidence). A trigger with no chain contract is recorded as a
    data gap from birth — counted, never dropped. A trigger whose
    contract has no fresh quote is first held pending the
    chain-refresh rendezvous (2026-12-07 amendment) and becomes
    the same born-gap record only when the bounded wait expires.
    Returns the record key, or None when a record already exists
    or the trigger is held pending the rendezvous."""
    date = _day(now)
    key = "%s%s-%s" % (PREFIX, date, underlying)
    if db.get(c, key):
        return None
    direction = trigger.get("direction")
    option_type = "call" if direction == "up" else "put"
    spot = _num(trigger.get("spot"))
    contract = (_nearest_contract(db, c, underlying, option_type, date, spot)
                if spot else None)
    symbol = (contract or {}).get("symbol")
    q = zp._fresh_quote(db, c, symbol, now, max_age=60) if symbol else None
    rendezvous = None
    if symbol:
        wkey = "trend_day:quote_wait:%s-%s" % (date, underlying)
        if q is not None:
            rendezvous = _rendezvous_served(db, c, wkey, now)
        else:
            rendezvous = _quote_rendezvous(db, c, now, wkey, underlying,
                                           symbol, trigger)
            if rendezvous.get("waiting"):
                # Trigger held pending the rendezvous: no record
                # yet. detect_and_open re-derives this trigger on
                # the next scan pass and re-enters here.
                return None
    entry = round(_num(q.get("ask")) + SLIPPAGE, 2) if q else None
    rec = {
        "id": key, "kind": "trend_day_shadow",
        "underlying": underlying, "direction": direction,
        "side": "long", "qty": 1, "multiplier": 100,
        "option_type": option_type,
        "symbol": symbol,
        "strike": (contract or {}).get("strike"),
        "entry": entry,
        "entered_at": now if entry is not None else None,
        "trigger_ts": trigger.get("trigger_ts"),
        "trigger_rule": trigger.get("rule"),
        "trigger": trigger.get("evidence") or {},
        # Watch admission paths (frozen registration): every record
        # carries them, and `crowded` in particular, so the verdict
        # read can split the book on the crowding screen.
        "watch_reasons": list(trigger.get("watch_reasons") or []),
        "crowded": bool(trigger.get("crowded")),
        "crowd_evidence": trigger.get("crowd_evidence"),
        "exit_up_pct": 50.0, "exit_down_pct": -50.0,
        "fee": FEE, "flatten_at": flatten_at_for(now),
        "session_date": date,
        "entry_quote": odte_book.quote_evidence(q, now) if q else None,
        # Rendezvous stamp (2026-12-07 amendment): present only
        # when the trigger waited on the chain-refresh rendezvous
        # — served (priced after the wait) or expired (the data
        # gap below is the rendezvous timeout, recorded as such).
        "rendezvous": rendezvous,
        "status": "open" if entry is not None else "closed",
        # Flatten ruler = primary outcome (status/pnl fields).
        # Bracket ruler = brk_* outcome, maintained in update().
        "brk_exit": None, "brk_exit_reason": None, "brk_exited_at": None,
        "brk_pnl": None, "brk_data_gap": None,
    }
    if entry is None:
        reason = ("no 0DTE contract in chain snapshot" if not symbol
                  else "entry quote unavailable (data gap)")
        rec.update(exit=None, exited_at=now, pnl=None, data_gap=True,
                   exit_reason=reason, brk_data_gap=True)
        # No contract, no card: there is nothing to display. The
        # record says so, the same way it says data_gap.
        rec["discord"] = {"status": "not_posted",
                          "reason": "data gap at trigger: " + reason}
    else:
        rec["discord"] = _queue_trigger_card(
            db, c, now, key, rec, trigger, contract, q)
    db.put(c, key, rec)
    return key


def _queue_trigger_card(db, c, now, key, rec, trigger, contract, q):
    """Append the ONE display-copy alert event for a priced trigger
    (Josh's 2026-12-06 amendment): an 'alert' event in the funnel's
    publication shape, drained by the existing outbox to #0dte and
    rendered by alert_ownership in the funnel's verbose format. The
    measurement never depends on this: any failure is caught and
    recorded on the record as queue_failed. Returns the record's
    discord block; update() reconciles it against discord_jobs."""
    quote = {"bid": _num(q.get("bid")), "ask": _num(q.get("ask")),
             "ts": _num(q.get("ts")), "source": q.get("source")}
    payload = {
        "status": "option_setup_new",
        "id": key,
        "strategy": "trend_day_watcher",
        "underlying": rec["underlying"],
        "entry": rec["entry"],
        "premium_stop": round(rec["entry"] * 0.5, 2),
        "premium_target": round(rec["entry"] * 1.5, 2),
        "flatten_at": rec["flatten_at"],
        "expires_at": now + 120,
        "last_quote": quote,
        "quote": quote,
        "publication": {
            "category": "options_0dte",
            "contract": {"symbol": rec["symbol"],
                         "underlying": rec["underlying"],
                         "strike": (contract or {}).get("strike"),
                         "type": rec["option_type"],
                         "expiry": rec["session_date"]},
            "status": "option_setup_new",
        },
        "trend_day": {
            "rule": trigger.get("rule"),
            "direction": trigger.get("direction"),
            "spot": _num(trigger.get("spot")),
            "trigger_ts": trigger.get("trigger_ts"),
            "ask": _num(q.get("ask")),
            "watch_reasons": rec["watch_reasons"],
            "crowded": rec["crowded"],
        },
    }
    akey = "trend-day-alert:" + key
    try:
        db.append(c, "alert", "trend_day", rec["symbol"], now, payload,
                  key=akey)
        row = c.execute(select(_events.c.id).where(
            _events.c.key == akey)).first()
        return {"status": "queued", "event_key": akey,
                "event_id": row[0] if row else None, "at": now}
    except Exception as e:  # never block or alter the record
        return {"status": "queue_failed", "event_key": akey,
                "reason": type(e).__name__, "at": now}


def _reconcile_discord(db, c, key, t):
    """Fold the outbox's authoritative per-event receipt
    (discord_jobs, keyed by event_id) back onto the shadow record:
    sent -> delivered (+ message id), suppressed/failed -> failed
    (+ the gate's reason). Runs on every update() pass for records
    whose card is still in flight; a no-op once final."""
    d = t.get("discord")
    if not isinstance(d, dict):
        return
    if d.get("status") not in ("queued", "pending", "sending",
                               "ambiguous"):
        return
    eid = d.get("event_id")
    if not eid:
        return
    try:
        row = c.execute(select(discord_jobs).where(
            discord_jobs.c.event_id == eid)).mappings().first()
    except Exception:
        return
    if not row:
        return
    conf = row.get("confirmation") or {}
    status = row.get("status")
    if status == "sent":
        t["discord"] = {**d, "status": "delivered",
                        "message_id": conf.get("message_id"),
                        "delivered_at": conf.get("at"),
                        "route": conf.get("route") or row.get("route")}
    elif status == "suppressed":
        t["discord"] = {**d, "status": "failed",
                        "reason": (conf.get("reason")
                                   or conf.get("action")
                                   or "suppressed by publication gate"),
                        "route": row.get("route")}
    elif status == "failed":
        t["discord"] = {**d, "status": "failed",
                        "reason": str(conf)[:200],
                        "route": row.get("route")}
    elif status == "ambiguous":
        t["discord"] = {**d, "status": "ambiguous",
                        "route": row.get("route")}
    else:
        return
    db.put(c, key, t)


# ------------------------------------------------------------- scoring --

def _resolve_brk(t, basis_bid, basis_ts, reason, now):
    """Resolve the bracket ruler at an observed bid (funnel pub-shadow
    conventions: exit at bid - SLIPPAGE, same fee, stale or
    never-requoted marks flagged brk_data_gap)."""
    exit_px = round(basis_bid - SLIPPAGE, 2) if basis_bid else None
    if exit_px is not None and exit_px <= 0:
        exit_px = None
    if exit_px is None:
        return False
    entry = _num(t.get("entry")) or 0
    t["brk_exit"] = exit_px
    t["brk_exit_reason"] = reason
    t["brk_exited_at"] = now
    t["brk_pnl"] = (round((exit_px - entry) * 100 - 2 * FEE, 2)
                    if entry else None)
    quote_age = now - (basis_ts or 0)
    saw_after_entry = ((_num(t.get("last_quote_ts")) or 0)
                       > (_num(t.get("entered_at")) or 0))
    t["brk_data_gap"] = quote_age > STALE_EXIT_AGE or not saw_after_entry
    return True


def _close_flatten(db, c, key, t, q, now):
    """Resolve the flatten ruler (the primary outcome) at/after the
    15:45 ET flatten, mirroring zero_dte_paper._update_open's session
    flatten path including its quoteless force-close bound. Also
    settles a still-pending bracket at the same basis. Returns True
    when the record closed on this pass."""
    flatten_at = _num(t.get("flatten_at"))
    bid = _num((q or {}).get("bid"))
    exit_px = (bid or 0) - SLIPPAGE
    if exit_px <= 0:
        # No usable quote: stay open and retry — bounded by the same
        # force-close grace the funnel uses, then close as a data gap
        # at the last known mark (never a measured result).
        if not (flatten_at and now >= flatten_at + FORCE_CLOSE_AFTER_FLATTEN):
            return False
        last_bid = _num(t.get("last_bid")) or 0
        gap_px = (round(last_bid - SLIPPAGE, 2)
                  if last_bid > SLIPPAGE else None)
        entry = _num(t.get("entry")) or 0
        pnl = (round((gap_px - entry) * 100 - 2 * FEE, 2)
               if gap_px is not None and entry else None)
        t.update(status="closed", exit=gap_px, exited_at=now,
                 exit_reason="session flatten (data gap)", pnl=pnl,
                 data_gap=True)
        if t.get("brk_exit_reason") is None:
            if gap_px is not None and entry:
                t.update(brk_exit=gap_px,
                         brk_exit_reason="bracket close (flatten, data gap)",
                         brk_exited_at=now, brk_pnl=pnl, brk_data_gap=True)
            else:
                t.update(brk_exit_reason="bracket close (flatten, data gap)",
                         brk_exited_at=now, brk_pnl=None, brk_data_gap=True)
        db.put(c, key, t)
        return True
    entry = _num(t.get("entry")) or 0
    pnl = round((exit_px - entry) * 100 - 2 * FEE, 2)
    quote_age = now - (_num((q or {}).get("ts")) or 0)
    saw_after_entry = ((_num(t.get("last_quote_ts")) or 0)
                       > (_num(t.get("entered_at")) or 0))
    data_gap = quote_age > STALE_EXIT_AGE or not saw_after_entry
    t.update(status="closed", exit=round(exit_px, 2), exited_at=now,
             exit_reason="session flatten", pnl=pnl, data_gap=data_gap,
             exit_quote_age_s=round(quote_age, 1))
    if t.get("brk_exit_reason") is None:
        _resolve_brk(t, bid, _num((q or {}).get("ts")),
                     "bracket close (flatten)", now)
    db.put(c, key, t)
    return True


def update(db, c, now):
    """Advance open shadow records on the live quote stream: bracket
    touches resolve the brk_* ruler as they happen; the 15:45 ET
    flatten resolves the primary ruler and any pending bracket.
    Mirrors scanner_shadow.update + the funnel's dual-ruler
    maintenance, on this book's own records only."""
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        return 0
    closed = 0
    for key, t in records.items():
        if not isinstance(t, dict):
            continue
        _reconcile_discord(db, c, key, t)
        if t.get("entry") is None:
            continue
        flat_pending = t.get("status") == "open"
        brk_pending = t.get("brk_exit_reason") is None
        if not flat_pending and not brk_pending:
            continue
        q = zp._fresh_quote(db, c, t.get("symbol"), now, max_age=300)
        if q and (_num(q.get("ts")) or 0) > (_num(t.get("last_quote_ts")) or 0):
            t["last_quote_ts"] = _num(q.get("ts"))
            t["last_bid"] = _num(q.get("bid"))
            db.put(c, key, t)
        flatten_at = _num(t.get("flatten_at"))
        if brk_pending and not (flatten_at and now >= flatten_at):
            bid = _num((q or {}).get("bid"))
            entry = _num(t.get("entry"))
            if bid and entry:
                if bid >= entry * 1.5:
                    if _resolve_brk(t, bid, _num(q.get("ts")),
                                    "bracket target (+50%)", now):
                        db.put(c, key, t)
                elif bid <= entry * 0.5:
                    if _resolve_brk(t, bid, _num(q.get("ts")),
                                    "bracket stop (-50%)", now):
                        db.put(c, key, t)
            brk_pending = t.get("brk_exit_reason") is None
        if flat_pending and flatten_at and now >= flatten_at:
            if _close_flatten(db, c, key, t, q, now):
                closed += 1
    return closed


# ----------------------------------------------------------- scorecard --

def scorecard(db, c, cfg=None):
    """Running read for this book alone: per-ruler stats (combo_stats
    aggregation, the house convention), data-gap accounting, verdict
    progress against the frozen bar, and the early flag's state.
    Scored = closed, non-data_gap records; gaps never enter PF."""
    try:
        records = db.prefix(c, PREFIX)
    except Exception:
        records = {}
    totals = {"triggers": 0, "open": 0, "data_gaps": 0}
    flat_trades, brk_trades, recent = [], [], []
    crowd_flat, plain_flat = [], []
    discord = {"delivered": 0, "failed": 0, "queued": 0,
               "not_posted": 0, "other": 0}
    weeks = set()
    for key, t in records.items():
        if not isinstance(t, dict):
            continue
        totals["triggers"] += 1
        dstat = (t.get("discord") or {}).get("status")
        if dstat == "delivered":
            discord["delivered"] += 1
        elif dstat in ("failed", "queue_failed"):
            discord["failed"] += 1
        elif dstat in ("queued", "pending", "sending", "ambiguous"):
            discord["queued"] += 1
        elif dstat == "not_posted":
            discord["not_posted"] += 1
        else:
            discord["other"] += 1
        if t.get("status") == "open":
            totals["open"] += 1
        if t.get("data_gap"):
            totals["data_gaps"] += 1
        elif t.get("status") == "closed" and _num(t.get("pnl")) is not None:
            flat_trades.append(t)
            (crowd_flat if t.get("crowded") else plain_flat).append(t)
            d = t.get("session_date")
            if d:
                try:
                    iso = datetime.fromisoformat(d).isocalendar()
                    weeks.add((iso[0], iso[1]))
                except ValueError:
                    pass
        if not t.get("brk_data_gap") and _num(t.get("brk_pnl")) is not None:
            brk_trades.append({"pnl": t.get("brk_pnl")})
        recent.append(t)
    flat = combo_stats(flat_trades)
    brk = combo_stats(brk_trades)
    recent.sort(key=lambda t: _num(t.get("trigger_ts")) or 0, reverse=True)
    early_flag = (flat["trades"] >= EARLY_FLAG_MIN_TRADES
                  and flat["net"] <= EARLY_FLAG_NET)
    return {
        "totals": totals,
        "flatten_ruler": flat,
        "bracket_ruler": brk,
        # Crowding split (frozen registration): reported at the
        # verdict read alongside the headline, never gated on.
        "crowding_split": {
            "crowded": combo_stats(crowd_flat),
            "not_crowded": combo_stats(plain_flat),
        },
        # Trigger-card delivery accounting (2026-12-06 amendment):
        # an undelivered card is visible here and on the record,
        # never silently lost.
        "discord_delivery": discord,
        "weeks_scored": len(weeks),
        "verdict": {
            "bar": {"min_scored": VERDICT_MIN_SCORED,
                    "min_weeks": VERDICT_MIN_WEEKS,
                    "min_pf": VERDICT_MIN_PF,
                    "bracket_not_negative": True},
            "scored": flat["trades"],
            "scored_needed": max(0, VERDICT_MIN_SCORED - flat["trades"]),
            "weeks": len(weeks),
            "weeks_needed": max(0, VERDICT_MIN_WEEKS - len(weeks)),
            "pf_met": flat["pf"] is not None and flat["pf"] >= VERDICT_MIN_PF,
            "ready": (flat["trades"] >= VERDICT_MIN_SCORED
                      and len(weeks) >= VERDICT_MIN_WEEKS),
        },
        "early_flag": {"tripped": early_flag,
                       "net_floor": EARLY_FLAG_NET,
                       "min_trades": EARLY_FLAG_MIN_TRADES},
        "recent": [{
            "underlying": t.get("underlying"),
            "direction": t.get("direction"),
            "rule": t.get("trigger_rule"),
            "crowded": bool(t.get("crowded")),
            "watch_reasons": t.get("watch_reasons") or [],
            "discord": (t.get("discord") or {}).get("status"),
            "trigger_ts": t.get("trigger_ts"),
            "symbol": t.get("symbol"),
            "entry": t.get("entry"),
            "flat_pnl": t.get("pnl") if not t.get("data_gap") else None,
            "brk_pnl": (t.get("brk_pnl")
                        if not t.get("brk_data_gap") else None),
            "data_gap": bool(t.get("data_gap")),
            "status": t.get("status"),
        } for t in recent[:8]],
        "note": ("Measurement only — shadow records, no alerts, no "
                 "bookings. data_gap records are excluded from PF "
                 "(house rule). Verdict at >= 40 scored AND >= 8 "
                 "weeks: net > 0 and PF >= 1.20 on the flatten ruler, "
                 "bracket ruler not negative."),
    }


# The engine scan writes the trend_day:status row on every pass it
# runs (SCAN_THROTTLE = 20s) and returns early — writing nothing —
# when the flag is off, so a FRESH row is the engine's own
# attestation that the book is armed. Readers in processes whose
# Config cannot see the engine's flag (the dashboard, where
# TREND_DAY_WATCHER_ENABLED is not set) must source `enabled` from
# this row, never from their own Config. 300s is ~15 scan cadences:
# loose enough to ride out a normal engine redeploy, tight enough
# that a disabled or dead book stops claiming enabled in minutes.
STATUS_FRESH_S = 300


def enabled_from_status_row(last, now):
    """True only when the engine-written status row attests the
    scan is live: present, fresh (<= STATUS_FRESH_S old), and not
    explicitly stamped disabled. Rows written before the row
    carried an `enabled` stamp attest by presence + freshness —
    scan() only writes the row on a pass it actually ran."""
    if not isinstance(last, dict):
        return False
    at = last.get("at")
    if not at or (now - at) > STATUS_FRESH_S:
        return False
    return last.get("enabled", True) is not False


def status(db, c, cfg, now):
    """Production-verification surface: enablement, the last
    evaluation stamp the scan wrote, today's watch set and triggers,
    and the scorecard totals."""
    card = scorecard(db, c, cfg)
    last = {}
    try:
        last = db.get(c, "trend_day:status", {}) or {}
    except Exception:
        last = {}
    today = _day(now)
    return {
        "enabled": bool(getattr(cfg, "trend_day_watcher", False)),
        "at": now,
        "last_eval_at": last.get("at"),
        "today": ({"date": today,
                   "watch": last.get("watch") or [],
                   "watch_count": len(last.get("watch") or []),
                   "watch_exclusions": last.get("watch_exclusions") or {},
                   "triggers": last.get("triggers") or []}
                  if last.get("date") == today else
                  {"date": today, "watch": [], "watch_count": 0,
                   "watch_exclusions": {}, "triggers": []}),
        "totals": card["totals"],
        "flatten_ruler": card["flatten_ruler"],
        "bracket_ruler": card["bracket_ruler"],
        "crowding_split": card["crowding_split"],
        "discord_delivery": card["discord_delivery"],
        "verdict": card["verdict"],
        "early_flag": card["early_flag"],
        "basis": ("Shadow evidence only: trend-day triggers on the "
                  "162-name list, scored on the ±50% bracket and "
                  "15:45 ET flatten rulers. No trades, no alerts."),
    }


# ---------------------------------------------------------------- scan --

def scan(db, c, cfg, now=None):
    """Throttled engine pass: maintain open records' scoring (and
    their trigger-card delivery receipts) on every pass; run
    detection inside RTH from 09:45 ET. Writes the status row every
    pass so the book's liveness is verifiable from the page."""
    now = now or time.time()
    if not getattr(cfg, "trend_day_watcher", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, "trend_day:scanned_at", 0) or 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, "trend_day:scanned_at", now)
    closed = update(db, c, now)
    opened = 0
    watch = []
    exclusions = {}
    try:
        hours = _session(_day(now))
    except Exception:
        hours = None
    if hours and hours[0] + 900 <= now < hours[1]:
        try:
            opened, watch, exclusions = detect_and_open(db, c, cfg, now)
        except Exception:
            opened, watch, exclusions = 0, [], {}
    if not exclusions:
        # Surface the day's filter tally on every pass, not only
        # the passes that ran detection (the readout reads the
        # status row, and the tally is part of today's picture).
        try:
            cached = db.get(c, "trend_day:watch:" + _day(now))
            if isinstance(cached, dict):
                exclusions = cached.get("exclusions") or {}
        except Exception:
            pass
    triggers_today = []
    try:
        for key, t in db.prefix(c, PREFIX).items():
            if isinstance(t, dict) and t.get("session_date") == _day(now):
                triggers_today.append(t.get("underlying"))
    except Exception:
        pass
    db.put(c, "trend_day:status", {
        "at": now, "date": _day(now), "enabled": True, "watch": watch,
        "watch_exclusions": exclusions,
        "triggers": sorted(x for x in triggers_today if x)})
    return {"ran": True, "opened": opened, "closed": closed}


# ============================================================ DETECTOR ==
# FROZEN 2026-12-06 (registration:
# files/trend-day-watcher-registration-2026-12-05.md). Do not tune.
# AMENDED 2026-12-07 at Josh's direction (registration amendment,
# same file): (1) watch admission is gated on a same-day expiry
# existing in the morning chain_open snapshot — the frozen paths
# below evaluate unchanged on the names that pass; (2) trigger
# pricing uses the chain-refresh rendezvous with a bounded wait
# (see RENDEZVOUS_WAIT_S / _quote_rendezvous in the recording
# section). Trigger rules, thresholds, and rulers are untouched.
# The design was revised pre-freeze at Josh's direction: first to
# this early-catch two-stage form, then the CROWDING watch path was
# added after the 2026-12-05 forensic dig of our own stored data —
# Friday 2026-12-04's chain_open positioning (call-crowded overhead
# over gap-up opens, thin put OI beneath; the dud HD the mirror
# image) was the only stored source that separated the faders
# before the open.
#
# WATCH (built once per day, from 09:45 ET): since the 2026-12-07
# amendment, a name is a candidate only if the morning chain_open
# snapshot lists an expiry dated today for it (the book prices a
# contract expiring today or nothing). A candidate enters today's
# watch set on ANY of — gap >= 0.75% vs prior close (either
# direction); a >= 3% move in the prior session; presence on
# today's TraderMatrix Best Setups board (the state-row cache the
# pick checker maintains); or CROWDED: a >= 0.40% gap whose morning
# chain_open snapshot shows the fragility profile (below). The
# admission paths are recorded on every trigger record; `crowded`
# in particular, so the verdict read can split on the screen.
#
# TRIGGER (first per name per day, watched names only), whichever
# fires first:
#   (a) RANGE-BREAK, from 09:45 ET: five consecutive completed
#       1-minute bars closing beyond the same side of the 15-minute
#       opening range, with early volume pace >= 1.2x the prior
#       session's same-window pace (cumulative volume through the
#       earlier of the trigger bar and 10:00 ET, both sessions).
#   (b) GRIND, from 10:15 ET: >= 85% of the session's bars so far
#       closed on one side of their causal session VWAP, and price
#       >= 0.75% from the session open in that direction.
# Direction is the break / grind direction (gap-fade and continuation
# both count — Friday's clean trends all gapped up and failed down).
#
# CROWDING (watch path d): the chain_open snapshot fires 09:35 ET,
# before the 09:45 watch build. Its OI is prior positioning by
# construction (~2 sessions old — the registration says so); the
# screen reads the NEAREST expiry only. Gap-up fragility: put/call
# OI ratio <= 0.65 AND the largest single call-OI strike within
# +3% above the snapshot's spot carries >= 1,000 contracts. The
# gap-down mirror: P/C >= 1.55 AND the largest put-OI strike within
# -3% below spot >= 1,000. A missing snapshot or missing OI fields
# simply never admit — the path must never error the scan.

WATCH_GAP_PCT = 0.0075
WATCH_PRIOR_MOVE_PCT = 0.03
CROWD_GAP_PCT = 0.0040
CROWD_PC_UP_MAX = 0.65
CROWD_PC_DN_MIN = 1.55
CROWD_WALL_MIN_OI = 1000
CROWD_WALL_BAND = 0.03
OR_MINUTES = 15
BREAK_SUSTAIN_BARS = 5
PACE_MIN = 1.2
PACE_WINDOW_S = 30 * 60
GRIND_FROM_S = 45 * 60  # 10:15 ET on a 09:30 open
GRIND_VWAP_FRAC = 0.85
GRIND_MOVE_PCT = 0.0075


def universe_symbols(cfg=None):
    """The 162-name list (compass/watchlist.txt via universe.py)."""
    try:
        from .universe import saved_watchlist
        names = saved_watchlist()
        if names:
            return names
    except Exception:
        pass
    return tuple(getattr(cfg, "watch_symbols", ()) or ())


def _bars_by_day(db, c, symbol, now):
    """Stored 1-minute bars grouped by NY date, RTH only, ascending.
    Returns {date_str: [bar payloads with 'ts']} newest dates last."""
    try:
        rows = db.recent(c, "bar", symbol, limit=8000, since=now - 5 * 86400)
    except Exception:
        return {}
    by_day = {}
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("payload"), dict):
            continue
        ts = _num(r.get("ts"))
        if ts is None:
            continue
        by_day.setdefault(_day(ts), []).append((ts, r["payload"]))
    out = {}
    for dstr, items in by_day.items():
        try:
            hours = _session(dstr)
        except Exception:
            hours = None
        if not hours:
            continue
        bars = [{"ts": ts, **p} for ts, p in items
                if hours[0] <= ts < hours[1]]
        bars.sort(key=lambda b: b["ts"])
        if bars:
            out[dstr] = bars
    return out


def _tm_board_tickers(db, c):
    """Tickers on today's TraderMatrix Best Setups board, read from
    the state-row cache only (never an in-tick fetch)."""
    try:
        cached = db.get(c, "tradermatrix:best_setups", {}) or {}
    except Exception:
        return set()
    boards = cached.get("boards") or {}
    out = set()
    for horizon in ("today", "swing"):
        board = boards.get(horizon) or {}
        for side in ("bullish", "bearish"):
            for row in board.get(side) or []:
                if isinstance(row, dict):
                    t = row.get("ticker") or row.get("symbol")
                    if t:
                        out.add(str(t).upper())
    return out


def _chain_open_snapshot(db, c, symbol, date_str, now):
    """Today's chain_open archive payload for `symbol` (exact date),
    read with the overnight_omc export pattern. None when the
    snapshot has not landed or carries no payload for the date —
    the crowding path treats every failure as 'does not admit'."""
    try:
        after = 0
        while True:
            rows = db.export_events(c, "chain_open", symbol=symbol,
                                    since=now - 3 * 86400,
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


def crowding_profile(payload):
    """Nearest-expiry positioning profile of a chain_open payload:
    put/call OI totals and the largest single-strike OI wall within
    +/-CROWD_WALL_BAND of the snapshot's own spot, each side. Pure;
    None when the payload cannot support the screen."""
    if not isinstance(payload, dict):
        return None
    spot = _num(payload.get("underlying_close"))
    contracts = payload.get("contracts") or []
    if not spot or not contracts:
        return None
    date_str = payload.get("date") or ""
    expiries = sorted({str(o.get("expiry")) for o in contracts
                       if isinstance(o, dict) and o.get("expiry")})
    expiries = [e for e in expiries if e >= date_str]
    if not expiries:
        return None
    expiry = expiries[0]
    put_oi = call_oi = 0.0
    top_call = (None, 0.0)
    top_put = (None, 0.0)
    for o in contracts:
        if not isinstance(o, dict) or str(o.get("expiry")) != expiry:
            continue
        strike = _num(o.get("strike"))
        if strike is None:
            continue
        oi = _num(o.get("oi")) or 0.0
        typ = str(o.get("type") or "").lower()
        if typ == "put":
            put_oi += oi
            if spot * (1 - CROWD_WALL_BAND) <= strike < spot \
                    and oi > top_put[1]:
                top_put = (strike, oi)
        elif typ == "call":
            call_oi += oi
            if spot < strike <= spot * (1 + CROWD_WALL_BAND) \
                    and oi > top_call[1]:
                top_call = (strike, oi)
    if put_oi <= 0 and call_oi <= 0:
        return None
    return {"expiry": expiry, "spot": spot,
            "put_oi": put_oi, "call_oi": call_oi,
            "pc_ratio": (put_oi / call_oi) if call_oi > 0 else None,
            "top_call_wall": {"strike": top_call[0], "oi": top_call[1]},
            "top_put_wall": {"strike": top_put[0], "oi": top_put[1]}}


def crowding_admits(payload, gap_pct):
    """The frozen fragility screen over a chain_open payload and the
    day's signed gap. Returns the profile (with the admitting side)
    when the name is crowding-admitted, else None."""
    if gap_pct is None or abs(gap_pct) < CROWD_GAP_PCT:
        return None
    prof = crowding_profile(payload)
    if prof is None:
        return None
    pc = prof["pc_ratio"]
    if pc is None:
        return None
    if gap_pct > 0 and pc <= CROWD_PC_UP_MAX \
            and prof["top_call_wall"]["oi"] >= CROWD_WALL_MIN_OI:
        return {**prof, "side": "up"}
    if gap_pct < 0 and pc >= CROWD_PC_DN_MIN \
            and prof["top_put_wall"]["oi"] >= CROWD_WALL_MIN_OI:
        return {**prof, "side": "down"}
    return None


def _chain_open_snapshots(db, c, today, now):
    """All of today's chain_open payloads as {symbol: payload}, in
    one paged pass — the bulk form of _chain_open_snapshot's read
    pattern. The expiry filter needs every name's listed
    expiries, and the per-symbol export done 162 times inside
    the watch build is the same read at 162x the round trips.
    Any failure degrades to whatever was collected (a name with
    no collected payload is excluded as no_chain_snapshot, the
    conservative side)."""
    out = {}
    try:
        after = 0
        while True:
            rows = db.export_events(c, "chain_open",
                                    since=now - 3 * 86400,
                                    after_id=after, limit=500)
            if not rows:
                break
            for r in rows:
                if not isinstance(r, dict):
                    continue
                after = r.get("id") or after
                payload = r.get("payload")
                if isinstance(payload, dict) \
                        and (payload.get("date") or "") == today:
                    sym = r.get("symbol") or payload.get("symbol")
                    if sym:
                        out[str(sym)] = payload
            if len(rows) < 500:
                break
    except Exception:
        pass
    return out


def _listed_expiries(payload):
    """The expiry dates a chain_open payload lists contracts for."""
    if not isinstance(payload, dict):
        return set()
    return {str(o.get("expiry")) for o in payload.get("contracts") or []
            if isinstance(o, dict) and o.get("expiry")}


def build_watch_with_exclusions(db, c, cfg, now):
    """Today's watch set plus the expiry filter's exclusion tally:
    ({symbol: [reasons]}, {"no_chain_snapshot": n,
    "no_same_day_expiry": n}).

    EXPIRY FILTER (2026-12-07 amendment, layer 1): admission
    first requires the name to list an option expiry dated THIS
    session in the morning chain_open snapshot — the book prices
    a contract expiring today or it prices nothing, and on
    Mon/Wed most of the universe carries Friday-weekly (or
    sparser) calendars only. A name with no snapshot on record
    is excluded too (no evidence of a same-day expiry); both
    exclusions are counted by reason so the record shows the
    filter working. All other admission paths are unchanged and
    evaluate exactly as before, on the names that pass."""
    today = _day(now)
    tm = _tm_board_tickers(db, c)
    snapshots = _chain_open_snapshots(db, c, today, now)
    watch = {}
    exclusions = {"no_chain_snapshot": 0, "no_same_day_expiry": 0}
    for symbol in universe_symbols(cfg):
        snap = snapshots.get(symbol)
        if snap is None:
            exclusions["no_chain_snapshot"] += 1
            continue
        if today not in _listed_expiries(snap):
            exclusions["no_same_day_expiry"] += 1
            continue
        reasons = []
        if symbol in tm:
            reasons.append("tm_best_setups")
        by_day = _bars_by_day(db, c, symbol, now)
        dates = sorted(by_day)
        past = [d for d in dates if d < today]
        gap_pct = None
        if past:
            prior_close = _num(by_day[past[-1]][-1].get("c"))
            if today in by_day and prior_close:
                open_px = _num(by_day[today][0].get("o"))
                if open_px:
                    gap_pct = open_px / prior_close - 1
                    if abs(gap_pct) >= WATCH_GAP_PCT:
                        reasons.append("gap")
            if len(past) >= 2 and prior_close:
                prev_close = _num(by_day[past[-2]][-1].get("c"))
                if prev_close and abs(prior_close / prev_close - 1) \
                        >= WATCH_PRIOR_MOVE_PCT:
                    reasons.append("prior_mover")
        if gap_pct is not None and abs(gap_pct) >= CROWD_GAP_PCT:
            if crowding_admits(snap, gap_pct):
                reasons.append("crowded")
        if reasons:
            watch[symbol] = reasons
    return watch, exclusions


def build_watch(db, c, cfg, now):
    """Today's watch set: {symbol: [reasons]}. Built from data Compass
    already holds — today's gap vs prior close and the prior session's
    move from stored bars, the TM board from its cache row, and the
    crowding screen over the morning chain_open snapshot."""
    watch, _exclusions = build_watch_with_exclusions(db, c, cfg, now)
    return watch


def _pace(today_bars, prior_bars, open_ts, bar_end):
    """Early volume pace: cumulative volume through the earlier of
    `bar_end` and 30 minutes after the open, today vs the prior
    session's same elapsed window. None when either side is missing."""
    window_end = min(bar_end, open_ts + PACE_WINDOW_S)
    elapsed = window_end - open_ts
    if elapsed <= 0:
        return None
    cum_today = sum(_num(b.get("v")) or 0 for b in today_bars
                    if b["ts"] + 60 <= window_end)
    if not prior_bars:
        return None
    prior_open = prior_bars[0]["ts"]
    cum_prior = sum(_num(b.get("v")) or 0 for b in prior_bars
                    if b["ts"] + 60 <= prior_open + elapsed)
    if cum_prior <= 0:
        return None
    return cum_today / cum_prior


def evaluate_symbol(today_bars, prior_bars):
    """Pure trigger evaluation over one session's completed 1-minute
    bars (ascending, RTH). Returns the first trigger dict or None.
    Bar timestamps are bar starts; a trigger stamps at the completing
    bar's close (ts + 60)."""
    if not today_bars:
        return None
    open_ts = today_bars[0]["ts"]
    open_px = _num(today_bars[0].get("o"))
    if not open_px:
        return None
    or_bars = [b for b in today_bars if b["ts"] < open_ts + OR_MINUTES * 60]
    if len(or_bars) < OR_MINUTES:
        return None
    or_high = max(_num(b.get("h")) or 0 for b in or_bars)
    or_low = min(_num(b.get("l")) or float("inf") for b in or_bars)
    run_up = run_dn = 0
    cum_pv = cum_v = 0.0
    above = below = seen = 0
    for i, b in enumerate(today_bars):
        close = _num(b.get("c"))
        if close is None:
            run_up = run_dn = 0
            continue
        seen += 1
        vol = _num(b.get("v")) or 0
        tp = ((_num(b.get("h")) or close) + (_num(b.get("l")) or close)
              + close) / 3.0
        cum_pv += tp * vol
        cum_v += vol
        vwap = cum_pv / cum_v if cum_v > 0 else close
        if close > vwap:
            above += 1
        elif close < vwap:
            below += 1
        bar_end = b["ts"] + 60
        if b["ts"] >= open_ts + OR_MINUTES * 60:
            # (a) range-break: consecutive-minute closes beyond one
            # side of the opening range (a missing minute breaks the
            # run — the bars here are the stored series, gaps and all).
            prev_ts = today_bars[i - 1]["ts"] if i else None
            contiguous = prev_ts is not None and b["ts"] - prev_ts == 60
            if close > or_high:
                run_up = run_up + 1 if contiguous else 1
                run_dn = 0
            elif close < or_low:
                run_dn = run_dn + 1 if contiguous else 1
                run_up = 0
            else:
                run_up = run_dn = 0
            if run_up >= BREAK_SUSTAIN_BARS or run_dn >= BREAK_SUSTAIN_BARS:
                pace = _pace(today_bars[:i + 1], prior_bars, open_ts, bar_end)
                if pace is not None and pace >= PACE_MIN:
                    direction = "up" if run_up >= BREAK_SUSTAIN_BARS else "down"
                    return {"rule": "range_break", "direction": direction,
                            "trigger_ts": bar_end, "spot": close,
                            "evidence": {
                                "or_high": or_high, "or_low": or_low,
                                "sustain_bars": BREAK_SUSTAIN_BARS,
                                "pace": round(pace, 3),
                                "open": open_px}}
            # (b) grind: dominant causal-VWAP side + distance from open.
            if bar_end >= open_ts + GRIND_FROM_S and seen:
                if above / seen >= GRIND_VWAP_FRAC \
                        and close >= open_px * (1 + GRIND_MOVE_PCT):
                    return {"rule": "grind", "direction": "up",
                            "trigger_ts": bar_end, "spot": close,
                            "evidence": {
                                "vwap_frac": round(above / seen, 3),
                                "move_pct": round(close / open_px - 1, 4),
                                "open": open_px}}
                if below / seen >= GRIND_VWAP_FRAC \
                        and close <= open_px * (1 - GRIND_MOVE_PCT):
                    return {"rule": "grind", "direction": "down",
                            "trigger_ts": bar_end, "spot": close,
                            "evidence": {
                                "vwap_frac": round(below / seen, 3),
                                "move_pct": round(close / open_px - 1, 4),
                                "open": open_px}}
    return None


def detect_and_open(db, c, cfg, now):
    """Build (or reuse) today's watch set and open a shadow record
    for each watched name whose first trigger has completed. Returns
    (opened, watch_names, exclusions). The watch set is cached per
    session date — it is a 09:45 snapshot by design; the expiry
    filter's exclusion tally is cached with it."""
    today = _day(now)
    cache_key = "trend_day:watch:" + today
    cached = db.get(c, cache_key)
    if isinstance(cached, dict) and cached.get("watch") is not None:
        watch = cached["watch"]
        exclusions = cached.get("exclusions") or {}
    else:
        watch, exclusions = build_watch_with_exclusions(db, c, cfg, now)
        db.put(c, cache_key, {"watch": watch, "built_at": now,
                              "exclusions": exclusions})
    opened = 0
    for symbol in sorted(watch):
        key = "%s%s-%s" % (PREFIX, today, symbol)
        if db.get(c, key):
            continue
        by_day = _bars_by_day(db, c, symbol, now)
        past = [d for d in sorted(by_day) if d < today]
        if today not in by_day or not past:
            continue
        trigger = evaluate_symbol(by_day[today], by_day[past[-1]])
        if not trigger:
            continue
        # The record carries its watch admission paths (frozen
        # registration) — the crowding split at the verdict read
        # depends on them being stamped at birth, not reconstructed.
        trigger = dict(trigger)
        reasons = list(watch[symbol])
        trigger["watch_reasons"] = reasons
        trigger["crowded"] = "crowded" in reasons
        if trigger["crowded"]:
            trigger["crowd_evidence"] = _crowd_evidence(
                db, c, symbol, today, now, by_day, past)
        if open_record(db, c, cfg, now, symbol, trigger):
            opened += 1
    return opened, sorted(watch), exclusions


def _crowd_evidence(db, c, symbol, today, now, by_day, past):
    """Re-derive the crowding evidence for a crowding-admitted name
    at trigger time (same snapshot, same screen — deterministic).
    None if anything is unavailable; the record still carries the
    `crowded` flag from the watch set itself."""
    try:
        prior_close = _num(by_day[past[-1]][-1].get("c"))
        open_px = _num(by_day[today][0].get("o"))
        if not prior_close or not open_px:
            return None
        snap = _chain_open_snapshot(db, c, symbol, today, now)
        if snap is None:
            return None
        return crowding_admits(snap, open_px / prior_close - 1)
    except Exception:
        return None
