"""Paper trading for 0DTE signals: 1 contract each, same-session only.

Two signal sources feed one paper book:
1. SPY morning plan — when the brief confirms CALL/PUT SETUP CONFIRMED, buy
   1 contract of the referenced 0DTE option at the ask (+1c slippage). Exit
   when SPY touches the plan's target/stop, or at the option flatten.
2. 0DTE scanner alerts — buy 1 contract of the alerted 0DTE contract at the
   ask (+1c). Exit at +50% / -50% of entry premium, or at the option flatten.

0DTE options expire the same day and equity options stop trading at 3:00pm
CT, so the flatten is OPTION_FLATTEN_MIN before the equity close (2:55pm CT
by default) — not the 3:45pm CT futures flatten. Nothing is ever held
overnight. No new entries inside the last hour of the session.

Trade keys: trade:0dte-*. Read-only aggregations live in compass/simple.py.
"""

import re
import time

from sqlalchemy import select

from . import odte_book, scanner_shadow
from .market import day, session
from .store import events

FEE = 0.65
SLIPPAGE = 0.01
SCAN_THROTTLE = 60
ENTRY_CUTOFF_SEC = 3600  # no new 0DTE paper trades in the last hour

_p = events.c.payload

# Listed option contracts only (OCC, optional Massive "O:" prefix). A bare
# underlying ticker here means the alert producer was buggy; booking it would
# create a phantom trade priced off the stock (earnings play, 2026-10-19).
_OPTION_SYMBOL = re.compile(r"^(?:O:)?[A-Z.]+\d{6}[CP]\d{8}$")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _gex_vex_at_entry(db, c, underlying):
    """Capture current GEX/VEX for divergence analysis (Discord heuristic test).

    Returns dict with gex, vex, and divergence flag. Used to test whether
    GEX/VEX divergences predict reversals at 0DTE entry points.
    """
    try:
        exp = db.get(c, "exposure:" + underlying) or {}
        gex = _num(exp.get("gex"))
        vex = _num(exp.get("vex"))
        # Divergence: GEX and VEX have opposite signs with meaningful magnitude
        divergent = (
            gex is not None and vex is not None
            and gex != 0 and vex != 0
            and (gex > 0) != (vex > 0)
            and abs(vex) >= 5000  # per the heuristic: ignore small VEX
        )
        return {"gex": gex, "vex": vex, "gex_vex_divergent": divergent}
    except Exception:
        return {"gex": None, "vex": None, "gex_vex_divergent": False}


def _fresh_quote(db, c, symbol, now, max_age=120):
    try:
        q = db.get(c, "quote:" + symbol) or {}
    except Exception:
        return None
    if not isinstance(q, dict):
        return None
    bid, ask = _num(q.get("bid")), _num(q.get("ask"))
    ts = _num(q.get("ts")) or 0
    if not bid or not ask or bid <= 0 or ask <= 0:
        return None
    if now - ts > max_age:
        return None
    return q


def _flatten_at(now, cfg):
    try:
        hours = session(day(now))
    except Exception:
        return None
    if not hours:
        return None
    mins = getattr(cfg, "option_flatten_min", 5) or 5
    return hours[1] - mins * 60


def _open(db, c, key, rec):
    if db.get(c, key):
        return False
    db.put(c, key, rec)
    return True


def _booking_rejected(db, c, now, alert_key, family, underlying, symbol,
                      reason, quote_ev):
    """A priced candidate stopped by a book gate (respec sections 4 /
    7.4): recorded as an event with the reason token and the consulted
    quote's evidence — never as a state row. The cell's denominator is
    its alerts plus its data_gap rows; a gate rejection is neither a
    booking nor a data gap."""
    try:
        db.append(c, "alert", "zero_dte_paper", underlying, now, {
            "status": "booking_rejected", "reason": reason,
            "family": family, "underlying": underlying, "symbol": symbol,
            "alert_key": alert_key, "quote_evidence": quote_ev,
        }, "booking-rejected:%s" % (alert_key or symbol))
    except Exception:
        pass


def _open_spy_plans(db, c, now, flatten_at):
    """Open paper trades on newly confirmed SPY plans."""
    since = db.get(c, "zero_dte_paper:spy_ts", 0) or 0
    if not since:
        since = now  # no backfill: historical option quotes are gone
    try:
        rows = c.execute(select(events).where(
            events.c.kind == "alert",
            events.c.source == "spy_brief",
            events.c.ts > since,
        ).order_by(events.c.ts.asc()).limit(20)).mappings()
    except Exception:
        return 0
    opened = 0
    for r in rows:
        ts = _num(r.get("ts")) or 0
        db.put(c, "zero_dte_paper:spy_ts", max(ts, db.get(c, "zero_dte_paper:spy_ts", 0) or 0))
        rep = r.get("payload") or {}
        if not isinstance(rep, dict):
            continue
        decision = str(rep.get("decision") or "")
        if not decision.endswith("SETUP CONFIRMED"):
            continue
        side = "call" if decision.startswith("CALL") else "put" if decision.startswith("PUT") else None
        if not side:
            continue
        plan = (rep.get("plans") or {}).get(side) or {}
        opt = (rep.get("options") or {}).get(side) or {}
        symbol = opt.get("symbol")
        if not symbol or _num(plan.get("target")) is None or _num(plan.get("stop")) is None:
            continue
        key = "trade:0dte-spy-%s-%s" % (day(ts), side)
        if db.get(c, key):
            continue
        q = _fresh_quote(db, c, symbol, now)
        if not q:
            continue
        entry = _num(q.get("ask")) + SLIPPAGE
        # Paper-trade both target rules side by side (since 2026-10-06):
        # the wall-aware default and the blind 2R, same entry, different targets.
        targets = [("wall", _num(plan.get("target")))]
        t2r = _num(plan.get("target_2r"))
        if t2r is not None and plan.get("target_rule") == "wall" and abs(t2r - targets[0][1]) > 0.01:
            targets.append(("2r", t2r))
        for rule, tgt in targets:
            rkey = "%s-%s" % (key, rule) if len(targets) > 1 else key
            if db.get(c, rkey):
                continue
            rec = {
                "id": rkey, "kind": "spy_plan", "symbol": symbol, "underlying": "SPY",
                "side": "long", "qty": 1, "multiplier": 100,
                "entry": round(entry, 2), "entered_at": now,
                "target_spy": tgt, "stop_spy": _num(plan.get("stop")),
                "target_rule": rule,
                "decision": decision, "plan_ts": ts,
                "status": "open", "fee": FEE, "flatten_at": flatten_at,
                **_gex_vex_at_entry(db, c, "SPY"),
            }
            if _open(db, c, rkey, rec):
                opened += 1
    return opened


def _find_0dte_contract(db, c, underlying, strike, typ, now):
    """Find today's contract for the alerted strike/type in the chain snapshot."""
    try:
        chain = db.get(c, "chain:" + underlying) or {}
    except Exception:
        return None
    contracts = chain.get("contracts") or []
    today = day(now)
    for o in contracts:
        if not isinstance(o, dict):
            continue
        if o.get("expiry") != today:
            continue
        if _num(o.get("strike")) != _num(strike):
            continue
        if str(o.get("type") or "").lower() != str(typ or "").lower():
            continue
        if o.get("symbol"):
            return o
    return None


def _open_scanner(db, c, now, flatten_at, cfg=None):
    """Open paper trades on new 0DTE scanner alerts.

    Seat/shadow split (2026-10-25): scanner-family alerts book only from
    a seated family x name cell (compass/scanner_shadow.py); every other
    scanner cell opens a shadow record whose hypothetical outcome is
    scored instead. Non-scanner producers (no family) book as before.

    Whole-list book (2026-11-01): scanner-family outcomes pass the
    unified G1-G4 gate set (compass/odte_book.py) at this booking
    decision — the same set engine.options evaluated pre-publication.
    Under the respec's default configuration nobody is seated, so
    scanner alerts produce gate-checked shadow records until a name
    graduates and is seated by operator action."""
    since = db.get(c, "zero_dte_paper:scan_ts", 0) or 0
    if not since:
        since = now  # no backfill
    try:
        rows = c.execute(select(events).where(
            events.c.kind == "alert",
            events.c.ts > since,
            _p["publication"]["category"].as_string() == "options_0dte",
        ).order_by(events.c.ts.asc()).limit(50)).mappings()
    except Exception:
        return 0
    opened = 0
    for r in rows:
        ts = _num(r.get("ts")) or 0
        db.put(c, "zero_dte_paper:scan_ts", max(ts, db.get(c, "zero_dte_paper:scan_ts", 0) or 0))
        payload = r.get("payload") or {}
        pub = payload.get("publication") or {}
        contract = pub.get("contract") or {}
        family = scanner_shadow.alert_family(payload)
        symbol = contract.get("symbol")
        if not (symbol and _OPTION_SYMBOL.match(str(symbol))):
            # Missing OR not an option contract (e.g. a bare underlying from
            # a buggy producer): fall back to a chain lookup by strike/type.
            # Fail closed — never book a non-option symbol as an option.
            o = _find_0dte_contract(db, c, contract.get("underlying"),
                                    contract.get("strike"), contract.get("type"), now)
            symbol = (o or {}).get("symbol")
        if not symbol:
            continue
        # Dual-ruler scoring (2026-11-25): the setup's published premium
        # stop/target and exit deadline, captured for the parallel
        # published-ruler outcome (pub_* keys on the record). Two
        # producer namings: the setup-study trial payload carries the
        # simulation.bracket premium levels as 'stop' / 'target' with
        # the session-close 'flatten_at'; idea-style payloads carry
        # 'premium_stop' / 'premium_target' / 'exit_deadline'. Same
        # precedence alert_ownership's format_message renders with.
        # Extracted BEFORE the seat/shadow branch (2026-12-03 fix):
        # since the 2026-11-01 respec, unseated funnel trades book as
        # shadow records, so the levels must be stamped there too —
        # stamping only the fall-through booking below left the
        # dual-ruler population permanently empty (the shadow record
        # carried no levels, its outcome was never maintained, and
        # simple.py never read the shadow prefix). Levels absent or
        # failing the 0 < stop < target sanity check -> bracket-only
        # scoring, exactly as before.
        pub_stop = _num(payload.get("premium_stop"))
        if pub_stop is None:
            pub_stop = _num(payload.get("stop"))
        pub_target = _num(payload.get("premium_target"))
        if pub_target is None:
            pub_target = _num(payload.get("target"))
        pub_deadline = _num(payload.get("exit_deadline"))
        if pub_deadline is None:
            pub_deadline = _num(payload.get("flatten_at"))
        pub_fields = None
        if (pub_stop is not None and pub_target is not None
                and 0 < pub_stop < pub_target):
            pub_fields = {"pub_stop": pub_stop, "pub_target": pub_target}
            if pub_deadline is not None:
                pub_fields["pub_deadline"] = pub_deadline
        key = "trade:0dte-scan-%s" % (r.get("key") or int(ts))
        if family is not None:
            # Unified booking gates (respec 2026-11-01, section 7): ONE
            # gate set for every scanner-book outcome, evaluated here on
            # the quote consulted at THIS decision — decision-time
            # freshness (age <= 60s, the book standard Stage 1 set),
            # then G2-G3 via odte_book.evaluate_candidate (the same call
            # engine.options made before publishing), then G4 caps for
            # seated bookings. This closes the audit gap: this consumer
            # previously booked with NO spread re-check.
            seated = scanner_shadow.is_seated(
                family, contract.get("underlying"), cfg)
            raw_q = db.get(c, "quote:" + symbol)
            q = _fresh_quote(db, c, symbol, now, max_age=60)
            if not q:
                # Quote-gate failure keeps the Task-003 accounting: a
                # seated alert records a closed data_gap row under the
                # seat book's trade key (denominator parity with the
                # shadow path, which records the identical case as a
                # data_gap shadow record). The consulted quote row —
                # however old — is stamped on the record either way.
                if seated:
                    if not db.get(c, key):
                        rec = scanner_shadow.new_record(
                            db, c, key, payload, family,
                            contract.get("underlying"), symbol, None,
                            now, ts, flatten_at, alert_key=r.get("key"),
                            quote=raw_q)
                        rec["kind"] = "scanner"
                        _open(db, c, key, rec)
                else:
                    skey = "%sscan-%s" % (scanner_shadow.SHADOW_PREFIX,
                                          r.get("key") or int(ts))
                    if not db.get(c, skey):
                        rec = scanner_shadow.new_record(
                            db, c, skey, payload, family,
                            contract.get("underlying"), symbol, None,
                            now, ts, flatten_at, alert_key=r.get("key"),
                            quote=raw_q, pub_fields=pub_fields)
                        _open(db, c, skey, rec)
                continue
            gate_ok, gate_why, gate_det = odte_book.evaluate_candidate(
                db, c, contract.get("underlying"), q,
                payload.get("signal_price"), now)
            if not gate_ok:
                _booking_rejected(db, c, now, r.get("key"), family,
                                  contract.get("underlying"), symbol,
                                  gate_why,
                                  odte_book.quote_evidence(q, now))
                continue
            planned = gate_det.get("planned_max_loss")
            if not seated:
                # Shadow cell: record the alert and score the
                # hypothetical outcome (scanner_shadow), with the
                # consulted quote stamped on the record.
                skey = "%sscan-%s" % (scanner_shadow.SHADOW_PREFIX,
                                      r.get("key") or int(ts))
                if not db.get(c, skey):
                    entry = round(_num(q.get("ask")) + SLIPPAGE, 2)
                    rec = scanner_shadow.new_record(
                        db, c, skey, payload, family,
                        contract.get("underlying"), symbol, entry, now,
                        ts, flatten_at, alert_key=r.get("key"), quote=q,
                        pub_fields=pub_fields)
                    rec["selection_quote"] = payload.get("selection_quote")
                    try:
                        from .entry_evidence import build as _build_evidence
                        rec["evidence"] = _build_evidence(
                            db, c, contract.get("underlying"), now)
                    except Exception:
                        rec["evidence"] = None
                    _open(db, c, skey, rec)
                continue
            cap_ok, cap_why = odte_book.check_caps(
                db, c, contract.get("underlying"), planned, now)
            if not cap_ok:
                _booking_rejected(db, c, now, r.get("key"), family,
                                  contract.get("underlying"), symbol,
                                  cap_why,
                                  odte_book.quote_evidence(q, now))
                continue
            if db.get(c, key):
                continue
            # Fall through to the booking below with q/planned set.
        else:
            if db.get(c, key):
                continue
            q = _fresh_quote(db, c, symbol, now)
            if not q:
                continue
            planned = None
        entry = _num(q.get("ask")) + SLIPPAGE
        dte = odte_book.contract_dte(contract.get("expiry"), now)
        # Dual-ruler levels were extracted above, before the
        # seat/shadow branch (pub_fields); _update_open maintains the
        # published-ruler shadow outcome on this record.
        rec = {
            "id": key, "kind": "scanner", "symbol": symbol,
            "family": family,
            "underlying": contract.get("underlying"), "side": "long", "qty": 1, "multiplier": 100,
            "entry": round(entry, 2), "entered_at": now,
            "exit_up_pct": 50.0, "exit_down_pct": -50.0,
            "alert_key": r.get("key"), "alert_event": pub.get("status") or pub.get("event"),
            "alert_ts": ts,
            "status": "open", "fee": FEE, "flatten_at": flatten_at,
            # Stage 1 fill stamp + respec book fields: the consulted
            # quote (bid/ask/ts/source/age), the selection-time quote,
            # planned max loss, DTE bucket, and the trigger inputs the
            # underlying cross-check scores against.
            "entry_quote": odte_book.quote_evidence(q, now),
            "selection_quote": payload.get("selection_quote"),
            "planned_max_loss": planned,
            "dte": dte, "dte_bucket": odte_book.dte_bucket(dte),
            "trigger": (scanner_shadow._trigger_inputs(db, c, payload)
                        if family is not None else None),
            **_gex_vex_at_entry(db, c, contract.get("underlying") or "SPY"),
        }
        # Compass evidence snapshot at entry (audit #8): gamma regime, walls,
        # IV rank, VWAP, squeeze, calendar flags. The snapshot's presence on
        # the record is also the stats-reset epoch marker in simple.py — a
        # failed build must never block the booking, so it degrades to None.
        try:
            from .entry_evidence import build as _build_evidence
            rec["evidence"] = _build_evidence(db, c, contract.get("underlying"), now)
        except Exception:
            rec["evidence"] = None
        if pub_fields:
            rec.update(pub_fields)
        if _open(db, c, key, rec):
            opened += 1
    return opened


def _spy_touched(db, c, trade, now):
    """Check minute bars since entry: did SPY touch target or stop first?"""
    target = _num(trade.get("target_spy"))
    stop = _num(trade.get("stop_spy"))
    if target is None or stop is None:
        return None
    side = "call" if "CALL" in str(trade.get("decision") or "") else "put"
    try:
        raw = db.get(c, "bar_window:SPY", []) or []
    except Exception:
        return None
    entered = _num(trade.get("entered_at")) or 0
    for b in raw:
        if not isinstance(b, (list, tuple)) or len(b) < 6 or b[0] < entered:
            continue
        h, l = _num(b[2]), _num(b[3])
        if h is None or l is None:
            continue
        if side == "call":
            if h >= target:
                return "target"
            if l <= stop:
                return "stop"
        else:
            if l <= target:
                return "target"
            if h >= stop:
                return "stop"
    return None


STALE_EXIT_AGE = 120  # exit marks older than this are data gaps, not measurements
FORCE_CLOSE_AFTER_FLATTEN = 900  # quoteless trades close as data gaps this long past flatten


def _update_pub_shadow(db, c, key, t, q, now):
    """Resolve the published-ruler shadow outcome on one funnel trade.

    Same observed quote stream, same exit pricing (bid - SLIPPAGE) and
    same fee as the primary bracket outcome; the ONLY differences are
    the trigger levels (the setup's published premium stop/target
    instead of +/-50%) and the exit deadline (the published one,
    falling back to the session flatten). A deadline that passes with
    no fresh quote prices at the last observed bid — the primary's gap
    convention — and the blind mark is flagged pub_data_gap so the
    stats exclude it, exactly as data_gap excludes the primary's blind
    closes. Records pub_exit / pub_exit_reason / pub_exited_at /
    pub_pnl on the trade record; never touches the primary outcome
    fields. Runs while the primary trade is open AND after it closes:
    a published deadline after the 2:55 flatten (the usual case) can
    only resolve once the bracket trade is already closed."""
    pub_stop = _num(t.get("pub_stop"))
    pub_target = _num(t.get("pub_target"))
    if pub_stop is None or pub_target is None:
        return
    flatten_at = _num(t.get("flatten_at"))
    pub_deadline = _num(t.get("pub_deadline"))
    deadline = pub_deadline if pub_deadline is not None else flatten_at
    bid = _num((q or {}).get("bid"))
    reason = None
    if deadline and now >= deadline:
        reason = ("published deadline" if pub_deadline is not None
                  else "session flatten")
    elif bid:
        if bid >= pub_target:
            reason = "published target"
        elif bid <= pub_stop:
            reason = "published stop"
    if not reason:
        return
    basis = bid if bid else _num(t.get("last_bid"))
    basis_ts = (_num((q or {}).get("ts")) if bid
                else _num(t.get("last_quote_ts")))
    pub_exit = round(basis - SLIPPAGE, 2) if basis else None
    if pub_exit is not None and pub_exit <= 0:
        pub_exit = None
    if pub_exit is None:
        # No price at all: bound the wait like the primary's quoteless
        # force-close, then record an unmeasured outcome.
        if not (deadline and now >= deadline + FORCE_CLOSE_AFTER_FLATTEN):
            return
        t.update(pub_exit=None, pub_exit_reason=reason, pub_exited_at=now,
                 pub_pnl=None, pub_data_gap=True)
        db.put(c, key, t)
        return
    entry = _num(t.get("entry")) or 0
    pub_pnl = round((pub_exit - entry) * 100 - 2 * FEE, 2) if entry else None
    quote_age = now - (basis_ts or 0)
    saw_after_entry = (_num(t.get("last_quote_ts")) or 0) > (_num(t.get("entered_at")) or 0)
    t.update(pub_exit=pub_exit, pub_exit_reason=reason, pub_exited_at=now,
             pub_pnl=pub_pnl,
             pub_data_gap=quote_age > STALE_EXIT_AGE or not saw_after_entry)
    db.put(c, key, t)


def _update_open(db, c, now):
    try:
        trades = db.prefix(c, "trade:0dte-")
    except Exception:
        return 0
    closed = 0
    for key, t in trades.items():
        if not isinstance(t, dict):
            continue
        is_open = t.get("status") == "open"
        # Dual-ruler shadow: a scanner trade booked with published
        # levels keeps a pending shadow outcome until it resolves —
        # possibly past the primary close (see _update_pub_shadow).
        # SPY plan trades never carry the levels and are gated out by
        # kind regardless.
        pub_pending = (t.get("kind") == "scanner"
                       and _num(t.get("pub_stop")) is not None
                       and _num(t.get("pub_target")) is not None
                       and t.get("pub_exit_reason") is None)
        if not is_open and not pub_pending:
            continue
        # Track the freshest quote seen for this contract (<=300s old). The
        # stamp distinguishes a measured exit from a blind one at close time.
        q = _fresh_quote(db, c, t.get("symbol"), now, max_age=300)
        if q and (_num(q.get("ts")) or 0) > (_num(t.get("last_quote_ts")) or 0):
            t["last_quote_ts"] = _num(q.get("ts"))
            t["last_bid"] = _num(q.get("bid"))
            db.put(c, key, t)
        if pub_pending:
            _update_pub_shadow(db, c, key, t, q, now)
        if not is_open:
            continue
        reason = None
        flatten_at = _num(t.get("flatten_at"))
        if flatten_at and now >= flatten_at:
            reason = "session flatten"
        elif t.get("kind") == "spy_plan":
            hit = _spy_touched(db, c, t, now)
            if hit == "target":
                reason = "target hit"
            elif hit == "stop":
                reason = "stopped"
        else:
            bid = _num((q or {}).get("bid"))
            entry = _num(t.get("entry"))
            if bid and entry:
                if bid >= entry * 1.5:
                    reason = "target hit (+50%)"
                elif bid <= entry * 0.5:
                    reason = "stopped (-50%)"
        if not reason:
            continue
        exit_px = (_num((q or {}).get("bid")) or 0) - SLIPPAGE
        if exit_px <= 0:
            # No usable quote: stay open and retry next scan — but bound the
            # wait. A trade still quoteless 15 min past its flatten would
            # otherwise hang open forever; close it as a data gap at the last
            # known mark (never a measured result).
            if reason == "session flatten" and flatten_at and now >= flatten_at + FORCE_CLOSE_AFTER_FLATTEN:
                last_bid = _num(t.get("last_bid")) or 0
                gap_px = round(last_bid - SLIPPAGE, 2) if last_bid > SLIPPAGE else None
                entry = _num(t.get("entry")) or 0
                pnl = (round((gap_px - entry) * 100 - 2 * FEE, 2)
                       if gap_px is not None and entry else None)
                t.update(status="closed", exit=gap_px, exited_at=now,
                         exit_reason="session flatten (data gap)", pnl=pnl,
                         data_gap=True)
                db.put(c, key, t)
                closed += 1
            continue
        entry = _num(t.get("entry")) or 0
        pnl = round((exit_px - entry) * 100 - 2 * FEE, 2)
        # A close priced off a stale mark, or on a contract that never quoted
        # again after entry, flew blind: flag it data_gap so Simple excludes
        # it from measured wins/losses/P&L (Josh's rule), as futures does.
        quote_age = now - (_num((q or {}).get("ts")) or 0)
        saw_after_entry = (_num(t.get("last_quote_ts")) or 0) > (_num(t.get("entered_at")) or 0)
        data_gap = quote_age > STALE_EXIT_AGE or not saw_after_entry
        t.update(status="closed", exit=round(exit_px, 2), exited_at=now,
                 exit_reason=reason, pnl=pnl, data_gap=data_gap,
                 exit_quote_age_s=round(quote_age, 1))
        db.put(c, key, t)
        closed += 1
    return closed


def scan(db, c, cfg, now=None):
    """Throttled pass: open new 0DTE paper trades, update open ones."""
    now = now or time.time()
    if not getattr(cfg, "zero_dte_paper", True):
        return {"ran": False, "reason": "disabled"}
    if now - db.get(c, "zero_dte_paper:scanned_at", 0) < SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, "zero_dte_paper:scanned_at", now)
    flatten_at = _flatten_at(now, cfg)
    if not flatten_at:
        _update_open(db, c, now)
        try:
            scanner_shadow.update(db, c, now)
        except Exception:
            pass
        return {"ran": True, "reason": "no session"}
    opened = 0
    if now < flatten_at - ENTRY_CUTOFF_SEC:
        # SPY morning plan RETIRED 2026-10-25 (Josh's decision; full record:
        # 5 paper trades, net -$113.50). Plan entries open only while the
        # plan itself is enabled — cfg.spy_morning_brief is the plan's
        # master switch (code default off, no production override), so a
        # confirmed spy_brief report can no longer book a plan trade.
        # Scanner entries below are unaffected, and exits in _update_open
        # stay ungated so any open plan trade still exits normally.
        if getattr(cfg, "spy_morning_brief", False):
            try:
                opened += _open_spy_plans(db, c, now, flatten_at)
            except Exception:
                pass
        try:
            opened += _open_scanner(db, c, now, flatten_at, cfg)
        except Exception:
            pass
    try:
        closed = _update_open(db, c, now)
    except Exception:
        closed = 0
    try:
        scanner_shadow.update(db, c, now)
    except Exception:
        pass
    return {"ran": True, "opened": opened, "closed": closed}


def active_contracts(db, c, now):
    """Return option contract symbols for open 0DTE paper trades.
    
    Used by providers.refresh_option_subscriptions to ensure OPRA feed
    subscribes to contracts with open positions (fixes observation_gap).
    """
    symbols = []
    try:
        trades = db.prefix(c, "trade:0dte-")
        for tid, t in trades.items():
            if not isinstance(t, dict):
                continue
            if t.get("status") != "open":
                continue
            sym = t.get("symbol")
            if sym:
                symbols.append(sym)
    except Exception:
        pass
    # Open shadow records are measurement positions too: their contracts
    # need live quotes or every hypothetical outcome becomes a data gap.
    try:
        shadows = db.prefix(c, scanner_shadow.SHADOW_PREFIX)
        for sid, s in shadows.items():
            if not isinstance(s, dict):
                continue
            if s.get("status") != "open":
                continue
            sym = s.get("symbol")
            if sym:
                symbols.append(sym)
    except Exception:
        pass
    # Same for the Trend-Day Watcher shadow book (compass/trend_day.py;
    # literal prefix to avoid an import cycle — trend_day imports this
    # module for its pricing constants).
    try:
        shadows = db.prefix(c, "shadow:trend-day-")
        for sid, s in shadows.items():
            if not isinstance(s, dict):
                continue
            if s.get("status") != "open":
                continue
            sym = s.get("symbol")
            if sym:
                symbols.append(sym)
    except Exception:
        pass
    return symbols
