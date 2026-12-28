"""Watcher-facing board order by per-name touch-exit record (2026-11-28).

Josh's decision 2026-11-28: the Monday shadow board, its detailed
SCORED ENTRY cards, and its compact batches are ordered by each name's
cumulative TOUCH-EXIT record — sell at the target touch, priced at real
OPRA cbbo-1m bids (the 2026-11-27 touch-exit repricing basis) — instead
of cheapest-to-trade. He chose the touch record over the stored last-5
record because it prices real exits on one fixed window for every name.

PRESENTATION ONLY. Signal generation, quality scoring/tiers, the
executable-cost annotation (smoothers_cost: cost_key / cost_rank /
friction stay stored, unchanged, for audit and for the Tuesday cell's
cost-halves value split), cohort/horizon/Tuesday scoring, and every
registered measurement (the capped R0 arm and the R2/R4 forward test
derive their OWN orderings from stored entry asks and Monday marks —
neither consumes board position or cost_rank) are untouched.

Ordering rule (frozen for this change):
  1. Names WITH a touch record, by cumulative touch-exit net descending.
  2. Names WITHOUT a record, after all recorded names.
  Ties — and the whole unrecorded tail — keep the incoming executable-
  cost order (the input list is smoothers_cost.annotate()'s output).
  Every pick is stamped board_rank (1..N) plus the record values used
  (touch_record_net / touch_record_scored; None when unrecorded).

Record source, in precedence order:
  1. The state row '<VERSION>:touch_record', when it parses and its
     as_of is at least the bundled seed's as_of (a future writer with
     fresher data wins; a stale row never shadows a fresher seed).
  2. The bundled seed (smoothers_touch_record.json next to this module:
     the six recorded boards 2026-10-19..2026-11-23 from the 2026-11-27
     repricing study). On first read the seed is written into the state
     row, so a future authenticated writer has a live row to replace.
  Refreshes ship as small updates to the bundled JSON (bump as_of and
  the record values) — there is no production write endpoint for this
  row, and none is invented here.

FAILURE RULE: any problem reading the record (missing file, malformed
JSON, DB error) yields an empty record, which makes the presentation
order exactly the incoming cost order. Board generation never fails
over a presentation input.
"""
import json
import logging
from pathlib import Path

from .market import number

STATE_KEY_SUFFIX = ':touch_record'
SEED_PATH = Path(__file__).with_name('smoothers_touch_record.json')
DETAILED_COUNT = 10

log = logging.getLogger('uvicorn.error')


def _clean(raw):
    """Normalize a raw record payload to {'as_of': str, 'records':
    {TICKER: {'net': float, 'scored': int|None}}}; None when the shape
    is unusable. Individual malformed entries are dropped, never
    guessed."""
    if not isinstance(raw, dict):
        return None
    records = raw.get('records')
    if not isinstance(records, dict):
        return None
    out = {}
    for ticker, entry in records.items():
        if not isinstance(entry, dict):
            continue
        net = number(entry.get('net'))
        if net is None or not str(ticker or ''):
            continue
        scored = entry.get('scored')
        out[str(ticker)] = {'net': float(net),
                            'scored': int(scored) if number(scored) is not None else None}
    return {'as_of': str(raw.get('as_of') or ''), 'records': out}


def load_seed():
    """The bundled six-board touch record; None when unreadable."""
    try:
        return _clean(json.loads(SEED_PATH.read_text()))
    except Exception:
        log.exception('smoothers_board_order: bundled touch record unreadable; board falls back to cost order')
        return None


def resolve_record(db, c, version):
    """The touch record to order this week's board by, as a plain
    {ticker: {'net','scored'}} dict ({} = no record = cost order).
    Never raises."""
    try:
        seed = load_seed()
        state = None
        try:
            state = _clean(db.get(c, version + STATE_KEY_SUFFIX))
        except Exception:
            log.exception('smoothers_board_order: touch-record state read failed; using bundled seed')
        if state is not None and (seed is None
                                  or state['as_of'] >= seed['as_of']):
            return state['records']
        if seed is None:
            return {}
        if state is None:
            # Seed-on-first-read: give a future writer a live row.
            try:
                db.put(c, version + STATE_KEY_SUFFIX, seed)
            except Exception:
                log.exception('smoothers_board_order: touch-record seed write failed; ordering from the bundled seed')
        return seed['records']
    except Exception:
        log.exception('smoothers_board_order: record resolution failed; board falls back to cost order')
        return {}


def record_entry(record, ticker):
    entry = (record or {}).get(str(ticker or ''))
    return entry if isinstance(entry, dict) else None


def record_net(record, ticker):
    entry = record_entry(record, ticker)
    return number(entry.get('net')) if entry else None


def presentation_order(signals, record):
    """Reorder cost-annotated signals into watcher-facing board order
    and stamp board_rank / touch_record_net / touch_record_scored on
    each pick in place. The input order (executable-cost order from
    smoothers_cost.annotate) is the tie-break and the unrecorded tail's
    order; an empty record returns the input order unchanged."""
    rows = list(signals)
    recorded = [p for p in rows if record_net(record, p.get('ticker')) is not None]
    unrecorded = [p for p in rows if record_net(record, p.get('ticker')) is None]
    # Stable sort: equal nets keep their incoming cost order.
    recorded.sort(key=lambda p: -record_net(record, p.get('ticker')))
    out = recorded + unrecorded
    for idx, p in enumerate(out, start=1):
        entry = record_entry(record, p.get('ticker'))
        p['board_rank'] = idx
        p['touch_record_net'] = float(entry['net']) if entry else None
        p['touch_record_scored'] = entry.get('scored') if entry else None
    return out


def is_detailed(p):
    """Whether a pick gets an individual detailed entry card: top
    DETAILED_COUNT by board order (2026-11-28). Boards generated before
    board_rank existed fall back to the rule they were actually queued
    under — cost top-10, then the featured set."""
    if p.get('board_rank'):
        return p['board_rank'] <= DETAILED_COUNT
    if p.get('cost_rank'):
        return p['cost_rank'] <= DETAILED_COUNT
    return bool(p.get('is_featured'))


# ---------------------------------------------------------------
# Capped detailed-card selection (Josh, 2026-12-23)
#
# From the board of 2026-12-28, the picks that get individual
# detailed entry cards are the ADOPTED top-10 rule's selection —
# the same capped walk the board PDF prints (weeklies-pdf
# capped_top10.py) and the top-10 rule shadow scores
# (score_top10_rule.walk, arm capped_sector2): walk the board in
# board order; skip a pick whose contract costs more than $2,000
# (raised from $1,000 by Josh, 2026-12-28 — AMD back in)
# (recorded entry ask above $10.00); skip a pick when its sector
# already has SECTOR_CAP accepted picks; the first 10 accepted
# picks get detailed cards, the rest go compact. Boards before
# 2026-12-28 keep the is_detailed rule above, exactly as queued.
#
# The price basis is the pick's recorded entry ask — the batch-
# refreshed quote ask at generation (native quote.ask; the same
# fallback the hold-vs-touch shadow prices forward boards from —
# cohort_exit.entry_ask does not exist yet on Monday). A pick
# with no recorded ask (missing or zero) is never selected,
# matching the scorer's universe discipline.
#
# SECTORS below is a verbatim copy of the map in
# hidden_files/weeklies-pdf/board_flags.py (SECTORS + sector_of,
# including the 'Unmapped' bucket for tickers outside the map —
# the bucket counts toward the cap like any other). The rule
# shadow imports that file; the engine cannot, so the map is
# duplicated here with its source named. If the board universe
# gains a ticker, add it to BOTH maps.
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
UNMAPPED = 'Unmapped'
CAPPED_DETAILED_FROM = '2026-12-28'
SECTOR_CAP = 2
MAX_CONTRACT_PRICE = 2000.0


def sector_of(ticker):
    return SECTORS.get(str(ticker or '').upper(), UNMAPPED)


def entry_ask(p):
    """The pick's recorded entry ask (the batch-refreshed quote
    ask at generation); None when no usable ask is recorded."""
    q = p.get('quote')
    if not isinstance(q, dict):
        return None
    return number(q.get('ask'))


def capped_walk(ranked):
    """The adopted capped walk over picks already in board order.
    Returns the selected picks (at most DETAILED_COUNT). A port of
    score_top10_rule.walk with the capped_sector2 arm's cap, under
    the scorer's universe discipline (a recorded, non-zero entry
    ask). Price-skipped and cap-skipped picks never consume a
    sector slot; only accepted picks count toward their sector."""
    out = []
    sec_count = {}
    for p in ranked:
        if len(out) >= DETAILED_COUNT:
            break
        ask = entry_ask(p)
        if ask is None or ask == 0:
            continue
        if ask * 100 > MAX_CONTRACT_PRICE:
            continue
        sec = sector_of(p.get('ticker'))
        if sec_count.get(sec, 0) >= SECTOR_CAP:
            continue
        out.append(p)
        sec_count[sec] = sec_count.get(sec, 0) + 1
    return out


def detailed_ids(ranked, week):
    """Ids of the picks that get individual detailed entry cards
    for the board of `week` (the week's Monday, ISO). Boards
    before CAPPED_DETAILED_FROM: the is_detailed rule, unchanged.
    From CAPPED_DETAILED_FROM: the capped walk. The capped path
    RAISES on any failure — the caller decides the consequence
    (native generation queues no entry cards for the board);
    there is no silent fallback to the uncapped top 10."""
    if str(week) < CAPPED_DETAILED_FROM:
        return {p['id'] for p in ranked if is_detailed(p)}
    return {p['id'] for p in capped_walk(ranked)}
