"""Watcher-facing board order by touch-exit record (2026-11-28).

Josh's decision: the Monday shadow board, its detailed SCORED ENTRY
cards, and its compact batches are ordered by each name's cumulative
touch-exit record (sell at the target touch, real OPRA cbbo-1m bids)
instead of cheapest-to-trade. These tests pin:

1. The bundled seed is the six-board record from the 2026-11-27
   repricing study (files/weeklies-per-stock-pl-2026-11-27.csv).
2. presentation_order: recorded names by net descending, unrecorded
   names after them in incoming (cost) order, ties keep cost order,
   an empty record reproduces cost order exactly.
3. Record resolution precedence (fresher state row > bundled seed >
   empty) and the failure rule: any read problem falls back to cost
   order, never raises.
4. Rendering: boards carrying board_rank render in touch-record order
   with touch segments; legacy payloads (no board_rank) render byte-
   identically to the cost-order format.
5. End to end through schedule(): card selection follows board order,
   payloads are stamped, and a newer state-row record wins over the
   bundled seed.
"""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import select

from test_projects import db  # noqa: F401  (shared Store fixture)
from compass import smoothers_board_order as board_order
from compass import smoothers_cost, smoothers_messages as messages
from compass.native_outbox import outbox as native_outbox
from compass.native_smoothers import VERSION, weekly, schedule
from compass.smoothers_handoff import sessions

WEEK = '2026-09-14'
CAL = sessions(WEEK)
ENTRY = CAL[0]['open'] + 3600


def _quote(bid, ask, theta=-0.10, status='available'):
    mid = (bid + ask) / 2
    return dict(status=status, bid=bid, ask=ask, midpoint=mid,
                spread_pct=(ask - bid) / mid * 100,
                greeks={'theta': theta}, quote_at_ms=int(ENTRY * 1000))


def _pick(ticker, quote, **over):
    p = dict(id=ticker, week=WEEK, ticker=ticker, direction='CALL',
             status='OPEN', entry_price=100.0, target_price=102.0,
             model_entry_time=ENTRY,
             contract={'symbol': 'DEMO260918C00102000', 'multiplier': 100,
                       'strike': 102, 'expiration': '2026-09-18',
                       'type': 'CALL'},
             quote=quote, entry_premium=(quote or {}).get('midpoint'),
             est_return_pct=25.0, quality_tier='WATCH', quality_score=10.0)
    p.update(over)
    return p


def _cost_board():
    rows = [_pick('AAA', _quote(1.98, 2.00, theta=-0.08)),   # cheapest
            _pick('BBB', _quote(1.80, 2.00, theta=-0.24)),
            _pick('CCC', _quote(1.40, 2.00, theta=-0.30)),   # dearest
            _pick('DDD', None)]                              # quote missing
    return smoothers_cost.annotate(rows)


# ------------------------------------------------------------- seed

def test_bundled_seed_is_the_six_board_touch_record():
    seed = board_order.load_seed()
    assert seed is not None
    assert seed['as_of'] == '2026-11-27'
    records = seed['records']
    assert len(records) == 67
    # Spot-checked against files/weeklies-per-stock-pl-2026-11-27.csv.
    assert records['AMD'] == {'net': 3433.4, 'scored': 5}
    assert records['CAT'] == {'net': 3012.08, 'scored': 6}
    assert records['ASML'] == {'net': -5197.92, 'scored': 6}
    assert records['WFC'] == {'net': 15.4, 'scored': 5}


# ------------------------------------------------- presentation order

def test_presentation_order_recorded_first_by_net_desc():
    rows = _cost_board()
    record = {'CCC': {'net': 900.0, 'scored': 6},
              'AAA': {'net': -50.0, 'scored': 6}}
    out = board_order.presentation_order(rows, record)
    # CCC (worst cost, best record) leads; AAA is recorded so it still
    # sits above the unrecorded BBB/DDD, which keep cost order.
    assert [p['ticker'] for p in out] == ['CCC', 'AAA', 'BBB', 'DDD']
    assert [p['board_rank'] for p in out] == [1, 2, 3, 4]
    assert out[0]['touch_record_net'] == 900.0
    assert out[0]['touch_record_scored'] == 6
    assert out[2]['touch_record_net'] is None
    assert out[2]['touch_record_scored'] is None
    # The cost annotation itself is untouched.
    assert out[0]['cost_rank'] == 3 and out[1]['cost_rank'] == 1


def test_presentation_order_ties_keep_cost_order():
    rows = _cost_board()
    record = {'CCC': {'net': 100.0, 'scored': 6},
              'BBB': {'net': 100.0, 'scored': 6}}
    out = board_order.presentation_order(rows, record)
    assert [p['ticker'] for p in out] == ['BBB', 'CCC', 'AAA', 'DDD']


def test_presentation_order_empty_record_is_cost_order():
    rows = _cost_board()
    out = board_order.presentation_order(rows, {})
    assert [p['ticker'] for p in out] == ['AAA', 'BBB', 'CCC', 'DDD']
    assert [p['board_rank'] for p in out] == [1, 2, 3, 4]
    assert all(p['touch_record_net'] is None for p in out)


def test_is_detailed_fallback_chain():
    assert board_order.is_detailed({'board_rank': 10}) is True
    assert board_order.is_detailed({'board_rank': 11}) is False
    # board_rank wins over cost_rank when both are present.
    assert board_order.is_detailed({'board_rank': 11, 'cost_rank': 1}) is False
    assert board_order.is_detailed({'board_rank': 1, 'cost_rank': 40}) is True
    assert board_order.is_detailed({'cost_rank': 3}) is True
    assert board_order.is_detailed({'cost_rank': 30}) is False
    assert board_order.is_detailed({'is_featured': True}) is True
    assert board_order.is_detailed({}) is False


# -------------------------------------------------- record resolution

class _FakeDB:
    def __init__(self, state=None, raise_get=False):
        self.state = state
        self.raise_get = raise_get
        self.puts = {}

    def get(self, c, key, default=None):
        if self.raise_get:
            raise RuntimeError('db down')
        return self.state if self.state is not None else default

    def put(self, c, key, value):
        self.puts[key] = value
        self.state = value


def test_resolve_seeds_state_on_first_read():
    fake = _FakeDB()
    records = board_order.resolve_record(fake, None, VERSION)
    assert records['AMD']['net'] == 3433.4
    written = fake.puts[VERSION + ':touch_record']
    assert written['as_of'] == '2026-11-27'
    assert written['records']['CAT']['net'] == 3012.08


def test_resolve_newer_state_row_wins():
    fake = _FakeDB(state={'as_of': '2026-12-05',
                          'records': {'ZZZ': {'net': 12.5, 'scored': 3}}})
    records = board_order.resolve_record(fake, None, VERSION)
    assert records == {'ZZZ': {'net': 12.5, 'scored': 3}}
    assert fake.puts == {}  # a live row is never overwritten


def test_resolve_stale_state_row_loses_to_seed():
    fake = _FakeDB(state={'as_of': '2026-11-01',
                          'records': {'ZZZ': {'net': 12.5, 'scored': 3}}})
    records = board_order.resolve_record(fake, None, VERSION)
    assert records['AMD']['net'] == 3433.4
    assert 'ZZZ' not in records


def test_resolve_malformed_state_and_db_errors_fall_back_to_seed():
    fake = _FakeDB(state={'records': 'not-a-dict'})
    assert board_order.resolve_record(fake, None, VERSION)['AMD']['net'] == 3433.4
    fake = _FakeDB(raise_get=True)
    assert board_order.resolve_record(fake, None, VERSION)['AMD']['net'] == 3433.4


def test_resolve_no_seed_no_state_is_empty_record(monkeypatch):
    monkeypatch.setattr(board_order, 'load_seed', lambda: None)
    assert board_order.resolve_record(_FakeDB(), None, VERSION) == {}


# ------------------------------------------------------------- messages

def test_roster_presentation_order_and_touch_segments():
    rows = _cost_board()
    record = {'CCC': {'net': 900.0, 'scored': 6},
              'AAA': {'net': -50.0, 'scored': 6}}
    rows = board_order.presentation_order(rows, record)
    text = '\n'.join(p['content'] for p in messages.roster(rows, WEEK, ENTRY))
    assert 'ordered by touch-exit record' in text
    assert 'TOP — touch-exit record' in text
    assert text.index('**CCC ') < text.index('**AAA ') < text.index('**BBB ') < text.index('**DDD ')
    assert 'Touch record $900.00 · 6 scored' in text
    assert 'No touch record' in text  # BBB / DDD rows say so


def test_roster_legacy_payloads_render_cost_format_unchanged():
    text = '\n'.join(p['content'] for p in messages.roster(_cost_board(), WEEK, ENTRY))
    assert 'Horizon: Wednesday close · ranked by executable cost' in text
    assert 'TOP — cheapest to trade' in text
    assert 'Touch record' not in text


def test_entry_card_leads_with_board_position_when_present():
    rows = _cost_board()
    rows = board_order.presentation_order(
        rows, {'CCC': {'net': 900.0, 'scored': 6}})
    by_ticker = {p['ticker']: p for p in rows}
    embed = messages.entry(by_ticker['CCC'])['embeds'][0]
    fields = {f['name']: f['value'] for f in embed['fields']}
    assert fields['Board Cost'].startswith(
        'Board #1 · Touch record $900.00 · 6 scored · Cost #3 · Spread')
    assert 'touch-exit record' in fields['Ranking']
    assert 'touch-exit record, not a quality ranking' in embed['description']


def test_entry_card_legacy_payload_unchanged():
    rows = _cost_board()
    embed = messages.entry(rows[0])['embeds'][0]
    fields = {f['name']: f['value'] for f in embed['fields']}
    assert fields['Board Cost'].startswith('Cost #1 · Spread')
    assert 'Cheapest to trade first' in fields['Ranking']


# ------------------------------------------------------- Weeklies PDF

def _load_pdf_generator():
    """The Monday PDF generator lives in the goal workspace, not the
    repo; load it by path where it exists (local runs) and skip where
    it does not (CI) or where reportlab is unavailable."""
    path = (Path.home() / 'workspace' / 'goals'
            / 'market-compass-trading-improvements' / 'hidden_files'
            / 'weeklies-pdf' / 'generate_weeklies_pdf.py')
    if not path.exists():
        pytest.skip('Weeklies PDF generator not present in this environment')
    try:
        import reportlab  # noqa: F401
    except ImportError:
        pytest.skip('reportlab not available in this environment')
    spec = importlib.util.spec_from_file_location('weeklies_pdf_gen', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pdf_generator_text_follows_ordering_basis():
    gen = _load_pdf_generator()
    touch = [{'board_rank': 1, 't': 'AMD'}, {'board_rank': 2, 't': 'CAT'}]
    assert gen.subtitle_text(touch).startswith('Ordered by touch-exit record')
    assert 'cheapest' not in gen.subtitle_text(touch)
    assert gen.top_rows_sentence(touch) == 'The top 10 of that order are rows 1\u201310.'
    assert gen.ranking_label(touch).startswith('Ordered by each name')
    # Rows sort by board_rank when present.
    assert gen.rank_key({'board_rank': 2}) < gen.rank_key({'board_rank': 10})
    assert gen.rank_key({'board_rank': 10}) < gen.rank_key({'cost_rank': 1})
    legacy = [{'cost_rank': 1, 't': 'AMD'}]
    assert gen.subtitle_text(legacy) == (
        'Ranked by executable cost, cheapest first \u00b7 '
        'Scored only \u2014 not a buy list')
    assert gen.top_rows_sentence(legacy) == 'The 10 cheapest picks are rows 1\u201310.'
    assert gen.ranking_label(legacy).startswith('Ranked by the board')


# ------------------------------------------------- schedule end to end

FIRST = {'date': '2026-09-14',
         'open': datetime(2026, 9, 14, 13, 30, tzinfo=timezone.utc).timestamp(),
         'close': datetime(2026, 9, 14, 20, 0, tzinfo=timezone.utc).timestamp()}
NOW = FIRST['open'] + 3900
TICKERS = [f'T{i:02d}' for i in range(1, 13)]


def _hourly_fixture():
    dates = pd.bdate_range('2026-07-01', '2026-09-14', tz='America/New_York')
    idx = pd.DatetimeIndex([d + pd.Timedelta(hours=9, minutes=30) for d in dates]).tz_convert('UTC')
    values = [100 + i * .2 + (i % 3) * .1 for i in range(len(idx))]
    return pd.DataFrame(dict(open=values, high=[v + .5 for v in values],
                             low=[v - .5 for v in values], close=values,
                             volume=100, parts=2), index=idx)


def _fake_quote(ticker):
    # Cost rises with the ticker number: T01 cheapest, T12 dearest.
    i = int(ticker[1:])
    bid = 2.00 - 0.02 * i
    return _quote(bid, 2.00, theta=-0.10)


class _Provider:
    def calendar(self, monday):
        return [FIRST, dict(date='2026-09-18', open=FIRST['open'] + 4 * 86400,
                            close=FIRST['close'] + 4 * 86400)]

    def hourly(self, symbol, asof):
        return _hourly_fixture()

    def daily(self, symbol, asof):
        return pd.DataFrame()

    def contract(self, ticker, *args):
        return {'symbol': ticker + '261218C00100000', 'multiplier': 100,
                'strike': 100.0, 'expiration': '2026-09-18', 'type': 'CALL'}

    def quote(self, contract):
        return _fake_quote(contract['symbol'][:3])

    def stock_snapshots(self, tickers):
        return {}

    def quotes(self, contracts):
        return {ct['symbol']: _fake_quote(ct['symbol'][:3]) for ct in contracts}


def test_schedule_selects_cards_by_board_order(db):
    configs = [dict(ticker=t, s1=2, s2=2, s3=2, pm=.01, enabled=True,
                    backtest_wr=.7) for t in TICKERS]
    with db.tx() as c:
        db.put(c, VERSION + ':config',
               dict(configs=configs, alltime=[], revision='v1', received_at=NOW))
        # A state-row record fresher than the bundled seed wins whole:
        # T12 (dearest) holds the best record, T11 a negative one; the
        # other ten names are unrecorded under this row.
        db.put(c, VERSION + ':touch_record',
               {'as_of': '2026-11-28',
                'records': {'T12': {'net': 5000.0, 'scored': 6},
                            'T11': {'net': -9000.0, 'scored': 6}}})
    for _ in range(16):
        schedule(db, _Provider(), NOW)
    with db.tx() as c:
        state = db.get(c, VERSION + ':week:' + WEEK)
        assert state['state'] == 'complete'
        rows = list(c.execute(select(weekly.c.payload)
                              .where(weekly.c.week == WEEK)).scalars())
        keys = list(c.execute(select(native_outbox.c.event_key)).scalars())
    by_ticker = {p['ticker']: p for p in rows}
    # Board order: recorded first by net (T12, then T11 despite its
    # negative record), then the unrecorded names in cost order.
    assert by_ticker['T12']['board_rank'] == 1
    assert by_ticker['T12']['touch_record_net'] == 5000.0
    assert by_ticker['T11']['board_rank'] == 2
    assert by_ticker['T01']['board_rank'] == 3
    assert by_ticker['T10']['board_rank'] == 12
    # Cost annotation is still the cost annotation.
    assert by_ticker['T01']['cost_rank'] == 1
    assert by_ticker['T12']['cost_rank'] == 12
    detailed = {by_ticker[t]['id'] + ':entry' for t in
                ['T12', 'T11'] + [f'T{i:02d}' for i in range(1, 9)]}
    assert detailed <= set(keys)
    assert by_ticker['T09']['id'] + ':entry' not in keys
    assert by_ticker['T10']['id'] + ':entry' not in keys
    # The fresher state row was not overwritten by the seed.
    with db.tx() as c:
        assert db.get(c, VERSION + ':touch_record')['as_of'] == '2026-11-28'
