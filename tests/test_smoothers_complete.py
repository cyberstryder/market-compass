"""Complete-basis premium pricing (compass/smoothers_complete.py).

The strict scorer prices only gate-passing quote pairs (a winners-only
subset by construction). The complete basis prices every resolved pick
from recorded data and tags the basis instead of blanking the pick.
These tests pin: MEASURED == the strict value to the cent, the
ESTIMATED-WIDE / ESTIMATED-STALE classes (incl. the MARA time-ordering
shape), SNAPSHOT pricing for non-winners from the chain archive
(worthless = recorded 0.00 bid), NOT PRICED counting, and the vendored
mirror's parity with the real strict scorer.
"""
from compass.smoothers_scorecard import option_result
from compass import smoothers_complete as sc

CONTRACT = {'symbol': 'DEMO260918C00102000', 'multiplier': 100,
            'strike': 102, 'expiration': '2026-09-18'}
T0 = 1_800_000_000  # seconds


def _q(bid, ask, at_s, age=1.0, status='available', symbol=None):
    return dict(status=status, bid=bid, ask=ask,
                quote_at_ms=int(at_s * 1000), quote_age_seconds=age,
                contract={'symbol': symbol or CONTRACT['symbol']})


def _pick(status='WIN', quote=None, exit_quote=None, **over):
    p = dict(id='x', week='2026-09-14', ticker='DEMO', status=status,
             direction='CALL', entry_price=100.0, target_price=102.0,
             model_entry_time=T0, resolution_time=T0 + 60,
             contract=dict(CONTRACT),
             quote=quote if quote is not None else _q(5.25, 5.45, T0),
             exit_quote=exit_quote if exit_quote is not None
             else _q(5.20, 5.45, T0 + 60))
    p.update(over)
    return p


CHAIN = [('2026-09-18', {'DEMO260918C00102000': 0.0}),
         ('2026-09-17', {'DEMO260918C00102000': 0.35})]


def test_measured_winner_equals_strict_to_the_cent():
    p = _pick()
    strict = option_result(p)
    assert strict['net_pnl'] == -26.32
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.MEASURED and r['net_pnl'] == strict['net_pnl']
    assert r['exit_source'] == 'touch_exit_quote'


def test_wide_entry_winner_is_estimated_wide():
    p = _pick(quote=_q(2.81, 3.75, T0, status='wide_spread'),
              exit_quote=_q(2.95, 5.35, T0 + 60, status='wide_spread'))
    assert option_result(p)['net_pnl'] is None
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.ESTIMATED_WIDE
    assert r['net_pnl'] == round((2.95 - 3.75) * 100 - 1.32, 2)


def test_stale_entry_winner_is_estimated_stale():
    p = _pick(quote=_q(38.20, 41.10, T0, age=5.092),
              exit_quote=_q(47.40, 48.00, T0 + 60, age=1.3))
    assert option_result(p)['net_pnl'] is None
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.ESTIMATED_STALE and r['net_pnl'] == 628.68


def test_ordering_only_failure_is_estimated_stale():
    # MARA shape: both quotes fresh and available, but the entry quote
    # was re-stamped after the exit capture, so the strict pair fails
    # time-ordering only.
    p = _pick(quote=_q(0.27, 0.29, T0 + 150),
              exit_quote=_q(0.28, 0.31, T0 + 20),
              resolution_time=T0 + 15)
    assert option_result(p)['reason'] == 'exit_quote_time_not_valid'
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.ESTIMATED_STALE and r['net_pnl'] == -2.32


def test_winner_without_recorded_exit_bid_falls_back_to_snapshot():
    p = _pick(exit_quote={'status': 'unavailable', 'reason': 'quote_missing'})
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.SNAPSHOT and r['exit_source'] == 'chain_snapshot'
    assert r['snapshot_date'] == '2026-09-18' and r['net_pnl'] == -546.32


def test_loss_priced_from_friday_snapshot():
    p = _pick(status='LOSS', exit_quote={'status': 'unavailable'})
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.SNAPSHOT and r['exit_bid'] == 0.0
    assert r['net_pnl'] == round((0.0 - 5.45) * 100 - 1.32, 2)


def test_snapshot_fallback_uses_nearest_earlier_day():
    p = _pick(status='LOSS', exit_quote={'status': 'unavailable'})
    r = sc.complete_result(p, [('2026-09-17', {'DEMO260918C00102000': 0.35})])
    assert r['basis'] == sc.SNAPSHOT and r['snapshot_date'] == '2026-09-17'
    assert r['exit_bid'] == 0.35


def test_loss_absent_from_snapshots_is_not_priced_and_counted():
    p = _pick(status='LOSS', exit_quote={'status': 'unavailable'})
    r = sc.complete_result(p, [('2026-09-18', {'OTHER': 1.0})])
    assert r['basis'] == sc.NOT_PRICED and r['net_pnl'] is None
    assert r['reason'] == 'contract_absent_from_snapshots'
    s = sc.summarize_complete([r])
    assert s['not_priced'] == 1
    assert s['not_priced_reasons'] == {'contract_absent_from_snapshots': 1}


def test_open_pick_is_pending_not_priced():
    r = sc.complete_result(_pick(status='OPEN'), CHAIN)
    assert r['status'] == 'pending' and r['net_pnl'] is None


def test_missing_entry_ask_is_not_priced():
    p = _pick(quote={'status': 'unavailable', 'reason': 'quote_missing'})
    r = sc.complete_result(p, CHAIN)
    assert r['basis'] == sc.NOT_PRICED
    assert r['reason'] == 'entry_ask_not_recorded'


def test_snapshot_bids_normalizes_occ_and_keeps_zero_bid():
    payload = {'date': '2026-09-18', 'contracts': [
        {'symbol': 'O:DEMO260918C00102000', 'quote': {'bid': 0.0, 'ask': 0.05}},
        {'symbol': 'DEMO260918P00100000', 'quote': {'bid': 1.25, 'ask': 1.4}},
        {'symbol': 'DEMO260918C00105000', 'quote': {'ask': 2.0}},
    ]}
    date, bids = sc.snapshot_bids(payload)
    assert date == '2026-09-18'
    assert bids == {'DEMO260918C00102000': 0.0, 'DEMO260918P00100000': 1.25}


def test_order_snapshot_days_friday_first_then_nearest():
    days = [('2026-09-15', {}), ('2026-09-18', {}), ('2026-09-16', {})]
    ordered = sc.order_snapshot_days(days, '2026-09-18')
    assert [d for d, _ in ordered] == ['2026-09-18', '2026-09-16', '2026-09-15']


def test_summarize_splits_measured_estimated_snapshot():
    rows = [sc.complete_result(_pick(), CHAIN),
            sc.complete_result(_pick(
                quote=_q(2.81, 3.75, T0, status='wide_spread'),
                exit_quote=_q(2.95, 5.35, T0 + 60, status='wide_spread')), CHAIN),
            sc.complete_result(_pick(status='LOSS',
                                     exit_quote={'status': 'unavailable'}), CHAIN)]
    s = sc.summarize_complete(rows)
    assert s['counts'] == {sc.MEASURED: 1, sc.ESTIMATED_WIDE: 1, sc.SNAPSHOT: 1}
    assert s['measured_net'] == -26.32 and s['snapshot_net'] == -546.32
    assert s['complete_net'] == round(-26.32 - 81.32 - 546.32, 2)


def test_mirror_matches_strict_scorer():
    cases = [
        _pick(),
        _pick(quote=_q(2.81, 3.75, T0, status='wide_spread')),
        _pick(quote=_q(38.20, 41.10, T0, age=5.092)),
        _pick(quote=_q(0.27, 0.29, T0 + 150),
              exit_quote=_q(0.28, 0.31, T0 + 20), resolution_time=T0 + 15),
        _pick(exit_quote={'status': 'unavailable'}),
        _pick(status='LOSS'),
        _pick(quote=_q(1.0, 1.2, T0, symbol='WRONG260918C00102000')),
        _pick(contract=dict(CONTRACT, multiplier=10)),
    ]
    for p in cases:
        strict = option_result(p)
        net, reason = sc._mirror_strict_result(p, sc.FEE_PER_CONTRACT)
        assert net == strict['net_pnl'], (net, strict)
        assert reason == strict.get('reason'), (reason, strict)
