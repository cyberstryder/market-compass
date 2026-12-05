"""Compact shadow-board batches are packed by length, not pick count.

Regression for the 2026-11-16 / 11-23 / 11-30 boards: the fixed
20-picks-per-message split outgrew Discord's 2,000-character content
limit once the compact lines gained the live-stock and cost segments.
The second batch of each board ran ~2,200-2,350 chars, Discord
rejected it, and exactly those 20 picks' entry alerts never delivered
(they showed as 'undelivered' in the Weeklies stats). Packing by
length keeps every message deliverable with every pick named once.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from compass.native_smoothers import compact_messages
from compass.simple import _compact_names_ticker

CT = ZoneInfo("America/Chicago")
REF = datetime(2026, 11, 30, 9, 30, tzinfo=CT).timestamp()
LIVE_MS = int(datetime(2026, 11, 30, 9, 44, tzinfo=CT).timestamp() * 1000)
LIVE = {'status': 'available', 'price': 900.10, 'trade_at_ms': LIVE_MS,
        'fetched_at_ms': LIVE_MS}

TICKERS = ['AMD', 'CAT', 'QQQ', 'INTC', 'MSTR', 'META', 'TSM', 'NVDA',
           'UNH', 'SMH', 'AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NFLX', 'AVGO',
           'PLTR', 'COIN', 'UBER', 'SMCI', 'JPM', 'GS', 'BAC', 'XOM',
           'CVX', 'COP', 'JNJ', 'PFE', 'WFC', 'HD', 'LOW', 'MCD',
           'NKE', 'SBUX', 'CRM', 'ORCL', 'TSLA', 'SHOP', 'ABNB', 'ARM',
           'PANW', 'CRWD', 'NOW', 'SNOW', 'DDOG', 'NET', 'MRK', 'MA',
           'BKNG', 'ASML', 'AMAT', 'MARA']


def _pick(ticker, i):
    return dict(ticker=ticker, direction='CALL' if i % 2 == 0 else 'PUT',
                entry_price=893.15 + i, target_price=902.09 + i,
                model_entry_time=REF, live_underlying=dict(LIVE),
                entry_spread_pct=4.2, entry_rent_pct_day=31.5,
                cost_key=64.3, friction=i % 5 == 0,
                friction_reason='wide spread + high rent' if i % 5 == 0 else None)


def _board(n=52):
    return [_pick(TICKERS[i], i) for i in range(n)]


def test_every_message_within_discord_limit():
    msgs = compact_messages(_board(), '2026-11-30')
    assert len(msgs) > 2  # 52 full-length lines cannot fit the old 3x20 split
    assert all(len(m) <= 2000 for m in msgs)


def test_every_pick_named_exactly_once_in_order():
    picks = _board()
    msgs = compact_messages(picks, '2026-11-30')
    for p in picks:
        named = [i for i, m in enumerate(msgs)
                 if _compact_names_ticker(m, p['ticker'])]
        assert len(named) == 1, p['ticker']
    # Board order is preserved across the batch sequence.
    positions = []
    for p in picks:
        for i, m in enumerate(msgs):
            if _compact_names_ticker(m, p['ticker']):
                positions.append(i)
    assert positions == sorted(positions)


def test_headers_numbered_and_no_batch_forced_to_twenty():
    msgs = compact_messages(_board(), '2026-11-30')
    for i, m in enumerate(msgs):
        assert m.startswith(
            f"SMOOTHERS — SHADOW BOARD (compact {i + 1}/{len(msgs)}) | "
            "2026-11-30 · scored only · not a buy list\n")
    # The first message fills by characters, so with full-length lines
    # it holds fewer than the old fixed 20 picks.
    first = [p['ticker'] for p in _board()
             if _compact_names_ticker(msgs[0], p['ticker'])]
    assert 0 < len(first) < 20


def test_empty_and_small_boards():
    assert compact_messages([], '2026-11-30') == []
    msgs = compact_messages(_board(3), '2026-11-30')
    assert len(msgs) == 1 and len(msgs[0]) <= 2000
