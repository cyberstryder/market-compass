"""Futures gamma rows derived from TraderMatrix cash-index GEX.

TraderMatrix publishes no futures GEX (verified live 2026-12-10):
/gex/NQ/matrix, /gex/MNQ/matrix and /gex/MES/matrix all return
{"error": "No GEX matrix available"}, and /gex/ES/matrix resolves to an
unrelated ~$70 equity (spot 70.575, strikes 75/80), not the E-mini. What
the vendor does publish is the cash-index matrices the futures track --
SPX for ES, NDX for NQ -- so the futures rows the chart and evidence
readers consume (gamma_levels:NQ/ES, gamma_flip:NQ/ES) are derived here:
every index level is shifted by the live futures-minus-index basis taken
from our own Databento bars at poll time.

Converted rows are labeled (converted_from / basis / futures_alias) so
no consumer mistakes them for vendor-direct futures data.
"""

# Cash-index symbol -> (futures gamma symbol, futures bar alias).
INDEX_TO_FUTURES = {"SPX": ("ES", "MES.c.0"), "NDX": ("NQ", "MNQ.c.0")}

# A basis beyond 2% of the index spot means the resolved bar key is the
# wrong contract/instrument; refuse to convert rather than misplace
# every level.
MAX_BASIS_FRACTION = 0.02
# The futures bar must be fresh against the matrix receipt, or the
# basis (and therefore every shifted level) is stale.
MAX_BAR_AGE_SECONDS = 900

_CONVERSION_NOTE = (" Converted from the cash-index matrix: levels shifted "
                    "by the live futures-minus-index basis.")


def _shift(value, basis):
    return None if value is None else round(float(value) + basis, 2)


def convert_flip(flip, basis, futures_spot):
    """Shift a compute_flip result into futures price space."""
    out = dict(flip or {})
    flip_at = out.get("flip")
    if flip_at is not None:
        flip_at = _shift(flip_at, basis)
        out["flip"] = flip_at
    if futures_spot and flip_at:
        out["spot"] = float(futures_spot)
        out["distance_pct"] = round((futures_spot - flip_at) / flip_at * 100, 3)
        out["regime"] = ("above_flip" if futures_spot > flip_at else
                         "below_flip" if futures_spot < flip_at else "at_flip")
    out["method"] = ((out.get("method") or "") + _CONVERSION_NOTE).strip()
    return out


def convert_levels(levels, basis, futures_spot):
    """Shift a compute_levels result into futures price space."""
    out = dict(levels or {})
    lv = out.get("levels")
    if isinstance(lv, dict):
        lv = dict(lv)
        for field in ("call_wall", "put_wall", "neutral_gamma", "concentration"):
            if lv.get(field) is not None:
                lv[field] = _shift(lv[field], basis)
        out["levels"] = lv
    if futures_spot:
        out["spot"] = float(futures_spot)
        lv = out.get("levels") or {}
        neutral = lv.get("neutral_gamma")
        if neutral:
            out["distance_to_neutral_pct"] = round(
                (futures_spot - neutral) / neutral * 100, 3)
            out["regime"] = ("above_flip" if futures_spot > neutral else
                             "below_flip" if futures_spot < neutral else "at_flip")
        call_wall, put_wall = lv.get("call_wall"), lv.get("put_wall")
        if call_wall and put_wall:
            out["position"] = ("above_call_wall" if futures_spot > call_wall else
                               "below_put_wall" if futures_spot < put_wall else
                               "between_walls")
    out["method"] = ((out.get("method") or "") + _CONVERSION_NOTE).strip()
    return out
