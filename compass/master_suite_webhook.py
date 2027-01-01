"""TradingView Master Suite webhook receiver (Josh, 2027-01-01).

Josh's TradingView Master Suite indicator already calls alert() on
its own trade triggers (Master_Suite.txt, trade block):

  entry: "<ticker> BUY|SELL signal, close <px>, stop near <px>"
  exit:  "<ticker> EXIT LONG|SHORT STOP|TARGET|TIME|FLAT @ <px> (<res>)"

both alert.freq_once_per_bar_close. TradingView POSTs those messages
to POST /api/webhooks/tradingview/master-suite on the dashboard.
TradingView webhooks cannot set custom headers, so the shared secret
rides in the query string (?key=<token>, cfg.tv_master_suite_webhook_key)
and is constant-time compared here; the route is listed as an
integration route in the app guard because it enforces this scoped
credential itself. A missing/wrong key records NOTHING.

On a valid post the alert is recorded as an event (kind
tv_master_suite_alert) and, only when MASTER_SUITE_DISCORD_WEBHOOK_URL
is set on this service, posted to that dedicated Discord channel as a
card carrying the script's message verbatim. Unset webhook = log-only.
There is deliberately NO fallback to the shared or any other channel
webhook: a Master Suite card must never land in a channel Josh did
not choose for it. Alerting only — nothing here trades, and no
position state is kept.
"""
import hmac
import json
import logging
import re
import time

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

log = logging.getLogger(__name__)

PATH = "/api/webhooks/tradingview/master-suite"
KIND = "tv_master_suite_alert"
WEBHOOK_RE = r"https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_.-]+"

_ENTRY_RE = re.compile(
    r"^(?P<ticker>\S+)\s+(?P<side>BUY|SELL)\s+signal\b", re.IGNORECASE)
_EXIT_RE = re.compile(
    r"^(?P<ticker>\S+)\s+EXIT\s+(?P<side>LONG|SHORT)\s+"
    r"(?P<reason>STOP|TARGET|TIME|FLAT)\b", re.IGNORECASE)


def parse_message(message):
    """Best-effort ticker/side/action out of the suite's alert text.

    Unparseable text is still a valid alert: it is recorded verbatim
    with null fields rather than rejected.
    """
    parsed = {"ticker": None, "side": None, "action": None, "reason": None}
    m = _EXIT_RE.match(message or "")
    if m:
        parsed.update(ticker=m.group("ticker"), side=m.group("side").upper(),
                      action="exit", reason=m.group("reason").upper())
        return parsed
    m = _ENTRY_RE.match(message or "")
    if m:
        parsed.update(ticker=m.group("ticker"), side=m.group("side").upper(),
                      action="entry")
    return parsed


def extract_message(raw, content_type=""):
    """The alert text out of a TradingView webhook body, or None.

    TV sends the alert() message as a text/plain body. Be liberal:
    also accept a JSON object carrying the text in a message/content/
    text field. Empty or undecodable bodies, and JSON without a text
    field, are malformed (None -> the handler answers 400).
    """
    if not raw:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    text = text.strip()
    if not text:
        return None
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict):
            for field in ("message", "content", "text"):
                value = data.get(field)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            return None
    return text


def card_title(parsed):
    if parsed.get("action") == "entry" and parsed.get("ticker"):
        return "%s %s — Master Suite" % (parsed["ticker"], parsed["side"])
    if parsed.get("action") == "exit" and parsed.get("ticker"):
        return "%s EXIT %s — Master Suite" % (parsed["ticker"], parsed["side"])
    return "Master Suite alert"


def format_card(message, parsed):
    """Discord webhook body: a clean card whose description is the
    script's own message, verbatim — no fields invented on top of it."""
    return {"embeds": [{"title": card_title(parsed)[:256],
                        "description": message[:1900]}],
            "username": "Market Compass",
            "allowed_mentions": {"parse": []}}


async def post_discord(url, body):
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, params={"wait": "true"}, json=body)
    return resp.status_code


async def deliver(cfg, message, parsed):
    """POST the card to the dedicated Master Suite channel.

    Returns a short status string for the event record. Never raises
    and never touches any other webhook: unset var = log-only.
    """
    url = getattr(cfg, "master_suite_discord_webhook", "") or ""
    if not url:
        return "skipped_unset"
    if not re.fullmatch(WEBHOOK_RE, url):
        return "skipped_invalid_url"
    try:
        status = await post_discord(url, format_card(message, parsed))
    except Exception as exc:  # delivery must never fail the webhook
        log.warning("master suite discord post failed: %s", exc)
        return "error:%s" % type(exc).__name__
    return "posted" if 200 <= status < 300 else "error:http_%d" % status


def install(app, db, cfg):
    @app.post(PATH)
    async def master_suite_webhook(request: Request, key: str = ""):
        expected = getattr(cfg, "tv_master_suite_webhook_key", "") or ""
        if not expected or not key or not hmac.compare_digest(
                key.encode(), expected.encode()):
            return JSONResponse({"ok": False, "error": "Forbidden"},
                                status_code=403)
        message = extract_message(await request.body(),
                                  request.headers.get("content-type", ""))
        if message is None:
            return JSONResponse(
                {"ok": False, "error": "Empty or malformed body"},
                status_code=400)
        parsed = parse_message(message)
        now = time.time()
        discord = await deliver(cfg, message, parsed)
        payload = {"message": message, "received_at": now,
                   "ticker": parsed["ticker"], "side": parsed["side"],
                   "action": parsed["action"], "reason": parsed["reason"],
                   "discord": discord}
        with db.tx() as c:
            db.append(c, KIND, "tradingview",
                      parsed["ticker"] or "UNKNOWN", now, payload)
        return {"ok": True, "recorded": True, "discord": discord}

    return master_suite_webhook
