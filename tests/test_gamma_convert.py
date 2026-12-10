"""Futures gamma derivation from cash-index GEX (gamma_convert).

TraderMatrix publishes no futures GEX (NQ/MNQ/MES error; its "ES"
matrix is an unrelated ~$70 equity), so gamma_levels:NQ/ES and
gamma_flip:NQ/ES are derived from the SPX/NDX matrices by shifting every
level by the live futures-minus-index basis. These tests pin the shift
math and the provider write path (fresh-bar gate, basis sanity gate,
converted labeling).
"""
import pytest

from compass.gamma_convert import convert_flip, convert_levels
from compass.store import Store


def test_convert_flip_shifts_and_relabels():
    flip = {"status": "ok", "flip": 26100.0, "spot": 26197.52,
            "distance_pct": 0.374, "regime": "above_flip",
            "method": "cumulative signed vendor GEX"}
    out = convert_flip(flip, basis=52.48, futures_spot=26250.0)
    assert out["flip"] == pytest.approx(26152.48)
    assert out["spot"] == 26250.0
    assert out["regime"] == "above_flip"
    assert out["distance_pct"] == pytest.approx(
        round((26250.0 - 26152.48) / 26152.48 * 100, 3))
    assert "Converted from the cash-index matrix" in out["method"]
    # The index-space original is untouched.
    assert flip["flip"] == 26100.0


def test_convert_flip_none_passes_through():
    out = convert_flip({"status": "no-crossing", "flip": None},
                       basis=52.48, futures_spot=26250.0)
    assert out["flip"] is None
    assert out["status"] == "no-crossing"


def test_convert_levels_shifts_walls_and_recomputes():
    levels = {"status": "ok",
              "levels": {"call_wall": 26500.0, "put_wall": 25800.0,
                         "neutral_gamma": 26100.0, "concentration": 26200.0,
                         "call_wall_gex": 10.0, "put_wall_gex": -9.0,
                         "concentration_gex": 12.0, "concentration_weight": 0.9},
              "spot": 26197.52, "regime": "above_flip",
              "position": "between_walls", "method": "Spot-relative walls"}
    out = convert_levels(levels, basis=52.48, futures_spot=26250.0)
    lv = out["levels"]
    assert lv["call_wall"] == pytest.approx(26552.48)
    assert lv["put_wall"] == pytest.approx(25852.48)
    assert lv["neutral_gamma"] == pytest.approx(26152.48)
    assert lv["concentration"] == pytest.approx(26252.48)
    # GEX magnitudes are not prices and must not shift.
    assert lv["call_wall_gex"] == 10.0
    assert out["spot"] == 26250.0
    assert out["regime"] == "above_flip"
    assert out["position"] == "between_walls"
    assert levels["levels"]["call_wall"] == 26500.0


def _provider(db):
    from compass.providers import Collectors
    provider = Collectors.__new__(Collectors)
    provider.db = db
    return provider


def _seed_mnq_bars(db, last_ts, close):
    with db.tx() as c:
        db.put(c, 'bar_window:MNQZ6@4242',
               [[last_ts - 60, close - 1, close + 1, close - 2, close, 10],
                [last_ts, close, close + 1, close - 1, close, 12]])


def _derive(db, received):
    provider = _provider(db)
    result = {"spot": 26197.52, "source_ts": received - 30}
    flip = {"status": "ok", "flip": 26100.0, "spot": 26197.52,
            "regime": "above_flip", "method": "flip method"}
    levels = {"status": "ok",
              "levels": {"call_wall": 26500.0, "put_wall": 25800.0,
                         "neutral_gamma": 26100.0, "concentration": 26200.0},
              "spot": 26197.52, "regime": "above_flip",
              "position": "between_walls", "method": "levels method"}
    with db.tx() as c:
        provider._store_futures_gamma(c, 'NDX', result, flip, levels, received)
        return (db.get(c, 'gamma_flip:NQ', {}), db.get(c, 'gamma_levels:NQ', {}))


def test_store_futures_gamma_writes_converted_rows(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'conv.db'))
    db.initialize()
    try:
        received = 1_796_947_200.0
        _seed_mnq_bars(db, received - 120, 26250.0)  # basis = +52.48
        flip_row, levels_row = _derive(db, received)
        assert flip_row["symbol"] == "NQ"
        assert flip_row["flip"] == pytest.approx(26152.48)
        assert flip_row["converted_from"] == "NDX"
        assert flip_row["basis"] == pytest.approx(52.48)
        assert flip_row["futures_alias"] == "MNQ.c.0"
        lv = levels_row["levels"]
        assert lv["call_wall"] == pytest.approx(26552.48)
        assert lv["put_wall"] == pytest.approx(25852.48)
        assert levels_row["converted_from"] == "NDX"
    finally:
        db.engine.dispose()


def test_store_futures_gamma_refuses_stale_bar(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'conv2.db'))
    db.initialize()
    try:
        received = 1_796_947_200.0
        _seed_mnq_bars(db, received - 7200, 26250.0)  # 2h old bar
        flip_row, levels_row = _derive(db, received)
        assert flip_row == {}
        assert levels_row == {}
    finally:
        db.engine.dispose()


def test_store_futures_gamma_refuses_absurd_basis(tmp_path):
    db = Store('sqlite:///' + str(tmp_path / 'conv3.db'))
    db.initialize()
    try:
        received = 1_796_947_200.0
        # A 6,900-scale close under the MNQ alias = wrong instrument.
        _seed_mnq_bars(db, received - 60, 6900.0)
        flip_row, levels_row = _derive(db, received)
        assert flip_row == {}
        assert levels_row == {}
    finally:
        db.engine.dispose()
