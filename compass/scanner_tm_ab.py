"""Scanner x TraderMatrix A/B shadow (registration 2026-12-14, Josh).

Every scanner setup on the 12 TM-covered names runs as-is (Arm A, the
existing setup study trial, untouched) and — when the TraderMatrix
record is fresh — also in two shadow arms scored by the same outcome
machinery:

- B1 (filter): the identical construction, kept only when the TM
  reading at fire time agrees with the trade's side (long: TM spot >=
  gamma flip; short: spot <= flip).
- B2 (TM construction): kept only when a score magnet sits strictly
  in the trade's direction and the flip sits on the stop side; the
  trade is then built with target = magnet level, stop = flip level,
  A's entry basis and deadline.

The TM snapshot is stamped onto the Arm A record regardless of arm
membership (a miss marker when the record is missing/stale), so the
A-disagree bucket is computable from A's own records. B trials are
created alerted=False / primary=False: they emit no setup_result
events and change no Discord or digest output. MEASUREMENT ONLY.

Fail-open is a hard rule: every function here either returns a value
or a benign marker; Engine.observe_setup additionally wraps the whole
block so a failure in this module can never break or delay the
scanner's existing path.

TM sources are the rows the Daily Spread book reads: tmgex:<SYM>
(spot + gamma flip; FRESH_S = 600s on its received stamp) and
apex:<SYM> for the score magnet (the book's magnet source; a magnet
counts as present only from a row <= MAGNET_FRESH_S old, the book's
own APEX_STALE_S standard — both ages are recorded in the stamp).
"""
import logging

from .market import number

log = logging.getLogger(__name__)

COVERED = ("SPY", "QQQ", "GLD", "IWM", "MU", "NVDA", "TSLA", "AAPL",
           "META", "MSFT", "AMZN", "AMD")
FRESH_S = 600            # tmgex record stamped <=600s before the fire
MAGNET_FRESH_S = 1800    # apex row age cap for a present magnet


def trade_side_magnet(apex, spot, side):
    """Strongest score magnet strictly on the trade side of spot.

    Mirrors daily_spread._strongest_magnet's rule (the Daily Spread
    book's magnet semantics): apex levels with kind 'apex', highest
    score wins, nearest wins ties. Long reads the call side (magnet
    above spot), short the put side (magnet below spot). Returns
    {'price','score','dist'} or None."""
    best = None
    for r in (apex or {}).get("levels") or []:
        if not isinstance(r, dict) or r.get("kind") != "apex":
            continue
        px, score = number(r.get("price")), number(r.get("score"))
        if px is None or score is None:
            continue
        if side == "long" and px <= spot:
            continue
        if side == "short" and px >= spot:
            continue
        rank = (score, -abs(px - spot))
        if best is None or rank > best[0]:
            best = (rank, {"price": px, "score": score,
                           "dist": round(px - spot, 4)})
    return best[1] if best else None


def snapshot(db, c, symbol, side, now):
    """The TM stamp for one covered setup at fire time.

    Returns a dict: {'status':'fresh', spot, flip, flip_side,
    flip_dist, flip_dist_pct, magnet, magnet_age_s, at, age_s} or a
    miss marker {'status':'missing'|'stale', 'age_s':...}. Never
    raises for missing/half rows — a bad TM read is a miss, and a
    miss only costs the B arms, never Arm A."""
    row = db.get(c, "tmgex:" + symbol, {}) or {}
    received = number(row.get("received")) or 0
    age = (now - received) if received else None
    if not row or age is None:
        return {"status": "missing", "age_s": None}
    if age > FRESH_S:
        return {"status": "stale", "age_s": round(age, 1)}
    spot, flip = number(row.get("spot")), number(row.get("flip_src"))
    if spot is None or flip is None or spot <= 0 or flip <= 0:
        return {"status": "missing", "age_s": round(age, 1)}
    stamp = {"status": "fresh", "at": received, "age_s": round(age, 1),
             "spot": spot, "flip": flip,
             "flip_side": 1 if spot >= flip else -1,
             "flip_dist": round(spot - flip, 4),
             "flip_dist_pct": row.get("flip_dist_pct"),
             "magnet": None, "magnet_age_s": None}
    try:
        apex = db.get(c, "apex:" + symbol) or {}
    except Exception:
        apex = {}
    a_received = number((apex or {}).get("received")) or 0
    if a_received:
        stamp["magnet_age_s"] = round(now - a_received, 1)
        if now - a_received <= MAGNET_FRESH_S:
            stamp["magnet"] = trade_side_magnet(apex, spot, side)
    return stamp


def b1_member(stamp, side):
    """Filter arm: fresh TM agreeing with the trade's side."""
    if not stamp or stamp.get("status") != "fresh":
        return False
    if side == "long":
        return stamp["spot"] >= stamp["flip"]
    return stamp["spot"] <= stamp["flip"]


def b2_member(stamp, side):
    """Construction arm: fresh TM, a magnet strictly in the trade's
    direction (the magnet selection already enforces direction), and
    the flip on the stop side of spot."""
    if not stamp or stamp.get("status") != "fresh":
        return False
    if not stamp.get("magnet"):
        return False
    if side == "long":
        return stamp["flip"] < stamp["spot"]
    return stamp["flip"] > stamp["spot"]


def observe(db, c, study, signal, spec, now, stamp):
    """Create the B1/B2 shadow trials for one covered setup.

    `stamp` is the snapshot already embedded in the Arm A trial.
    Each arm is attempted independently and swallows its own errors;
    returns {'B1': trial_id, 'B2': trial_id} for the arms created
    (or already present — study.start dedupes by source id)."""
    made = {}
    side = signal["side"]
    if b1_member(stamp, side):
        try:
            clone = {**signal, "id": signal["id"] + ":tm-b1",
                     "strategy": signal["strategy"] + "|tm-b1"}
            made["B1"] = study.start(
                c, clone, now, spec, alerted=False, primary=False,
                tm_stamp=stamp, tm_arm="B1")
        except Exception:
            log.exception("scanner_tm_ab B1 start failed for %s",
                          signal.get("id"))
    if b2_member(stamp, side):
        try:
            clone = {**signal, "id": signal["id"] + ":tm-b2",
                     "strategy": signal["strategy"] + "|tm-b2"}
            made["B2"] = study.start(
                c, clone, now, spec, alerted=False, primary=False,
                tm_stamp=stamp, tm_arm="B2",
                bracket_override={"stop": stamp["flip"],
                                  "target": stamp["magnet"]["price"]})
        except Exception:
            log.exception("scanner_tm_ab B2 start failed for %s",
                          signal.get("id"))
    return made
