"""Complete-coverage premium pricing for the Weeklies board (2026-12-10).

The strict scorer (smoothers_scorecard.option_result) prices only picks
whose entry AND exit quotes pass its usability gates. That measured
subset is winners-only by construction — exit quotes are captured at
target-touch detection, so a LOSS never carries one — and the gates
exclude roughly half of every board. The strict scorer stays the strict
ruler, untouched; nothing here changes its gates or reprices its subset.

This module is the additive COMPLETE BASIS behind the Friday report: it
prices EVERY resolved pick from recorded data and tags each pick with
the basis its price rests on, instead of blanking it:

  MEASURED        both quotes passed the strict gates; the value is the
                  strict scorer's value, identical to the cent.
  ESTIMATED-WIDE  a recorded quote was stamped wide_spread; the recorded
                  bid/ask are used as-is (full-spread crossing, the
                  pessimistic fill assumption).
  ESTIMATED-STALE a recorded quote failed only freshness or the pair
                  failed only time-ordering; recorded bid/ask as-is.
  SNAPSHOT        priced from the week's chain_eod archive — Friday's
                  snapshot first, else the nearest earlier snapshot that
                  week. The basis for every non-winner (no touch exit
                  exists) and the fallback when a winner's recorded
                  touch-exit bid is absent.
  NOT PRICED      no recorded price exists; counted, with the reason.
                  The design goal is zero of these.

Entry is always the recorded Monday entry ask. Winners price at the
recorded touch-exit bid; non-winners at the snapshot bid (an expired
worthless contract prices at its recorded snapshot bid, 0.00 included).
No price is ever invented: if it is not in the records, the pick is
NOT PRICED.
"""
from collections import Counter

try:  # repo use: the real strict scorer decides MEASURED
    from .smoothers_scorecard import option_result as _strict_option_result
    from .smoothers_scorecard import FEE_PER_CONTRACT
except Exception:  # vendored beside the Friday report generator
    _strict_option_result = None
    FEE_PER_CONTRACT = 1.32

MEASURED = 'MEASURED'
ESTIMATED_WIDE = 'ESTIMATED-WIDE'
ESTIMATED_STALE = 'ESTIMATED-STALE'
SNAPSHOT = 'SNAPSHOT'
NOT_PRICED = 'NOT PRICED'

BASES = (MEASURED, ESTIMATED_WIDE, ESTIMATED_STALE, SNAPSHOT, NOT_PRICED)

BASIS_STATEMENT = (
    'Premium: winners at recorded touch-exit bids; non-winners at '
    'Friday close from the chain archive; estimated rows flagged')


def _number(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float('inf'), float('-inf')) else None


def occ_key(symbol):
    """Canonical bare OCC key (mirrors native_smoothers._occ_key): the
    chain_eod archive may store the same contract 'O:'-prefixed."""
    if not isinstance(symbol, str):
        return None
    return symbol[2:] if symbol.startswith('O:') else symbol


def snapshot_bids(payload):
    """(date, {occ_key: bid}) from one chain_eod event payload. A recorded
    bid of 0.00 is a real price (worthless at the close) and is kept;
    rows without a numeric bid contribute nothing."""
    bids = {}
    for row in (payload or {}).get('contracts') or []:
        key = occ_key(row.get('symbol'))
        bid = _number((row.get('quote') or {}).get('bid'))
        if key is not None and bid is not None and bid >= 0:
            bids[key] = bid
    return (payload or {}).get('date'), bids


def order_snapshot_days(day_bids, friday):
    """Order [(date, bids), ...] for one ticker by pricing preference:
    Friday first, then the nearest earlier day (the task's fallback:
    the nearest available snapshot that week)."""
    return sorted(day_bids,
                  key=lambda db: (db[0] != friday, -_date_ordinal(db[0])))


def _date_ordinal(date_str):
    try:
        y, m, d = (int(x) for x in str(date_str).split('-'))
        return y * 372 + m * 31 + d
    except Exception:
        return 0


def _mirror_strict_result(p, fee):
    """The strict scorer's checks, mirrored for vendored use (the repo
    path always uses smoothers_scorecard.option_result itself; the repo
    tests pin this mirror to it). Returns (net_pnl, reason)."""
    if p.get('status') not in ('WIN', 'LOSS'):
        return None, 'underlying_signal_unresolved'
    contract = p.get('contract') or {}
    quotes = [p.get('quote') or {}, p.get('exit_quote') or {}]
    for label, q in zip(('entry', 'exit'), quotes):
        bid, ask = _number(q.get('bid')), _number(q.get('ask'))
        age = _number(q.get('quote_age_seconds'))
        if (q.get('status') != 'available' or bid is None or ask is None
                or not 0 <= bid <= ask or ask <= 0 or age is None
                or not 0 <= age <= 5):
            return None, label + '_quote_not_usable'
        if (not contract.get('symbol')
                or (q.get('contract') or {}).get('symbol') != contract['symbol']):
            return None, label + '_contract_mismatch'
    start = _number(quotes[0].get('quote_at_ms'))
    end = _number(quotes[1].get('quote_at_ms'))
    resolution = _number(p.get('resolution_time'))
    if (start is None or end is None or end < start or resolution is None
            or end < resolution * 1000 - 5000):
        return None, 'exit_quote_time_not_valid'
    if _number(contract.get('multiplier')) != 100:
        return None, 'unsupported_contract_multiplier'
    return round((quotes[1]['bid'] - quotes[0]['ask']) * 100 - fee, 2), None


def _strict_result(p, fee):
    if _strict_option_result is not None:
        r = _strict_option_result(p, fee)
        return r.get('net_pnl'), r.get('reason')
    return _mirror_strict_result(p, fee)


def _quote_flag(q):
    """Quality flag for one recorded quote whose bid/ask are usable
    numbers: 'wide_spread', 'stale', or None when it passed the strict
    freshness/status checks."""
    if not isinstance(q, dict):
        return 'stale'
    if q.get('status') == 'wide_spread':
        return 'wide_spread'
    age = _number(q.get('quote_age_seconds'))
    if q.get('status') != 'available' or age is None or not 0 <= age <= 5:
        return 'stale'
    return None


def _sane_pair(q):
    """(bid, ask) when both are recorded numbers with 0 <= bid <= ask and
    ask > 0 — the recorded prices exist, whatever their quality flags."""
    if not isinstance(q, dict):
        return None
    bid, ask = _number(q.get('bid')), _number(q.get('ask'))
    if bid is None or ask is None or not 0 <= bid <= ask or ask <= 0:
        return None
    return bid, ask


def _snapshot_price(contract, chain_days):
    """(bid, date) for the contract from the first snapshot day (in
    preference order) that carries it, else (None, None)."""
    want = occ_key((contract or {}).get('symbol'))
    if want is None:
        return None, None
    for date_str, bids in chain_days or ():
        if want in (bids or {}):
            return bids[want], date_str
    return None, None


def complete_result(p, chain_days=(), fee=FEE_PER_CONTRACT):
    """Price one board pick on the complete basis.

    ``chain_days`` is this pick's ticker's [(date, {occ_key: bid}), ...]
    snapshot days in preference order (see order_snapshot_days)."""
    status = p.get('status')
    if status not in ('WIN', 'LOSS', 'UNRESOLVED'):
        return dict(status='pending', basis=None, net_pnl=None,
                    reason='underlying_signal_unresolved')
    contract = p.get('contract') or {}
    if _number(contract.get('multiplier')) != 100:
        return dict(status='not_priced', basis=NOT_PRICED, net_pnl=None,
                    reason='unsupported_contract_multiplier')
    entry_q = p.get('quote') or {}
    entry_pair = _sane_pair(entry_q)
    if entry_pair is None:
        return dict(status='not_priced', basis=NOT_PRICED, net_pnl=None,
                    reason='entry_ask_not_recorded')
    if (entry_q.get('contract') or {}).get('symbol') != contract.get('symbol'):
        return dict(status='not_priced', basis=NOT_PRICED, net_pnl=None,
                    reason='entry_contract_mismatch')
    entry_ask = entry_pair[1]
    entry_flag = _quote_flag(entry_q)

    if status == 'WIN':
        strict_net, _reason = _strict_result(p, fee)
        if strict_net is not None:
            exit_bid = _number((p.get('exit_quote') or {}).get('bid'))
            return dict(status='priced', basis=MEASURED, net_pnl=strict_net,
                        entry_ask=entry_ask, exit_bid=exit_bid,
                        exit_source='touch_exit_quote', snapshot_date=None,
                        entry_flag=entry_flag)
        exit_q = p.get('exit_quote') or {}
        exit_pair = _sane_pair(exit_q)
        if (exit_pair is not None
                and (exit_q.get('contract') or {}).get('symbol')
                == contract.get('symbol')):
            wide = (entry_flag == 'wide_spread'
                    or exit_q.get('status') == 'wide_spread')
            return dict(status='priced',
                        basis=ESTIMATED_WIDE if wide else ESTIMATED_STALE,
                        net_pnl=round((exit_pair[0] - entry_ask) * 100 - fee, 2),
                        entry_ask=entry_ask, exit_bid=exit_pair[0],
                        exit_source='touch_exit_quote', snapshot_date=None,
                        entry_flag=entry_flag)
        # No recorded touch-exit bid to price from: fall through to the
        # snapshot basis rather than blanking a resolved winner.
    bid, snap_date = _snapshot_price(contract, chain_days)
    if bid is not None:
        return dict(status='priced', basis=SNAPSHOT,
                    net_pnl=round((bid - entry_ask) * 100 - fee, 2),
                    entry_ask=entry_ask, exit_bid=bid,
                    exit_source='chain_snapshot', snapshot_date=snap_date,
                    entry_flag=entry_flag)
    return dict(status='not_priced', basis=NOT_PRICED, net_pnl=None,
                reason='exit_bid_not_recorded' if status == 'WIN'
                else 'contract_absent_from_snapshots',
                entry_flag=entry_flag)


def summarize_complete(rows):
    """Aggregate complete_result dicts (each already merged with its
    pick's ticker/status by the caller, or standalone): counts and net
    per basis, the complete total, and NOT PRICED reasons."""
    counts = Counter()
    nets = Counter()
    reasons = Counter()
    for r in rows:
        if r.get('status') == 'pending':
            counts['pending'] += 1
            continue
        basis = r.get('basis') or NOT_PRICED
        counts[basis] += 1
        if r.get('net_pnl') is not None:
            nets[basis] += r['net_pnl']
        if r.get('reason'):
            reasons[r['reason']] += 1
    total = round(sum(nets.values()), 2)
    return dict(counts=dict(counts),
                net_by_basis={b: round(nets[b], 2) for b in nets},
                measured_net=round(nets.get(MEASURED, 0.0), 2),
                estimated_net=round(nets.get(ESTIMATED_WIDE, 0.0)
                                    + nets.get(ESTIMATED_STALE, 0.0), 2),
                snapshot_net=round(nets.get(SNAPSHOT, 0.0), 2),
                complete_net=total,
                not_priced=counts.get(NOT_PRICED, 0),
                not_priced_reasons=dict(reasons),
                basis='complete')
