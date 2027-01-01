"""TradingView Master Suite webhook receiver (2027-01-01).

TradingView POSTs the suite's own alert() messages to
POST /api/webhooks/tradingview/master-suite?key=<token> on the
dashboard. The key is the only credential (TV cannot set headers):
a missing/wrong key must record NOTHING. A valid post records one
tv_master_suite_alert event and, only when MASTER_SUITE_DISCORD_WEBHOOK_URL
is set, posts the verbatim message to that dedicated channel —
unset means log-only, and there is no fallback to any other webhook.
"""
import pytest
from fastapi.testclient import TestClient

import compass.master_suite_webhook as msw
from compass.app import create_app
from compass.config import Config

KEY = "test-webhook-key-0123456789abcdef"
ENTRY = "SPX BUY signal, close 6000.00, stop near 5985.00"
EXIT = "NDX EXIT SHORT TIME @ 21050.25 (+31.50)"
DISCORD_URL = "https://discord.com/api/webhooks/123456789/abcdef"


def make_app(tmp_path, **overrides):
    params = {"tv_master_suite_webhook_key": KEY,
              "master_suite_discord_webhook": ""}
    params.update(overrides)
    cfg = Config(local=True, role="web",
                 db="sqlite:///" + str(tmp_path / "tv.db"),
                 password="test-password-long-enough",
                 secret="test-secret-long-enough",
                 stocks=("SPY",), futures=(),
                 **params)
    return create_app(cfg)


def recorded(app):
    with app.state.db.tx() as c:
        return app.state.db.recent(c, msw.KIND)


def test_missing_and_wrong_key_record_nothing(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as web:
        assert web.post(msw.PATH, content=ENTRY).status_code == 403
        assert web.post(msw.PATH + "?key=wrong-key",
                        content=ENTRY).status_code == 403
        assert web.post(msw.PATH + "?key=",
                        content=ENTRY).status_code == 403
        assert recorded(app) == []


def test_unconfigured_key_refuses_everything(tmp_path):
    app = make_app(tmp_path, tv_master_suite_webhook_key="")
    with TestClient(app) as web:
        assert web.post(msw.PATH + "?key=" + KEY,
                        content=ENTRY).status_code == 403
        assert recorded(app) == []


def test_valid_text_post_records_event_and_is_log_only(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as web:
        resp = web.post(msw.PATH + "?key=" + KEY, content=ENTRY,
                        headers={"Content-Type": "text/plain"})
        rows = recorded(app)
    assert resp.status_code == 200
    assert resp.json()["discord"] == "skipped_unset"
    assert len(rows) == 1
    assert rows[0]["symbol"] == "SPX"
    payload = rows[0]["payload"]
    assert payload["message"] == ENTRY
    assert payload["ticker"] == "SPX"
    assert payload["side"] == "BUY"
    assert payload["action"] == "entry"
    assert payload["discord"] == "skipped_unset"
    assert payload["received_at"] > 0


def test_exit_message_parsed(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as web:
        resp = web.post(msw.PATH + "?key=" + KEY, content=EXIT)
        rows = recorded(app)
    assert resp.status_code == 200
    assert len(rows) == 1
    assert rows[0]["payload"]["ticker"] == "NDX"
    assert rows[0]["payload"]["side"] == "SHORT"
    assert rows[0]["payload"]["action"] == "exit"
    assert rows[0]["payload"]["reason"] == "TIME"


def test_empty_and_malformed_bodies_are_400(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as web:
        assert web.post(msw.PATH + "?key=" + KEY,
                        content="").status_code == 400
        assert web.post(msw.PATH + "?key=" + KEY,
                        content="   ").status_code == 400
        assert web.post(msw.PATH + "?key=" + KEY,
                        content=b"\xff\xfe\x00bad").status_code == 400
        assert web.post(msw.PATH + "?key=" + KEY,
                        json={"unrelated": 1}).status_code == 400
        assert recorded(app) == []


def test_json_body_with_message_field_accepted(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as web:
        resp = web.post(msw.PATH + "?key=" + KEY,
                        json={"message": ENTRY})
        rows = recorded(app)
    assert resp.status_code == 200
    assert len(rows) == 1
    assert rows[0]["payload"]["message"] == ENTRY


def test_unparseable_message_still_recorded_verbatim(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as web:
        resp = web.post(msw.PATH + "?key=" + KEY,
                        content="some other TV alert text")
        rows = recorded(app)
    assert resp.status_code == 200
    assert len(rows) == 1
    assert rows[0]["payload"]["message"] == "some other TV alert text"
    assert rows[0]["payload"]["ticker"] is None
    assert rows[0]["symbol"] == "UNKNOWN"


def test_discord_not_attempted_when_webhook_unset(tmp_path, monkeypatch):
    async def forbidden(url, body):
        raise AssertionError("Discord must not be attempted when unset")
    monkeypatch.setattr(msw, "post_discord", forbidden)
    app = make_app(tmp_path)
    with TestClient(app) as web:
        assert web.post(msw.PATH + "?key=" + KEY,
                        content=ENTRY).status_code == 200
        assert recorded(app)[0]["payload"]["discord"] == "skipped_unset"


def test_discord_post_fires_with_verbatim_message_when_set(
        tmp_path, monkeypatch):
    calls = []

    async def recorder(url, body):
        calls.append((url, body))
        return 204
    monkeypatch.setattr(msw, "post_discord", recorder)
    app = make_app(tmp_path, master_suite_discord_webhook=DISCORD_URL)
    with TestClient(app) as web:
        resp = web.post(msw.PATH + "?key=" + KEY, content=ENTRY)
        rows = recorded(app)
    assert resp.status_code == 200
    assert resp.json()["discord"] == "posted"
    assert len(calls) == 1
    url, body = calls[0]
    assert url == DISCORD_URL
    embed = body["embeds"][0]
    assert embed["description"] == ENTRY
    assert "SPX" in embed["title"] and "BUY" in embed["title"]
    assert body["allowed_mentions"] == {"parse": []}
    assert rows[0]["payload"]["discord"] == "posted"


def test_discord_failure_still_records_and_returns_200(
        tmp_path, monkeypatch):
    async def boom(url, body):
        raise RuntimeError("network down")
    monkeypatch.setattr(msw, "post_discord", boom)
    app = make_app(tmp_path, master_suite_discord_webhook=DISCORD_URL)
    with TestClient(app) as web:
        resp = web.post(msw.PATH + "?key=" + KEY, content=ENTRY)
        rows = recorded(app)
    assert resp.status_code == 200
    assert len(rows) == 1
    assert rows[0]["payload"]["discord"] == "error:RuntimeError"


def test_parse_message_shapes():
    p = msw.parse_message(ENTRY)
    assert (p["ticker"], p["side"], p["action"]) == ("SPX", "BUY", "entry")
    p = msw.parse_message(EXIT)
    assert (p["ticker"], p["side"], p["action"], p["reason"]) == \
        ("NDX", "SHORT", "exit", "TIME")
    p = msw.parse_message("SPX SELL signal, close 5990.00")
    assert (p["ticker"], p["side"], p["action"]) == ("SPX", "SELL", "entry")
    p = msw.parse_message("unrelated")
    assert p["ticker"] is None and p["action"] is None
