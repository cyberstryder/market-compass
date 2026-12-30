"""End-of-day digest: one summary per signal type for the trading day.

Assembles, for the America/Chicago calendar date:
- Weeklies entries/exits (native outbox; program key 'smoothers')
- Futures ICT paper trades opened/closed today, realized day P&L, open positions
- Flow Pulse pulses fired today + running paper track record
- 0DTE: SPY morning plan (queried by source+day, not a blunt recent() that
  drops morning rows on high-volume days) with plan outcome vs minute bars
  (target hit / stopped / open), plus options_0dte scanner alerts

Read-only. A weekday-evening cron delivers this in chat; per-alert chat noise
stays off. Built 2026-10-05 at Josh's direction: one end-of-day summary per
type of trade instead of realtime alerts.
"""

import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .alert_format import FUTURE_NAMES, ICT_SETUP_NAMES
from .native_outbox import outbox as native_outbox
from .store import events

CT = ZoneInfo("America/Chicago")


def _bounds(now):
    d = datetime.fromtimestamp(now, CT).date()
    start = datetime(d.year, d.month, d.day, tzinfo=CT).timestamp()
    return d.isoformat(), start


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _f(x):
    v = _num(x)
    return "n/a" if v is None else ("%g" % v)


def _money(x):
    v = _num(x)
    if v is None:
        return "n/a"
    return "%s$%s" % ("-" if v < 0 else "", "{:,.2f}".format(abs(v)))


def _big(x):
    v = _num(x)
    if v is None:
        return "n/a"
    if v >= 1e6:
        return "$%.1fM" % (v / 1e6)
    if v >= 1e3:
        return "$%.0fk" % (v / 1e3)
    return "$%g" % v


def _root(sym):
    return str(sym or "").split(".")[0].split("@")[0]


def _future_name(sym):
    root = _root(sym)
    return "%s · %s" % (root, FUTURE_NAMES[root]) if root in FUTURE_NAMES else root


def _section(key, title, lines):
    return {"key": key, "title": title, "lines": lines}


# ---------------------------------------------------------------- weeklies
# (program key stays 'smoothers' — an identifier; only the display
# title changed in the 2026-11-16 rename.)


def _smoothers(db, c, start):
    entries, exits = [], []
    compact = 0
    try:
        rows = c.execute(
            select(native_outbox)
            .where(native_outbox.c.program == "smoothers",
                   native_outbox.c.created >= start)
            .order_by(native_outbox.c.created)
        ).mappings()
    except Exception:
        return _section("smoothers", "Weeklies", [])
    for r in rows:
        delivery = r.get("delivery") or {}
        # publication_input is the full signal data; publication is the slim
        # send-time decision (only trade_id/event). Prefer the full one.
        pub = delivery.get("publication_input") or delivery.get("publication") or {}
        ek = str(r.get("event_key") or "")
        if "compact" in ek:
            compact += 1
            continue
        contract = pub.get("contract") or {}
        und = contract.get("underlying")
        if not und:
            continue
        head = "%s %s %s · %s" % (
            und, _f(contract.get("strike")), contract.get("type") or "",
            contract.get("expiration") or "?")
        ek = str(r.get("event_key") or "")
        is_exit = ek.endswith(":target") or ek.endswith(":close") or bool(pub.get("exit_reason"))
        quote = pub.get("quote") or {}
        if is_exit:
            reason = pub.get("exit_reason") or ""
            what = "Target hit" if reason == "target" else "Week closed"
            exits.append("%s — %s · opt %s/%s" % (head, what, _f(quote.get("bid")), _f(quote.get("ask"))))
        else:
            entries.append("%s — stock %s→%s · opt %s/%s" % (
                head, _f(pub.get("entry_price")), _f(pub.get("target_price")),
                _f(quote.get("bid")), _f(quote.get("ask"))))
    lines = []
    if entries:
        lines.append("Entries (%d):" % len(entries))
        lines.extend("  " + e for e in entries)
    if exits:
        lines.append("Exits (%d):" % len(exits))
        lines.extend("  " + e for e in exits)
    if compact:
        lines.append("+ %d more in the compact batch" % compact)
    return _section("smoothers", "Weeklies", lines)


# ---------------------------------------------------------------- futures


_EXIT_WORD = {"stop": "stopped out", "target": "target hit", "flatten": "session flatten",
              "no-data": "no exit data"}


def _futures(db, c, start, now=None):
    opened, closed, open_now = [], [], []
    day_pnl = 0.0
    try:
        trades = db.prefix(c, "trade:ict-")
    except Exception:
        return _section("futures", "Futures (paper)", [])
    for t in trades.values():
        if not isinstance(t, dict):
            continue
        exited_at = _num(t.get("exited_at")) or 0
        entered_at = _num(t.get("entered_at")) or 0
        if exited_at and exited_at >= start:
            closed.append(t)
            day_pnl += _num(t.get("pnl")) or 0.0
        elif not exited_at:
            if entered_at >= start:
                opened.append(t)
            open_now.append(t)

    def head(t):
        direction = str(t.get("direction") or t.get("side") or "").upper()
        qty = _num(t.get("qty")) or 1
        setup = ICT_SETUP_NAMES.get(t.get("strategy") or "", t.get("strategy") or "")
        return "%s %s ×%g — %s" % (_future_name(t.get("symbol")), direction, qty, setup)

    def live_note(t):
        """Fill-confirmation truth for survivor rows (2026-11-02): the
        modeled paper numbers above are the paper record; this note is
        the ONLY live claim the digest makes about the trade, and it
        comes from broker verdicts, never from the send flag."""
        if not str(t.get("detector") or "").startswith("survivor_"):
            return ""
        try:
            from . import fill_confirmation as _fc
            proj = _fc.derive_live(t, _fc.get_verdicts(db, c, t.get("id")))
        except Exception:
            return ""
        status = proj.get("live_status")
        if status == "confirmed_closed":
            return " · LIVE confirmed %s (broker %s → %s)" % (
                _money(proj.get("live_confirmed_pnl")),
                _f(proj.get("fill_entry_price")),
                _f(proj.get("fill_exit_price")))
        if status == "confirmed_open":
            return " · LIVE confirmed open (broker fill %s)" % _f(
                proj.get("fill_entry_price"))
        if status == "not_filled":
            word = {"rejected": "rejected at broker",
                    "no_order": "no broker order"}.get(
                        proj.get("fill_entry_status"), "not filled")
            return " · live send NOT FILLED — %s (not a live trade)" % word
        if status in ("pending", "pending_exit"):
            return " · live fill UNCONFIRMED (not counted as a fill)"
        if status == "exit_unconfirmed":
            return " · live exit UNCONFIRMED at broker (not counted)"
        return ""

    lines = []
    for t in sorted(opened, key=lambda x: x.get("entered_at") or 0):
        lines.append("%s · entry %s · stop %s · target %s%s" % (
            head(t), _f(t.get("entry")), _f(t.get("stop")), _f(t.get("target")),
            live_note(t)))
    for t in sorted(closed, key=lambda x: x.get("exited_at") or 0):
        reason = _EXIT_WORD.get(str(t.get("exit_reason") or ""), str(t.get("exit_reason") or "closed"))
        lines.append("%s · %s → %s · %s (%s)%s" % (
            head(t), _f(t.get("entry")), _f(t.get("exit")), _money(t.get("pnl")), reason,
            live_note(t)))
    if closed:
        lines.append("Realized today: %s across %d closed" % (_money(day_pnl), len(closed)))
    still = [t for t in open_now if (_num(t.get("entered_at")) or 0) < start]
    if still:
        lines.append("Still open (%d):" % len(still))
        for t in still:
            lines.append("  %s · entry %s · stop %s · target %s" % (
                head(t), _f(t.get("entry")), _f(t.get("stop")), _f(t.get("target"))))
    gex = _gex_line(db, c, now)
    if gex:
        lines.append(gex)
    return _section("futures", "Futures (paper)", lines)


def _gex_line(db, c, now=None):
    """TraderMatrix GEX regime context line (Build #2): display only —
    the flip is a regime boundary, not a level price is drawn toward.
    None when no fresh snapshot exists."""
    try:
        from . import tm_gex
        return tm_gex.digest_line(db, c, now)
    except Exception:
        return None


# ---------------------------------------------------------------- flow pulse


def _flow_pulse(db, c, start):
    lines = []
    try:
        rows = db.recent(c, "flow_pulse", limit=500, since=start)
    except Exception:
        rows = []
    for r in rows:
        p = r.get("payload") or {}
        sc = p.get("suggested_contract") or {}
        sug = ""
        if sc.get("strike"):
            sug = " · suggested %s %s %s" % (_f(sc.get("strike")), sc.get("type") or "", sc.get("expiration") or "")
        premium = _big(p.get("directional_premium", p.get("premium")))
        lines.append("%s %s — %s directional premium%s" % (
            p.get("symbol") or "?", str(p.get("direction") or "").upper(), premium, sug))
    try:
        from .flow_pulse import track_record
        rec = track_record(db, c)
        closed = rec.get("closed") or {}
        n = closed.get("count", 0)
        if n:
            lines.append("Paper record: %d closed · %d wins (%s) · avg %s · %s total" % (
                n, closed.get("wins", 0), closed.get("win_rate", "n/a"),
                closed.get("avg_return", "n/a"), _money(closed.get("total_pnl"))))
        elif rec.get("open"):
            lines.append("Paper record: %d open track(s), none closed yet" % len(rec["open"]))
    except Exception:
        pass
    return _section("flow_pulse", "Flow Pulse", lines)


# ---------------------------------------------------------------- 0dte


def _plan_outcome(db, c, rep, decision, plan_ts):
    """Score a confirmed SPY 0DTE plan against minute bars after the plan.

    Returns 'target hit', 'stopped', 'open', or None when the plan lacks
    levels or no bars are available. First touch wins, scanned chronologically.
    """
    side = "call" if decision.startswith("CALL") else "put" if decision.startswith("PUT") else None
    if not side:
        return None
    plan = (rep.get("plans") or {}).get(side) or {}
    target, stop = _num(plan.get("target")), _num(plan.get("stop"))
    if target is None or stop is None:
        return None
    try:
        raw = db.get(c, "bar_window:SPY", []) or []
    except Exception:
        return None
    for r in raw:
        if len(r) < 6 or r[0] < plan_ts:
            continue
        h, l = _num(r[2]), _num(r[3])
        if h is None or l is None:
            continue
        if side == "call":
            if h >= target:
                return "target hit"
            if l <= stop:
                return "stopped"
        else:
            if l <= target:
                return "target hit"
            if h >= stop:
                return "stopped"
    return "open"


def _spy_0dte(db, c, start, date):
    lines = []
    p = events.c.payload
    # Targeted query: the alert stream is high-volume (~100+/hour), so a
    # blunt recent(limit=500) silently drops morning rows. Filter by source
    # and session day instead.
    try:
        plan_rows = [dict(r) for r in c.execute(
            select(events).where(
                events.c.kind == "alert",
                events.c.source == "spy_brief",
                p["day"].as_string() == date,
            ).order_by(events.c.ts.desc())
        ).mappings()]
    except Exception:
        plan_rows = []
    plan_rows = [r for r in plan_rows
                 if (r.get("payload") or {}).get("status") != "spy_chart_prompt"]
    if plan_rows:
        r = plan_rows[0]
        rep = r.get("payload") or {}
        decision = rep.get("decision") or rep.get("bias") or "published"
        line = "SPY 0DTE morning plan — %s" % decision
        if decision.endswith("SETUP CONFIRMED"):
            outcome = _plan_outcome(db, c, rep, decision, r.get("ts") or 0)
            if outcome:
                line += " · %s" % outcome
        lines.append(line)
    try:
        orows = [dict(r) for r in c.execute(
            select(events).where(
                events.c.kind == "alert",
                events.c.ts >= start,
                p["publication"]["category"].as_string() == "options_0dte",
            ).order_by(events.c.ts.desc()).limit(100)
        ).mappings()]
    except Exception:
        orows = []
    for r in orows:
        pub = (r.get("payload") or {}).get("publication") or {}
        contract = pub.get("contract") or {}
        lines.append("0DTE alert: %s %s %s · %s" % (
            contract.get("underlying") or "?", _f(contract.get("strike")),
            contract.get("type") or "", pub.get("status") or pub.get("event") or ""))
    return _section("0dte", "0DTE", lines)


# ---------------------------------------------------------------- assemble


_SWEEP_ROOTS = ('MES', 'MNQ', 'MYM', 'MGC', 'MCL', 'M2K', 'M6E', 'M6A')
_SWEEP_CONFIGS = (('as_written', 'as-written'),
                  ('unlimited', 'unlimited'))


def _futures_sweep(db, c, now=None):
    """Futures Sweep forward shadow (registration frozen 2026-11-16):
    the opening-range sweep & reclaim HUD on the 8 micro roots in two
    configurations (as-written alerts; unlimited scored silently).
    Replaces the retired survivors section — the survivors book was
    retired as the futures candidate 2026-11-16 and live sends are
    paused; this shadow places no orders. Reads the module's own
    state row; before the module deploys, the clean empty state."""
    lines = []
    try:
        st = db.get(c, "futures_sweep:state")
    except Exception:
        st = None
    if not isinstance(st, dict) or not st:
        # No state row yet (module not deployed): the section renders
        # empty, like every other digest section on a no-data day. The
        # armed/empty-state copy lives on the webpage's tracking view.
        return _section("futures_sweep", "Futures Sweep shadow", lines)
    counts = st.get('counts') or {}
    lines.append("Forward shadow — first session %s · week %s · "
                 "%d created · %d open · %d closed"
                 % (st.get('first_session') or '?',
                    st.get('weeks_since_first_session'),
                    counts.get('created', 0), counts.get('open', 0),
                    counts.get('closed', 0)))
    per_root = st.get('per_root') or {}
    for root in _SWEEP_ROOTS:
        r = per_root.get(root) or {}
        bits = []
        for key, label in _SWEEP_CONFIGS:
            s = r.get(key) or {}
            if s.get('n'):
                bits.append("%s: %d trades · %s · PF %s · stress %s"
                            % (label, s['n'], _money(s.get('net')),
                               _f(s.get('pf')),
                               _money(s.get('stress_net'))))
        if bits:
            lines.append("%s — %s" % (root, ' · '.join(bits)))
    lines.append("Verdict per root per configuration at >= 12 weeks "
                 "AND >= 50 forward trades (net > 0, PF > 1.0, "
                 "stress > 0). Measurement only — no orders.")
    gex = _gex_line(db, c, now)
    if gex:
        lines.append(gex)
    return _section("futures_sweep", "Futures Sweep shadow", lines)


def _hhll_arm_c_live(db, c, now=None):
    """HH/LL Arm C LIVE book (Override 3, 2026-12-29): the fenced
    Arm C book sending to its dedicated TradersPost strategy under
    HHLL_ARM_C_SENDS_ENABLED (guard/cap waived by Josh). Its OWN
    section, sourced solely from the book's reporting-only state
    row (hhll_arm_c:live_send_state) and rendered as a single
    standing line — never merged into the bundled futures paper
    section. Before the book has any reporting state, the clean
    empty state, like every other digest section on a no-data
    day."""
    lines = []
    try:
        st = db.get(c, "hhll_arm_c:live_send_state")
    except Exception:
        st = None
    if not isinstance(st, dict) or not st:
        return _section("hhll_arm_c_live", "HH/LL Arm C live (modeled)",
                        lines)
    date, _start = _bounds(now if now is not None else time.time())
    by_date = st.get('sends_by_date') or {}
    lines.append("HH/LL Arm C live (modeled): %d sends today · %d sent "
                 "to date · %d closed · modeled cum %s — modeled, "
                 "not broker fills"
                 % (by_date.get(date, 0), st.get('sent_count') or 0,
                    st.get('closed_count') or 0,
                    _money(st.get('cum_pnl') or 0)))
    return _section("hhll_arm_c_live", "HH/LL Arm C live (modeled)", lines)


def _ice_shadow(db, c, start):
    """ICE shadow scorecard: forward-scored evidence for ICE base +
    Max6+RSI. The frozen study's VIABLE verdicts were WITHDRAWN
    2026-10-29 (reconciliation: pooled R was a normalisation
    artifact); this section is the forward check on the residual
    long-side gross-drift observation. Hypothetical underlying
    outcomes only — no trades."""
    lines = []
    try:
        from .ice_shadow import summarize
        summary = summarize(db, c, time.time(), start)
    except Exception:
        return _section("ice_shadow", "ICE shadow scorecard", lines)
    names = {"base": "ICE base", "max6rsi": "ICE Max6+RSI"}
    for variant in ("base", "max6rsi"):
        v = summary["variants"].get(variant) or {}
        if not v.get("fires_total"):
            continue
        h = v.get("h60") or {}
        if h.get("n"):
            stat = ("+60m: n=%d · mean %sR · win %.1f%% · median %sR"
                    % (h["n"], "%+.3f" % h["mean_r"],
                       100 * h["win_rate"], "%+.3f" % h["median_r"]))
        else:
            stat = "+60m: no scored outcomes yet"
        lines.append("%s (shadow): %d fires today · %d to date · %s"
                     % (names[variant], v["fires_today"],
                        v["fires_total"], stat))
    if lines:
        lines.append("Shadow evidence only — hypothetical underlying "
                     "outcomes; no trades, no premium.")
        lines.append("Verdicts WITHDRAWN: the frozen study's VIABLE "
                     "calls for base / Max6+RSI were withdrawn "
                     "2026-10-29 (reconciliation — pooled R was a "
                     "normalisation artifact).")
        lines.append("Purpose now: forward check on the residual "
                     "long-side gross drift (+1.7 to +2.6 bps @ +60m, "
                     "both ports/scorings, tail-carried, sub-spread) — "
                     "readable at vote threshold ≥4 / +120m via the "
                     "stored vote counts.")
    return _section("ice_shadow", "ICE shadow scorecard", lines)


def assemble(db, c, now):
    date, start = _bounds(now)
    return {
        "asof": now,
        "date": date,
        "sections": [
            _smoothers(db, c, start),
            _futures(db, c, start, now),
            _futures_sweep(db, c, now),
            _hhll_arm_c_live(db, c, now),
            _ice_shadow(db, c, start),
            _flow_pulse(db, c, start),
            _spy_0dte(db, c, start, date),
        ],
    }
