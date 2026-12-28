"""Capped detailed entry-card selection (Josh, 2026-12-23).

From the board of 2026-12-28, the Monday detailed SCORED ENTRY
cards follow the adopted top-10 rule — the capped walk the board
PDF prints and the top-10 rule shadow scores (sector cap ≤2, skip
contracts over $2,000) — instead of the plain top 10 by board
order. Boards before 2026-12-28 keep the old rule exactly.

These tests pin:
1. The Dec-21 board's real production payloads (board_rank /
   ticker / direction / quote ask, pulled from
   /api/admin/smoothers-board on 2026-12-23) walked under a
   post-gate week give exactly the capped selection the verified
   local implementation (weeklies-pdf capped_top10.py over the
   rule shadow's walk) produces for that board:
   AMD, CAT, QQQ, INTC, MSTR, META, UNH, SNOW, AXP, NOW.
   (The price skip was $1,000 until Josh raised it to $2,000 on
   2026-12-28, before the first gated board; the pre-raise list
   was CAT, QQQ, INTC, MSTR, META, TSM, UNH, SNOW, AXP, NOW.)
2. The same board under its real week (2026-12-21, pre-gate)
   keeps the old top 10 by board order.
3. Walk mechanics: the $20.00 ask boundary, unpriced picks never
   selected, price-skips not consuming sector slots, the sector
   cap (including the 'Unmapped' bucket), and the 10-pick stop.
4. A capped-walk failure RAISES out of detailed_ids — there is
   no silent fallback to the uncapped top 10.
"""
import pytest

from compass import smoothers_board_order as board_order

# (board_rank, ticker, direction, quote ask) — the 2026-12-21
# board's production payloads, in board order.
DEC21 = [
    (1, 'AMD', 'CALL', 13.2), (2, 'CAT', 'CALL', 9.2),
    (3, 'QQQ', 'CALL', 5.61), (4, 'INTC', 'CALL', 1.66),
    (5, 'MSTR', 'CALL', 2.57), (6, 'META', 'CALL', 9.2),
    (7, 'TSM', 'CALL', 6.1), (8, 'NVDA', 'CALL', 3.1),
    (9, 'UNH', 'PUT', 4.35), (10, 'SMH', 'CALL', 9.65),
    (11, 'SNOW', 'CALL', 6.8), (12, 'AXP', 'PUT', 3.2),
    (13, 'NOW', 'PUT', 1.98), (14, 'IWM', 'PUT', 0.92),
    (15, 'COIN', 'PUT', 2.97), (16, 'MU', 'PUT', 16.9),
    (17, 'AAPL', 'CALL', 3.45), (18, 'CRWD', 'CALL', 6.5),
    (19, 'TGT', 'CALL', 2.17), (20, 'GOOGL', 'CALL', 4.2),
    (21, 'NFLX', 'CALL', 0.82), (22, 'MCD', 'PUT', 1.7),
    (23, 'GE', 'PUT', 4.85), (24, 'GS', 'CALL', 10.25),
    (25, 'BAC', 'PUT', 0.29), (26, 'SMCI', 'CALL', 1.43),
    (27, 'UBER', 'CALL', 1.58), (28, 'JPM', 'CALL', 3.1),
    (29, 'ORCL', 'CALL', 2.65), (30, 'MS', 'CALL', 2.79),
    (31, 'NKE', 'PUT', 0.59), (32, 'PANW', 'PUT', 9.0),
    (33, 'MARA', 'CALL', 0.35), (34, 'XOM', 'CALL', 1.59),
    (35, 'WFC', 'CALL', 0.82), (36, 'PFE', 'PUT', 0.33),
    (37, 'BABA', 'CALL', 1.38), (38, 'ABNB', 'CALL', 2.95),
    (39, 'CRM', 'PUT', 2.97), (40, 'XLE', 'CALL', 0.44),
    (41, 'XLK', 'CALL', 2.07), (42, 'ARM', 'CALL', 7.1),
    (43, 'ZS', 'PUT', 6.7), (44, 'MAR', 'CALL', 4.9),
    (45, 'SBUX', 'PUT', 1.04), (46, 'COP', 'CALL', 1.33),
    (47, 'CVX', 'CALL', 1.92), (48, 'ARKK', 'PUT', 1.02),
    (49, 'JNJ', 'PUT', 1.78), (50, 'LOW', 'PUT', 3.0),
    (51, 'BKNG', 'CALL', 2.1), (52, 'MRK', 'PUT', 2.02),
    (53, 'PLTR', 'CALL', 4.0), (54, 'AVGO', 'CALL', 6.85),
    (55, 'SHOP', 'PUT', 3.25), (56, 'ABBV', 'PUT', 2.95),
    (57, 'DDOG', 'CALL', 6.15), (58, 'HD', 'CALL', 4.3),
    (59, 'AMAT', 'CALL', 8.55), (60, 'MA', 'CALL', 6.8),
    (61, 'NET', 'PUT', 10.2), (62, 'ASML', 'CALL', 27.1),
]

CAPPED_DEC21 = ['AMD', 'CAT', 'QQQ', 'INTC', 'MSTR', 'META',
                'UNH', 'SNOW', 'AXP', 'NOW']
OLD_DEC21 = ['AMD', 'CAT', 'QQQ', 'INTC', 'MSTR', 'META', 'TSM',
             'NVDA', 'UNH', 'SMH']


def pick(ticker, ask, rank=None, direction='CALL'):
    p = {'id': ticker, 'ticker': ticker, 'direction': direction,
         'quote': {'ask': ask}}
    if rank is not None:
        p['board_rank'] = rank
    return p


def dec21_picks():
    return [pick(t, ask, rank=r, direction=d)
            for r, t, d, ask in DEC21]


def selected_tickers(picks, week):
    ids = board_order.detailed_ids(picks, week)
    return [p['ticker'] for p in picks if p['id'] in ids]


def test_dec21_board_under_post_gate_week_selects_capped_10():
    assert selected_tickers(dec21_picks(), '2026-12-28') == CAPPED_DEC21


def test_dec21_board_under_its_real_week_keeps_old_top_10():
    assert selected_tickers(dec21_picks(), '2026-12-21') == OLD_DEC21


def test_gate_boundary_weeks():
    picks = dec21_picks()
    assert selected_tickers(picks, '2026-12-27') == OLD_DEC21
    assert selected_tickers(picks, '2027-01-04') == CAPPED_DEC21


def test_price_boundary():
    picks = [pick('CAT', 20.00, rank=1), pick('GE', 20.01, rank=2),
             pick('DE', 19.99, rank=3)]
    assert [p['ticker'] for p in board_order.capped_walk(picks)] == \
        ['CAT', 'DE']


def test_unpriced_never_selected():
    no_quote = {'id': 'X1', 'ticker': 'CAT', 'board_rank': 1}
    none_ask = pick('GE', None, rank=2)
    zero_ask = pick('DE', 0, rank=3)
    no_ask_key = {'id': 'X4', 'ticker': 'RTX', 'board_rank': 4,
                  'quote': {}}
    good = pick('JPM', 3.0, rank=5)
    picks = [no_quote, none_ask, zero_ask, no_ask_key, good]
    assert [p['ticker'] for p in board_order.capped_walk(picks)] == \
        ['JPM']


def test_price_skip_does_not_consume_sector_slot():
    # ASML is price-skipped ($2,710); both later cheap semis fit.
    picks = [pick('ASML', 27.1, rank=1), pick('INTC', 1.66, rank=2),
             pick('TSM', 6.1, rank=3), pick('NVDA', 3.1, rank=4),
             pick('CAT', 9.2, rank=5)]
    assert [p['ticker'] for p in board_order.capped_walk(picks)] == \
        ['INTC', 'TSM', 'CAT']


def test_sector_cap_and_unmapped_bucket():
    picks = [pick('ZZZA', 1.0, rank=1), pick('ZZZB', 1.0, rank=2),
             pick('ZZZC', 1.0, rank=3), pick('CAT', 1.0, rank=4)]
    # ZZZ* are all 'Unmapped': the third is cap-skipped.
    assert [p['ticker'] for p in board_order.capped_walk(picks)] == \
        ['ZZZA', 'ZZZB', 'CAT']


def test_walk_stops_at_10():
    picks = [pick(t, 1.0, rank=i + 1) for i, t in enumerate(
        ['CAT', 'QQQ', 'INTC', 'MSTR', 'META', 'UNH', 'SNOW',
         'AXP', 'NOW', 'XOM', 'CVX', 'COP'])]
    got = board_order.capped_walk(picks)
    assert len(got) == 10
    assert got[-1]['ticker'] == 'XOM'


def test_capped_failure_raises_no_fallback(monkeypatch):
    def boom(ticker):
        raise RuntimeError('sector map broken')
    monkeypatch.setattr(board_order, 'sector_of', boom)
    with pytest.raises(RuntimeError):
        board_order.detailed_ids(dec21_picks(), '2026-12-28')
    # The pre-gate path never consults the sector map.
    assert selected_tickers(dec21_picks(), '2026-12-21') == OLD_DEC21


def test_sector_map_matches_board_flags_source():
    # The engine copy must not drift from the PDF/scorer map on the
    # names the Dec-21 board carries.
    for _, ticker, _, _ in DEC21:
        assert board_order.sector_of(ticker) != board_order.UNMAPPED, \
            ticker
    assert board_order.sector_of('SMH') == 'Semiconductors'
    assert board_order.sector_of('QQQ') == 'Index ETF'
    assert board_order.sector_of('NOPE') == 'Unmapped'
