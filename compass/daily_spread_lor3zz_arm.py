"""Daily Spread LoR3zz-SPEC SHADOW ARM (registration frozen
2026-12-30, Josh: "Build a LoR3zz-spec shadow arm for a
same-ruler head-to-head"; files/daily-spread-lor3zz-spec-shadow-
arm-registration-2026-12-30.md).

The parent book (compass/daily_spread.py, registration frozen
2026-12-13) is OUR adaptation of LoR3zz's daily SPY spread format:
fixed 3-wide, flip-side direction, magnet as evidence only. This
arm races the question Josh asked — whose method works better —
by running LOR3ZZ'S OWN SPEC, as he pasted it 2026-12-30, as
faithfully as it can be coded, on the same instrument (SPY 0DTE),
the same size (2 contracts), the same pricing ruler (real OPRA
quotes: entry at mid with the ask-crossed debit recorded, exits on
liquidation value) and the same exit set, so the head-to-head
isolates his selection, width rule and gates against ours.

His spec, and how each piece is coded (the registration carries
the full interpretation table):

- Morning read frozen at the first tmgex:SPY snapshot at/after
  08:45 CT (the poller runs 03:00-16:45 CT at a 300 s cadence;
  verified 2026-12-30 from held tmgex events that fresh buckets
  exist that early): spot, gamma flip, dominant magnet, dominant
  wall, gamma bias, and the session expected move are FROZEN for
  the day. The tmgex row carries NO expected-move field (verified
  against held rows), so the expected move is the ATM straddle
  mid off live quote rows at the freeze read — the listed strike
  nearest spot, call mid + put mid, the parent's quote standard.
- Dominant magnet = the snapshot's max_gamma_strike (the vendor's
  max-gamma pin). Dominant wall = the frozen walls entry with the
  largest |net_gex| (ties: nearest spot).
- Regime: ABOVE the flip is pin-prone — the vertical points from
  spot TOWARD the dominant magnet. BELOW the flip is trend-prone
  — the side the magnet and the flow lean agree on. The tmgex row
  carries NO flow field (verified), so the flow lean is the
  declared approximation frozen in the registration: two votes —
  the magnet vote (side of the magnet vs spot) and the gamma vote
  (short gamma votes away from the flip, the amplification
  direction; long gamma votes back toward it, the dampening
  direction). Agreement picks the side; disagreement is a
  no-trade day, recorded as such — his "say so plainly" rendered
  mechanically. Spot at the flip (within a tick) is undefined
  regime: no trade. NO parent dead zone — his spec has none.
- Width: the listed grid width closest to 50% OF THE EXPECTED
  MOVE (ties to the smaller width) — narrower than the full
  expected-move range, with the far strike mid-range rather than
  at its edge, per his text. Long strike is the parent's
  pick_long_strike (nearest listed strike at/inside spot on the
  trade side); TP is 75% of the arm's OWN width.
- Five gates: (1) regime-aligned by construction — the side
  derives from the regime rule, and a disagreement day is the
  gate failing; (2) setup = a completed 5-minute close THROUGH
  the dominant magnet in the trade direction (magnet momentum),
  OR a completed 5-minute bar that touches the frozen flip or the
  dominant wall and closes back on the trade side of it
  (rejection/bounce, the one mechanical definition frozen in the
  registration); proximity alone never counts; (3) chart-
  confirmed on TraderMatrix — WAIVED BY CONSTRUCTION, the arm's
  declared fidelity gap: the engine's TM GEX poller read IS the
  TraderMatrix data and there is no chart step; (4) trigger
  fired — the gate-2 bar IS the trigger; anticipation never
  books; (5) entry window 08:45-13:30 CT (06:45-11:30 PT) — a
  trigger bar ending after 13:30 CT never books.
- Exits are NOT in his spec: the arm borrows the parent's exit
  set verbatim, applied to its own width (TP at 75% of own width
  value, stop at 0.50 x own entry debit, invalidation on a
  completed 5-minute close back through the FROZEN flip, hard
  exit 14:55 CT) — a Compass stand-in, declared in the
  registration. Debit verticals only, both regimes: the
  credit-structure reading of "profits if contained" is a named
  fidelity limit, not implemented, so the head-to-head isolates
  selection/width/gates in one expression family.

SHADOW ONLY — logging and paper scoring. This arm never trades,
never posts, and never touches the parent book: it writes only
its own state rows (daily_spread:lor3zz_arm:*) and its own
ledger, reads the parent's ledger read-only for the head-to-head
comparison, and queues behind the parent's existing daily_spread
flag. DEBIT VERTICALS ONLY; no debit cap, as in the parent.

Reuse, stated plainly (the registration names this divergence
risk): the parent's PURE limbs are reused unmodified — decide()
is NOT among them (its dead zone and flip-side direction are the
parent's adaptation, the very thing under test); reused are
pick_long_strike(), five_min_bars(), first_crossing(),
_fresh_quote(), compute_pnl(), _pf(), _verdict(), empty_ledger(),
and the SPY-bound readers that are correct for this arm because
the instrument IS SPY (_bars(), _chain_contracts(),
_resolve_symbols(), _request_chain_refresh()). The parent's
spread_market() is NOT reused: it clamps liquidation value to
SPY's fixed WIDTH (3.0), wrong on any day this arm's width
differs — this module implements its own, parameterized by the
arm's width, against the same rules (the index arms' discipline).
Any future fix to the parent's mechanics must be mirrored here
deliberately.

Verdict (frozen): >= 40 traded days AND >= 8 weeks, net > 0,
PF >= 1.20, both halves positive; early flag at cumulative
< -$1,500. Own clock from the first engine-live session, NO
backfill. A pass is a proposal to Josh, nothing more.
"""
import logging
import time
from datetime import datetime

from . import daily_spread as ds
from .market import number, session

log = logging.getLogger(__name__)

VERSION = "daily-spread-lor3zz-arm-v1"
UNDERLYING = "SPY"
PREFIX = "daily_spread:lor3zz_arm:"
DAY_PREFIX = PREFIX + "day:"
LEDGER_KEY = PREFIX + "ledger"
STATUS_KEY = PREFIX + "status"
SCANNED_KEY = PREFIX + "scanned_at"
LAST_DAY_KEY = PREFIX + "last_day"
QTY = ds.QTY               # 2 contracts, as the parent
TP_FRAC = 0.75             # TP at 75% of own width (parent fraction)
WIDTH_EM_FRAC = 0.50       # width target: 50% of the expected move
FREEZE_MIN = 8 * 60 + 45   # 08:45 CT — his window opens (06:45 PT)
FREEZE_CUTOFF_MIN = 9 * 60 + 30   # freeze must land by 09:30 CT
ENTRY_CUTOFF_MIN = 13 * 60 + 30   # 13:30 CT — his window shuts (11:30 PT)
TICK = 0.01
TERMINAL = ds.TERMINAL


# ------------------------------------------------------------- plan --

def dominant_wall(walls, spot):
    """The frozen snapshot's dominant wall: the walls entry with
    the largest |net_gex|; ties go to the wall nearest spot. None
    when the snapshot carries no usable wall."""
    best = None
    for w in walls or []:
        if not isinstance(w, dict):
            continue
        px, gx = number(w.get("px")), number(w.get("net_gex"))
        if px is None or px <= 0 or gx is None:
            continue
        rank = (abs(gx), -abs(px - spot))
        if best is None or rank > best[0]:
            best = (rank, {"price": px, "net_gex": gx,
                           "type": w.get("type")})
    return best[1] if best else None


def _sign(v):
    if v is None or abs(v) <= TICK / 2:
        return 0
    return 1 if v > 0 else -1


def plan_side(spot, flip, magnet, bias):
    """The regime/direction limb, pure. Returns
    (side, regime, reason): side 'put'|'call'|None.

    ABOVE the flip (pin-prone): the side points from spot toward
    the dominant magnet. BELOW the flip (trend-prone): the magnet
    vote and the gamma vote (the registration's declared flow
    approximation) must agree. Anything else is a recorded
    no-trade — disagreement, at_pin, at_flip, no_magnet,
    no_flow_proxy, bad_levels."""
    if spot is None or flip is None or spot <= 0 or flip <= 0:
        return None, None, "bad_levels"
    if abs(spot - flip) <= TICK / 2:
        return None, None, "at_flip"
    if magnet is None:
        return None, None, "no_magnet"
    magnet_vote = _sign(magnet - spot)
    if spot > flip:
        if magnet_vote == 0:
            return None, "above_pin", "at_pin"
        return ("call" if magnet_vote > 0 else "put"), "above_pin", \
            None
    # Below the flip: trend-prone, agreement required.
    if bias == "short_gamma":
        gamma_vote = _sign(spot - flip)     # amplification: away
    elif bias == "long_gamma":
        gamma_vote = _sign(flip - spot)     # dampening: back toward
    else:
        return None, "below_trend", "no_flow_proxy"
    if magnet_vote == 0 or magnet_vote != gamma_vote:
        return None, "below_trend", "disagreement"
    return ("call" if magnet_vote > 0 else "put"), "below_trend", \
        None


def width_for_em(strikes, side, long_strike, expected_move):
    """The frozen width rule: the listed strike-grid width closest
    to WIDTH_EM_FRAC x the frozen expected move. Candidates are
    the distances from the long strike to the other listed strikes
    on the trade side; ties go to the smaller width. Returns
    (width, short_strike) or (None, None)."""
    strikes = sorted({s for s in (strikes or []) if s and s > 0})
    if side == "put":
        cands = [(long_strike - s, s) for s in strikes
                 if s < long_strike]
    else:
        cands = [(s - long_strike, s) for s in strikes
                 if s > long_strike]
    if not cands or not expected_move or expected_move <= 0:
        return None, None
    target = WIDTH_EM_FRAC * expected_move
    width, short = min(cands, key=lambda t: (abs(t[0] - target), t[0]))
    return width, short


def structure_lines(side, long_strike, short_strike, width, debit):
    """Strikes, breakeven and R/R from live numbers, as his spec
    requires them stated. Debit-only: max risk is the debit, max
    gain is width - debit, breakeven is the long strike moved by
    the debit in the trade direction."""
    if debit is None or width is None:
        return {"breakeven": None, "max_gain": None,
                "max_risk": None, "rr": None}
    be = long_strike + debit if side == "call" \
        else long_strike - debit
    gain = round(width - debit, 4)
    return {"breakeven": round(be, 4), "max_gain": gain,
            "max_risk": round(debit, 4),
            "rr": round(gain / debit, 3) if debit > 0 else None}


# ------------------------------------------------------------ gates --

def find_trigger(bars5, side, magnet, flip, wall, after_end,
                 window_end):
    """Gates 2 + 4: the first completed 5-minute bar ending after
    `after_end` and no later than `window_end` (gate 5's bound)
    that is a SETUP in the trade direction:

    - magnet_momentum: the bar closes THROUGH the dominant magnet
      in the trade direction (call: close > magnet; put: close <
      magnet);
    - rejection_bounce: the bar TOUCHES the frozen flip or the
      dominant wall and closes back on the trade side of that
      level (call: low <= level and close > level; put: high >=
      level and close < level).

    Returns (bar, branch) or (None, None). Proximity alone —
    approaching a level without either print — never counts."""
    levels = [("flip", flip)]
    if wall is not None:
        levels.append(("wall", wall))
    for b in bars5:
        if b["end"] <= after_end or b["end"] > window_end:
            continue
        if side == "call" and b["c"] > magnet:
            return b, "magnet_momentum"
        if side == "put" and b["c"] < magnet:
            return b, "magnet_momentum"
        for _name, level in levels:
            if side == "call" and b["l"] <= level < b["c"]:
                return b, "rejection_bounce"
            if side == "put" and b["h"] >= level > b["c"]:
                return b, "rejection_bounce"
    return None, None


def _window_end(today):
    """Epoch of 13:30 CT on the record's date — gate 5's bound on
    the trigger bar's END."""
    d = datetime.fromisoformat(today).date()
    return datetime(d.year, d.month, d.day, 13, 30,
                    tzinfo=ds.CT).timestamp()


# ----------------------------------------------------------- market --

def _spread_market(db, c, rec, width, now):
    """The parent's spread_market with the liquidation clamp set
    to THIS ARM's width (the parent's clamps to SPY's 3.0 and must
    not be reused). debit_mid is the booked entry basis;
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


def _occ_symbol(contracts, expiry, strike, side):
    """One leg's quote symbol from the chain snapshot; falls back
    to the deterministic OCC build (the parent's build)."""
    for o in contracts or []:
        if number(o.get("strike")) == strike \
                and str(o.get("type") or "").lower() == side \
                and o.get("symbol"):
            return o["symbol"]
    ymd = expiry.replace("-", "")[2:]
    return "SPY%s%s%s" % (ymd, "C" if side == "call" else "P",
                          format(int(round(strike * 1000)), "08d"))


def _straddle(db, c, contracts, today, spot, now):
    """The frozen expected-move source: the ATM straddle mid off
    live quote rows at the freeze read — the listed strike nearest
    spot (ties to the lower strike), call mid + put mid. Returns
    (expected_move, atm_strike) or (None, atm_strike) when either
    leg cannot be priced fresh."""
    grid = sorted({number(o.get("strike")) for o in contracts or []
                   if number(o.get("strike"))})
    if not grid:
        return None, None
    atm = min(grid, key=lambda s: (abs(s - spot), s))
    call_q = ds._fresh_quote(
        db, c, _occ_symbol(contracts, today, atm, "call"), now)
    put_q = ds._fresh_quote(
        db, c, _occ_symbol(contracts, today, atm, "put"), now)
    if not call_q or not put_q:
        return None, atm
    em = (call_q["bid"] + call_q["ask"]) / 2 \
        + (put_q["bid"] + put_q["ask"]) / 2
    return (round(em, 4) if em > 0 else None), atm


# ----------------------------------------------------------- freeze --

def _base_record(today, now):
    return {"date": today, "version": VERSION, "arm": "LOR3ZZ",
            "underlying": UNDERLYING, "selected_at": now,
            "status": "pending_trigger", "side": None,
            "expiry": today}


def _try_freeze(db, c, cfg, now, today):
    """One freeze attempt: (record, definitive) — a stale GEX
    snapshot or an unpriceable straddle is not definitive and the
    caller retries inside the freeze window (08:45-09:30 CT),
    mirroring the parent's selection discipline."""
    gex = db.get(c, "tmgex:" + UNDERLYING, {}) or {}
    received = number(gex.get("received")) or 0
    spot, flip = number(gex.get("spot")), number(gex.get("flip_src"))
    if not gex or now - received > ds.GEX_STALE_S or spot is None \
            or flip is None:
        return None, False
    contracts = ds._chain_contracts(db, c, today)
    em, atm = _straddle(db, c, contracts, today, spot, now)
    if em is None:
        ds._request_chain_refresh(db, c, now, now + 900)
        return None, False
    magnet = number(gex.get("max_gamma_strike"))
    wall = dominant_wall(gex.get("walls"), spot)
    rec = _base_record(today, now)
    rec.update({
        "spot": spot, "flip": flip, "magnet": magnet,
        "wall": wall, "expected_move": em, "atm_strike": atm,
        "total_gex": number(gex.get("total_gex")),
        "gex_bias": gex.get("bias"),
        "vendor_regime": gex.get("vendor_regime"),
        "gex_received": received,
        "gex_source_ts": gex.get("source_ts"),
        "frozen_at": now,
        "gates": {"gate1_regime_aligned": None,
                  "gate2_setup": "pending",
                  "gate3_chart_confirmed": "waived_by_construction",
                  "gate4_trigger": "pending",
                  "gate5_window": "pending"}})
    side, regime, reason = plan_side(spot, flip, magnet,
                                     gex.get("bias"))
    rec["regime"] = regime
    if side is None:
        rec["gates"]["gate1_regime_aligned"] = False
        rec.update({"status": "no_trade", "reason": reason})
        return rec, True
    rec["gates"]["gate1_regime_aligned"] = True
    rec["side"] = side
    strikes = [number(o.get("strike")) for o in contracts
               if str(o.get("type") or "").lower() == side]
    long_strike = ds.pick_long_strike(strikes, spot, side)
    width, short_strike = width_for_em(strikes, side, long_strike,
                                       em)
    if width is None:
        rec.update({"status": "no_trade", "reason": "no_grid"})
        return rec, True
    rec["long_strike"] = long_strike
    rec["short_strike"] = short_strike
    rec["width"] = width
    rec["width_target"] = round(WIDTH_EM_FRAC * em, 4)
    rec["tp_value"] = round(TP_FRAC * width, 4)
    rec["trigger"] = magnet
    ds._resolve_symbols(db, c, rec)
    market = _spread_market(db, c, rec, width, now)
    rec["debit_est"] = market["debit_mid"] if market else None
    rec["structure_est"] = structure_lines(
        side, long_strike, short_strike, width, rec["debit_est"])
    rec["bars_after"] = now
    ds._request_chain_refresh(db, c, now, now + 3600)
    return rec, True


# ------------------------------------------------------------ ledger --

def _ledger(db, c):
    led = db.get(c, LEDGER_KEY)
    return led if isinstance(led, dict) and "trades" in led \
        else ds.empty_ledger()


def _pct_width(pnl, width):
    """P&L as % of width value — the frozen head-to-head unit:
    pnl / (width x $100 x 2 contracts) x 100."""
    if not width:
        return None
    return round(pnl / (width * ds.MULT * QTY) * 100, 2)


def _stamp_last_day(db, c, rec):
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
    db.put(c, LAST_DAY_KEY, entry)


def _close_position(db, c, now, rec, reason, exit_value, basis):
    debit = rec["entry"]["debit"]
    pnl = ds.compute_pnl(exit_value, debit)
    pnl_ask = ds.compute_pnl(exit_value,
                             rec["entry"]["debit_ask_crossed"])
    rec["status"] = "closed"
    rec["exit"] = {"reason": reason, "value": exit_value,
                   "basis": basis, "at": now, "pnl": pnl,
                   "pnl_ask_crossed": pnl_ask}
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
    hist.append({"date": rec["date"], "pnl": pnl, "reason": reason,
                 "width": rec.get("width"),
                 "pnl_pct_width": _pct_width(pnl, rec.get("width"))})
    led["history"] = hist
    db.put(c, LEDGER_KEY, led)
    _stamp_last_day(db, c, rec)
    return pnl


# ------------------------------------------------------- position mgmt --

def _monitor_trigger(db, c, now, rec, hours, summary):
    """Gates 2/4/5 on the arm's own bars: the first qualifying
    completed 5-minute bar inside the entry window books at the
    spread mid off live quotes; no qualifying bar (or a trigger
    that never prices) by 13:30 CT ends the day unfilled."""
    ds._resolve_symbols(db, c, rec)
    bars5 = ds.five_min_bars(ds._bars(db, c), hours[0], hours[1], now)
    if not rec.get("trigger_bar_end"):
        wall_px = rec["wall"]["price"] if rec.get("wall") else None
        bar, branch = find_trigger(
            bars5, rec["side"], rec["magnet"], rec["flip"], wall_px,
            rec.get("bars_after", rec["frozen_at"]),
            _window_end(rec["date"]))
        if bar:
            rec["trigger_bar_end"] = bar["end"]
            rec["trigger_close"] = bar["c"]
            rec["trigger_branch"] = branch
            rec["triggered_at"] = now
            rec["gates"]["gate2_setup"] = branch
            rec["gates"]["gate4_trigger"] = True
            rec["gates"]["gate5_window"] = True
            summary["actions"].append("triggered_" + branch)
    if rec.get("trigger_bar_end"):
        market = _spread_market(db, c, rec, rec["width"], now)
        if market:
            rec["entry"] = {
                "debit": market["debit_mid"],
                "debit_ask_crossed": market["debit_ask_crossed"],
                "at": now,
                "trigger_bar_end": rec["trigger_bar_end"],
                "trigger_close": rec["trigger_close"],
                "trigger_branch": rec["trigger_branch"],
                "long_quote": market["long"],
                "short_quote": market["short"]}
            rec["structure"] = structure_lines(
                rec["side"], rec["long_strike"], rec["short_strike"],
                rec["width"], market["debit_mid"])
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
            ds._request_chain_refresh(db, c, now, now + 900)
    if ds._ct_minutes(now) >= ENTRY_CUTOFF_MIN:
        rec["status"] = "data_gap" if rec.get("trigger_bar_end") \
            else "expired_no_trigger"
        rec["ended_at"] = now
        _stamp_last_day(db, c, rec)
        summary["actions"].append(rec["status"])


def _monitor_exit(db, c, now, rec, hours, summary):
    """The parent's exit set verbatim, applied to the arm's own
    width and frozen flip — same order (hard exit, invalidation,
    TP/stop), same bases."""
    entry = rec["entry"]
    market = _spread_market(db, c, rec, rec["width"], now)
    if market:
        rec["last_liq"] = market["liq"]
        rec["last_liq_ts"] = now
    liq = market["liq"] if market else None
    if ds._ct_minutes(now) >= ds.HARD_EXIT_MIN:
        if liq is not None:
            _close_position(db, c, now, rec, "hard_exit", liq,
                            "fresh_quote")
        elif rec.get("last_liq") is not None:
            _close_position(db, c, now, rec, "hard_exit",
                            rec["last_liq"], "last_known_quote")
        else:
            _close_position(db, c, now, rec, "hard_exit", 0.0,
                            "no_quote_worst_case")
        summary["actions"].append("hard_exit")
        return
    bars5 = ds.five_min_bars(ds._bars(db, c), hours[0], hours[1],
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
        _close_position(db, c, now, rec, "invalidation", value,
                        basis)
        summary["actions"].append("invalidation")
        return
    if liq is not None:
        if liq >= rec["tp_value"]:
            _close_position(db, c, now, rec, "tp", liq,
                            "fresh_quote")
            summary["actions"].append("tp")
        elif liq <= ds.STOP_FRAC * entry["debit"]:
            _close_position(db, c, now, rec, "stop", liq,
                            "fresh_quote")
            summary["actions"].append("stop")


def _close_orphans(db, c, now, today, summary):
    """The parent's orphan convention, on the arm's own prefix."""
    for key, rec in db.prefix(c, DAY_PREFIX).items():
        if not isinstance(rec, dict) or rec.get("date") == today:
            continue
        if rec.get("status") == "open":
            value = rec.get("last_liq")
            _close_position(db, c, now, rec, "hard_exit_missed",
                            value if value is not None else 0.0,
                            "orphan_last_known" if value is not None
                            else "no_quote_worst_case")
            db.put(c, key, rec)
            summary["actions"].append("orphan_closed")
        elif rec.get("status") == "pending_trigger":
            rec["status"] = "expired_no_trigger"
            rec["ended_at"] = now
            _stamp_last_day(db, c, rec)
            db.put(c, key, rec)
            summary["actions"].append("orphan_expired")


# -------------------------------------------------------------- export --

def export_arm(db, c, since=None, until=None, after_date=None,
               limit=100):
    """Date-cursor-paged RAW arm day-record reads, the sibling of
    daily_spread.export_days, served by the same admin
    daily-spread-export endpoint in its 'lor3zz_arm' section. Rows
    exactly as stored; the frozen verdict and head-to-head rules
    are the CALLER's to apply. Read-only."""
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


def arm_snapshot(db, c, today=None):
    """The arm's stored ledger exactly as kept, plus its PF and
    (when a date is supplied) its frozen-verdict block — the same
    _verdict the parent's status row carries. Read-only."""
    led = _ledger(db, c)
    out = {"ledger": led, "pf": ds._pf(led)}
    if today:
        out["verdict"] = ds._verdict(led, today)
    return out


def head_to_head(db, c):
    """The frozen comparison basis (registration, 2026-12-30):
    each arm traded day paired with the parent SPY book's result
    on the SAME date, in dollars at 2 contracts AND in % of width
    value (pnl / (width x $100 x 2) x 100; the parent's width is
    its fixed 3.0). Read-only: the parent ledger is read, never
    written."""
    arm_hist = {h["date"]: h
                for h in _ledger(db, c).get("history") or []}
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
    return {"symbol": "SPY", "arm": "LOR3ZZ",
            "matched_days": len(days), "days": days,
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

def scan(db, c, cfg, now=None):
    """The arm's engine unit: freeze, trigger and exit monitoring,
    own ledger. Runs inside the caller's transaction (the engine
    gives it its own unit, so its failure rolls back this arm
    alone). Writes ONLY the arm's own rows; no posts, no sends."""
    now = now or time.time()
    if not getattr(cfg, "daily_spread", False):
        return {"ran": False, "reason": "disabled"}
    if now - (db.get(c, SCANNED_KEY, 0) or 0) < ds.SCAN_THROTTLE:
        return {"ran": False, "reason": "throttled"}
    db.put(c, SCANNED_KEY, now)
    today = ds._ct_day(now)
    summary = {"ran": True, "arm": "LOR3ZZ", "date": today,
               "actions": []}
    hours = session(today)
    if not hours:
        db.put(c, STATUS_KEY, {
            "at": now, "date": today, "enabled": True,
            "arm": "LOR3ZZ", "version": VERSION,
            "today_status": "no_session"})
        return summary
    _close_orphans(db, c, now, today, summary)
    key = DAY_PREFIX + today
    rec = db.get(c, key)
    if not isinstance(rec, dict):
        rec = None
    mins = ds._ct_minutes(now)
    if rec is None and mins >= FREEZE_MIN:
        if mins < FREEZE_CUTOFF_MIN:
            rec, definitive = _try_freeze(db, c, cfg, now, today)
            if not definitive:
                summary["actions"].append("freeze_waiting_data")
                rec = None
        else:
            rec = _base_record(today, now)
            rec.update({"status": "no_trade",
                        "reason": "freeze_window_missed"})
            summary["actions"].append("freeze_window_missed")
        if rec is not None:
            if rec.get("status") == "no_trade":
                _stamp_last_day(db, c, rec)
            db.put(c, key, rec)
    if rec is not None and rec.get("status") == "pending_trigger":
        _monitor_trigger(db, c, now, rec, hours, summary)
        db.put(c, key, rec)
    elif rec is not None and rec.get("status") == "open":
        _monitor_exit(db, c, now, rec, hours, summary)
        db.put(c, key, rec)
    led = _ledger(db, c)
    db.put(c, STATUS_KEY, {
        "at": now, "date": today, "enabled": True, "arm": "LOR3ZZ",
        "version": VERSION,
        "today_status": rec.get("status") if rec else "pre_freeze",
        "today": ({k: rec.get(k) for k in
                   ("side", "regime", "long_strike", "short_strike",
                    "width", "expected_move", "tp_value", "magnet",
                    "flip", "spot", "reason")} if rec else None),
        "ledger": {"trades": led["trades"], "wins": led["wins"],
                   "losses": led["losses"], "net": led["net"],
                   "pf": ds._pf(led),
                   "net_ask_crossed": led["net_ask_crossed"]},
        "verdict": ds._verdict(led, today),
        "actions": summary["actions"]})
    summary["status"] = rec.get("status") if rec else "pre_freeze"
    return summary
