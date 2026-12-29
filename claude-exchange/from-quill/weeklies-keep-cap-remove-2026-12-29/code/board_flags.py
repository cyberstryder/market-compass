#!/usr/bin/env python3
"""Display-only board flags for the Weeklies Monday Shadow Board.

Approved by Josh 2026-12-22 after the Dec-21 board's top 10 turned out
to be 9 calls with 5 semiconductor names and the board carried no
concentration or event-risk annotation. These flags are ANNOTATIONS
ONLY: they never change pick selection, ordering, tiers, targets, or
any scorer. They are computed at rendering time (the PDF generator)
from the already-ordered picks plus the Compass intel store, and any
failure degrades to an explicit "data unavailable" line — the board
itself always renders exactly as before.

Flag 1 — Concentration (top 10): direction split (calls/puts) of the
first 10 picks in board order, plus every sector holding 2+ of the
top 10, using the explicit ticker->sector map below.

Flag 2 — Earnings + macro for the board week:
  (a) any board pick whose company reports earnings between the board
      Monday and that pick's own expiry. Sources, both already landing
      in the Compass intel store (GET /api/tradermatrix-intel):
      intel:earnings' "all_earnings" (the vendor's full earnings
      calendar for the current Mon-Fri week, stored beside the
      OPRA-filtered copy by compass/tradermatrix_intel.refresh_intel)
      and intel:web_scrape's "earnings_flow" rows (flow-filtered,
      17-day window). A source whose record date falls outside the
      board week, or whose fetch is marked failed in the record, is
      treated as unavailable; if neither source is usable the flag
      prints "earnings data unavailable" instead of claiming none.
  (b) high-impact US macro prints scheduled Mon-Fri of the board
      week, from intel:economic's stored "high_impact" list (the
      engine's keyword/impact-filtered copy of the TraderMatrix
      economic calendar), further matched to the PCE / CPI / FOMC /
      NFP / GDP classes by title.

Stdlib only. CLI for verification:
    board_flags.py <board.json> [--intel <intel.json>]
With no --intel, the live intel endpoint is fetched via curl
(urllib truncates large responses on this host).
"""
import json
import os
import subprocess
import sys
from datetime import date, timedelta

INTEL_URL = "https://marketcompass.up.railway.app/api/tradermatrix-intel"

# ---------------------------------------------------------------- sectors
# Explicit ticker -> sector map for the board universe (every ticker on
# the cached boards through 2026-12-21, plus the chip names Josh named
# and regular large-cap board candidates). SMH is classed as
# Semiconductors deliberately: it is the semiconductor ETF, and the
# 2026-12-21 acceptance truth counts it as the 5th semi in the top 10.
# Index ETFs (QQQ/IWM/ARKK/XLK) are their own bucket so they never
# inflate a single-name sector.
SECTORS = {
    # Semiconductors (incl. semi equipment/design and the SMH ETF)
    "AMD": "Semiconductors", "AMAT": "Semiconductors",
    "ARM": "Semiconductors", "ASML": "Semiconductors",
    "AVGO": "Semiconductors", "INTC": "Semiconductors",
    "KLAC": "Semiconductors", "LRCX": "Semiconductors",
    "MRVL": "Semiconductors", "MU": "Semiconductors",
    "NVDA": "Semiconductors", "QCOM": "Semiconductors",
    "SMH": "Semiconductors", "TXN": "Semiconductors",
    "TSM": "Semiconductors",
    # Tech hardware / infrastructure
    "AAPL": "Tech hardware", "SMCI": "Tech hardware",
    # Software & internet platforms
    "ADBE": "Software", "CRM": "Software", "CRWD": "Software",
    "DDOG": "Software", "NET": "Software", "NOW": "Software",
    "ORCL": "Software", "PANW": "Software", "PLTR": "Software",
    "SHOP": "Software", "SNOW": "Software", "ZS": "Software",
    "GOOGL": "Internet & media", "META": "Internet & media",
    "NFLX": "Internet & media", "BABA": "Internet & media",
    "ABNB": "Internet & media", "BKNG": "Internet & media",
    "MAR": "Internet & media", "UBER": "Internet & media",
    # Financials
    "AXP": "Financials", "BAC": "Financials", "GS": "Financials",
    "JPM": "Financials", "MA": "Financials", "MS": "Financials",
    "WFC": "Financials",
    # Crypto-linked
    "COIN": "Crypto-linked", "MARA": "Crypto-linked",
    "MSTR": "Crypto-linked",
    # Healthcare
    "ABBV": "Healthcare", "ISRG": "Healthcare", "JNJ": "Healthcare",
    "MRK": "Healthcare", "PFE": "Healthcare", "TMO": "Healthcare",
    "UNH": "Healthcare",
    # Energy
    "COP": "Energy", "CVX": "Energy", "XLE": "Energy", "XOM": "Energy",
    # Consumer
    "HD": "Consumer", "LOW": "Consumer", "MCD": "Consumer",
    "NKE": "Consumer", "SBUX": "Consumer", "TGT": "Consumer",
    # Industrials
    "CAT": "Industrials", "DE": "Industrials", "GE": "Industrials",
    "RTX": "Industrials",
    # Index / diversified ETFs
    "ARKK": "Index ETF", "IWM": "Index ETF", "QQQ": "Index ETF",
    "XLK": "Index ETF",
}
UNMAPPED = "Unmapped"


def sector_of(ticker):
    return SECTORS.get(str(ticker or "").upper(), UNMAPPED)


# ------------------------------------------------------------- flag 1
def concentration_lines(ordered_picks, top_n=10):
    """Flag lines for the top of the board. `ordered_picks` must
    already be in board order (the caller's ranking is untouched)."""
    top = list(ordered_picks)[:top_n]
    if not top:
        return ["Concentration: board is empty."]
    calls = sum(1 for p in top if p.get("dir") == "CALL")
    puts = sum(1 for p in top if p.get("dir") == "PUT")
    put_names = ", ".join(str(p.get("t")) for p in top
                          if p.get("dir") == "PUT")
    call_names = ", ".join(str(p.get("t")) for p in top
                           if p.get("dir") == "CALL")
    if puts and calls:
        split = (f"{calls} call{'s' if calls != 1 else ''} / "
                 f"{puts} put{'s' if puts != 1 else ''}")
        detail = f"puts: {put_names}" if puts <= calls else \
            f"calls: {call_names}"
    elif puts:
        split = f"{puts} put{'s' if puts != 1 else ''}"
        detail = f"puts: {put_names}"
    else:
        split = f"{calls} call{'s' if calls != 1 else ''}"
        detail = f"calls: {call_names}"
    lines = [f"Top {len(top)} concentration: {split} ({detail})."]
    by_sector = {}
    for i, p in enumerate(top, start=1):
        by_sector.setdefault(sector_of(p.get("t")), []).append(
            (i, str(p.get("t"))))
    for sector, members in sorted(by_sector.items(),
                                  key=lambda kv: -len(kv[1])):
        if len(members) < 2:
            continue
        names = ", ".join(f"{t} (#{i})" for i, t in members)
        lines.append(f"{sector}: {len(members)} of top {len(top)} "
                     f"\u2014 {names}.")
    if not any(len(m) >= 2 for m in by_sector.values()):
        lines.append("No sector holds 2+ of the top "
                     f"{len(top)}.")
    return lines


# ------------------------------------------------------------- flag 2
MACRO_CLASSES = ("PCE", "Consumer Price Index", "CPI", "FOMC",
                 "Federal Open Market", "Nonfarm", "Non-Farm",
                 "Payrolls", "Gross Domestic Product", "GDP")


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _week_window(week_monday):
    return week_monday, week_monday + timedelta(days=4)  # Mon..Fri


def _record_in_week(record_date, monday, friday):
    d = _d(record_date)
    return d is not None and monday - timedelta(days=1) <= d <= \
        friday + timedelta(days=2)


def earnings_lines(week_monday, picks, intel):
    """Earnings-before-expiry lines. Returns (lines, detail_dict)."""
    monday, friday = _week_window(week_monday)
    intel = intel or {}
    events = []          # (ticker, date, timing)
    sources_used = []
    problems = []

    earn_rec = intel.get("earnings") or {}
    all_earn = earn_rec.get("all_earnings") or []
    if all_earn and _record_in_week(earn_rec.get("date"), monday, friday):
        for ev in all_earn:
            d = _d(ev.get("date"))
            if ev.get("symbol") and d:
                events.append((str(ev["symbol"]).upper(), d,
                               ev.get("time")))
        sources_used.append("intel earnings calendar")
    elif all_earn:
        problems.append("earnings calendar record is stale "
                        f"({earn_rec.get('date')})")

    web = intel.get("web_scrape") or {}
    flow = web.get("earnings_flow") or []
    flow_failed = any("earnings_flow" in str(e) and
                      ("fail" in str(e).lower() or
                       "carried over" in str(e).lower())
                      for e in web.get("errors") or [])
    flow_fresh = [r for r in flow
                  if _d(r.get("date")) and _d(r.get("date")) >= monday]
    if flow and not flow_failed and flow_fresh:
        for r in flow:
            d = _d(r.get("date"))
            if r.get("ticker") and d:
                events.append((str(r["ticker"]).upper(), d,
                               r.get("timing")))
        sources_used.append("earnings flow")
    elif flow_failed:
        problems.append("earnings-flow feed failed (stale rows "
                        "carried over)")

    if not sources_used:
        why = "; ".join(problems) if problems else "no intel record"
        return ([f"Earnings before expiry: data unavailable ({why}) "
                 "\u2014 earnings flags not shown."],
                {"available": False, "problems": problems, "hits": []})

    hits = []
    seen = set()
    for p in picks:
        t = str(p.get("t") or "").upper()
        exp = _d(p.get("exp"))
        if not t or exp is None:
            continue
        for sym, d, timing in events:
            if sym == t and monday <= d <= exp and (t, d) not in seen:
                seen.add((t, d))
                hits.append({"t": t, "date": d.isoformat(),
                             "timing": timing, "exp": exp.isoformat()})
    hits.sort(key=lambda h: (h["date"], h["t"]))
    src = " + ".join(sources_used)
    if not hits:
        line = (f"Earnings before expiry: none of this board's picks "
                f"report before their expiry (per {src}).")
        if problems:
            line += f" Note: {'; '.join(problems)}."
        return [line], {"available": True, "hits": [], "src": src,
                        "problems": problems}
    parts = []
    for h in hits:
        wd = _d(h["date"]).strftime("%a %m/%d")
        tim = f" {h['timing']}" if h["timing"] else ""
        parts.append(f"{h['t']} {wd}{tim} (expires "
                     f"{_d(h['exp']).strftime('%a %m/%d')})")
    return ([f"Earnings before expiry: " + " \u00b7 ".join(parts) +
             f" (per {src})."],
            {"available": True, "hits": hits, "src": src,
             "problems": problems})


def macro_lines(week_monday, intel):
    """High-impact macro lines for Mon-Fri of the board week."""
    monday, friday = _week_window(week_monday)
    intel = intel or {}
    econ = intel.get("economic") or {}
    rows = econ.get("high_impact") or []
    if not rows or not _record_in_week(econ.get("date"), monday, friday):
        return (["Macro this week: data unavailable \u2014 macro "
                 "flags not shown."], {"available": False, "hits": []})
    hits = []
    for ev in rows:
        d = _d(ev.get("date"))
        title = str(ev.get("title") or "")
        if d is None or not (monday <= d <= friday):
            continue
        if not any(k.lower() in title.lower() for k in MACRO_CLASSES):
            continue
        hits.append({"date": d.isoformat(),
                     "weekday": d.strftime("%a"),
                     "time": ev.get("time"), "title": title,
                     "impact": ev.get("impact")})
    hits.sort(key=lambda h: (h["date"], str(h["time"] or "")))
    if not hits:
        return (["Macro this week: no PCE/CPI/FOMC/NFP/GDP-class "
                 "prints scheduled Mon\u2013Fri."],
                {"available": True, "hits": []})
    parts = []
    for h in hits:
        md = _d(h["date"]).strftime("%a %m/%d")
        tim = f" {h['time']}" if h["time"] else ""
        parts.append(f"{md}{tim} \u2014 {h['title']}")
    return (["Macro this week: " + " \u00b7 ".join(parts) + "."],
            {"available": True, "hits": hits})


def backdrop_lines(week_monday, intel):
    """Market-health backdrop lines for the top of the capped
    section (Josh, approved 2026-12-27). Render-only context from
    the intel payload's market_health block — it never touches
    selection or order. Returns (lines, report); lines is empty
    when the block is missing or its newest signal is more than
    4 days before the board Monday (a holiday-shortened prior
    week) — the reason lands in the build's stdout JSON, never
    as a placeholder line on the PDF."""
    intel = intel or {}
    mh = intel.get("market_health") or {}
    signals = mh.get("signals") or []
    if not signals or mh.get("score") is None:
        return [], {"available": False,
                    "reason": "no market_health block"}
    asofs = [d for d in (_d(s.get("asOf")) for s in signals) if d]
    if not asofs:
        return [], {"available": False, "reason": "no signal dates"}
    newest = max(asofs)
    monday = (week_monday if isinstance(week_monday, date)
              else _d(week_monday))
    if monday is not None and (monday - newest).days > 4:
        return [], {"available": False,
                    "reason": f"stale (newest signal {newest})"}
    score = mh.get("score")
    max_score = mh.get("max_score", 5)
    label = str(mh.get("label") or "").strip()
    # Counts derive from the signal statuses themselves, NOT the
    # block's alert_count/watch_count: those count scored signals
    # only (both fixture ALERTs are unscored, so the block says
    # 0 alerts while two signals carry ALERT) and would contradict
    # the flagged line printed below.
    alerts = sum(1 for s in signals if s.get("status") == "ALERT")
    watches = sum(1 for s in signals if s.get("status") == "WATCH")
    head = (f"Market backdrop \u2014 market health {score:g} of "
            f"{max_score:g}" + (f" ({label})" if label else "")
            + f", as of {newest.strftime('%b %d')}: "
              f"{alerts} alert{'s' if alerts != 1 else ''} \u00b7 "
              f"{watches} watch{'es' if watches != 1 else ''} "
              f"across {len(signals)} checks.")
    lines = [head]
    flagged = [s for s in signals
               if s.get("status") in ("ALERT", "WATCH")
               and s.get("summary")]
    if flagged:
        lines.append(" \u00b7 ".join(
            f"{str(s.get('category') or '').title()}: "
            f"{s['summary']}" for s in flagged))
    else:
        lines.append("All market-health checks clear.")
    for s in signals:
        if (s.get("id") == "vol_vix_term_structure"
                and s.get("status") == "CLEAR" and s.get("summary")):
            lines.append(f"Vol regime: {s['summary']}")
            break
    return lines, {"available": True, "score": score,
                   "label": label, "as_of": newest.isoformat(),
                   "flagged": [s.get("id") for s in flagged]}


def flag_lines(week_monday, ordered_picks, intel):
    """All flag lines for the board. Never raises."""
    try:
        lines = concentration_lines(ordered_picks)
    except Exception as e:  # flags must never break the board
        lines = [f"Concentration flag unavailable ({e})."]
    try:
        e_lines, _ = earnings_lines(week_monday, ordered_picks, intel)
        lines += e_lines
    except Exception as e:
        lines.append(f"Earnings flag unavailable ({e}).")
    try:
        m_lines, _ = macro_lines(week_monday, intel)
        lines += m_lines
    except Exception as e:
        lines.append(f"Macro flag unavailable ({e}).")
    return lines


# ------------------------------------------------------------- intel IO
def fetch_intel():
    """Live intel record via curl (same unauthenticated route
    tm_rest_fetch.py uses). Returns dict or None on any failure."""
    env_path = os.environ.get("WEEKLIES_INTEL_JSON")
    if env_path:
        try:
            with open(env_path) as f:
                return json.load(f)
        except Exception:
            return None
    try:
        proc = subprocess.run(
            ["curl", "-s", "--max-time", "30", INTEL_URL],
            capture_output=True, text=True, timeout=40)
        if proc.returncode != 0 or not proc.stdout:
            return None
        data = json.loads(proc.stdout)
        return data if isinstance(data, dict) and data.get("ok") else None
    except Exception:
        return None


def _rank_key(p):
    """Mirror of generate_weeklies_pdf.rank_key (board order)."""
    if p.get("board_rank") is not None:
        return (0, p["board_rank"])
    for k in ("cost_rank", "cost_key"):
        if p.get(k) is not None:
            return (1, p[k])
    ask = p.get("ask")
    return (2, ask if ask is not None else float("inf"))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    intel = None
    if "--intel" in sys.argv:
        with open(sys.argv[sys.argv.index("--intel") + 1]) as f:
            intel = json.load(f)
    elif args:
        intel = fetch_intel()
    board = json.load(open(args[0])) if args else {"picks": []}
    picks = sorted(board.get("picks", []), key=_rank_key)
    monday = _d(board.get("week")) or date.today()
    for line in flag_lines(monday, picks, intel):
        print(line)
