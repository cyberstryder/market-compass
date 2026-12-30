# 2026-12-19: /health must be in-process liveness with NO database
# dependency. It used to run SELECT 1 through the shared pool
# (pool 10+10, pool_timeout 10s); the collector's writer lanes hold
# every pooled connection for tens of seconds while Postgres stalls
# (checkpoint write phases, lock-timeout retries), so the health
# checkout timed out and Railway reported a live collector as
# "Deployment unresponsive" (33 emails; two deployments stopped at
# the health gate on 2026-12-18). These tests pin the independence:
# with the store made to fail on ANY transaction, /health still
# answers 200 with the same body shape Railway and callers expect.
import pytest
from fastapi.testclient import TestClient
from compass.config import Config
from compass.store import Store
from compass.app import create_app
from compass.option_stream import OptionBuffer


@pytest.fixture
def cfg(tmp_path):
    return Config(db="sqlite:///"+str(tmp_path/"web.db"), local=True, role="collector",
        password="health-fixture-password",
        stocks=("SPY",), futures=(), alpaca_key="", alpaca_secret="", massive="",
        databento="", matrix="", discord="")


def test_health_answers_while_database_is_down(cfg, monkeypatch):
    app = create_app(cfg)
    with TestClient(app) as client:
        def no_tx(self):
            raise RuntimeError("pool exhausted: checkout timed out")
        monkeypatch.setattr(Store, "tx", no_tx)
        try:
            response = client.get("/health")
        finally:
            monkeypatch.undo()
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["service"] == "market-compass"
        assert body["role"] == "collector"
        assert "revision" in body and "cron_token" in body


def test_health_never_enters_a_transaction(cfg, monkeypatch):
    app = create_app(cfg)
    with TestClient(app) as client:
        entered = []
        real_tx = Store.tx

        def counting_tx(self):
            # Count only transactions entered from inside the /health
            # handler itself. The TestClient lifespan also runs app
            # background workers in-process, and a worker entering a
            # transaction while the patch is installed was counted too —
            # that race failed this test in CI on 2026-12-28
            # (assert [1] == []) even though /health never touched the
            # DB. Scoping the count to stacks that pass through the
            # health endpoint keeps the assertion exactly about /health:
            # if the handler (or anything it calls) enters a
            # transaction, its frame is on the stack and the call counts.
            import inspect
            for frame in inspect.stack():
                if frame.function == "health" and frame.filename.endswith("app.py"):
                    entered.append(1)
                    break
            return real_tx(self)
        monkeypatch.setattr(Store, "tx", counting_tx)
        try:
            for _ in range(3):
                assert client.get("/health").status_code == 200
        finally:
            monkeypatch.undo()
        assert entered == []


def test_health_hits_are_counted(cfg):
    # 2026-12-20: every /health hit lands on the in-process probe counter
    # the per-minute summary line reports — the visibility whose absence
    # made the 2026-12-20 09:30 CT "unresponsive" email undiagnosable.
    app = create_app(cfg)
    with TestClient(app) as client:
        for _ in range(3):
            assert client.get("/health").status_code == 200
        probe = app.state.health_probe
        assert probe["total"] == 3
        assert probe["window_hits"] == 3
        assert probe["window_max_ms"] >= 0
        assert probe["boot"] > 0


def test_health_probe_summary_line_reports_and_resets_window(cfg):
    app = create_app(cfg)
    with TestClient(app) as client:
        for _ in range(2):
            assert client.get("/health").status_code == 200
        line = app.state.health_probe_line()
        assert "last_minute=2" in line
        assert "total=2" in line
        assert "max_ms=" in line
        assert "boot_age_s=" in line
        assert "role=collector" in line
        # The window resets on emission; the cumulative total does not.
        line2 = app.state.health_probe_line()
        assert "last_minute=0" in line2
        assert "total=2" in line2


def test_option_buffer_default_capacity_is_bounded_and_drops_counted():
    # The persistence-side companion bound: the option sample queue the
    # Alpaca writer drains is finite at its production default, and
    # overflow is a counted drop, never a raise into the stream.
    buf = OptionBuffer()
    assert 0 < buf.capacity < 100000
    symbol = "O:SPY260918C00600000"
    base = 1789486200
    for i in range(buf.capacity + 5):
        buf.offer(dict(ev="T", sym=symbol, t=(base + i) * 1000, p=1, s=1),
                  {symbol}, base + i, i)
    assert len(buf.trades) == buf.capacity
    assert buf.dropped_trades == 5
