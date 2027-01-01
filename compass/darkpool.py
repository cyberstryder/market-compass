"""Dark pool flow via TraderMatrix MCP server.

The REST API families don't expose dark pool prints, but the MCP server
(POST /api/v1/mcp, same X-API-Key) lists dark-pool flow among its tools.
This module discovers the tool at runtime via tools/list, then calls it.

Vendor contract change (found 2026-12-10, capture audit C6): the MCP
dark-pool tool (get_dark_pool) no longer serves a per-print tape. It now
requires a 'symbol' argument and returns AGGREGATES ONLY for that symbol
over a rolling window of ET calendar days (printCount, totalNotional,
netNotional, accumulation/distribution notionals, largestPrint) — and it
fails OPEN: on a data-store error it returns 'failed': true with an empty
summary, which must never be read as "no prints". The old tape call
(arguments {}) now returns an isError result; the pre-fix call path did
not check isError, parsed nothing, and wrote a fake status 'ok' with
zero prints on every scan, so the archive silently landed zero rows.

Design (aggregate era, 2026-12-10):
- scan() runs on its own throttle and polls the tool per symbol for a
  rotating batch of the watch universe (WINDOW_DAYS=1: the current ET
  calendar day — the per-name, per-session accumulation series the
  archive exists to build), storing darkpool:latest in the DB.
- Every DISTINCT aggregate snapshot is archived append-only as a
  'darkpool_print' event (archive_prints), deduped on the snapshot's
  summary values: an unchanged window writes nothing, a building
  session leaves a time series, and the last poll of the day carries
  the full session aggregate.
- Flow Pulse reads the stored data for confirmation (no blocking on tick).
- Evidence only: confirmation is context on pulses, never a standalone trigger.

MCP is JSON-RPC 2.0 over POST. A bare tools/call is accepted (no initialize
handshake), one POST per call.
"""
import time

from .market import day as _et_day
from .store import identity

MCP_URL = "https://api.tradermatrix.pro/api/v1/mcp"
VERSION = "darkpool-v2"
SCAN_THROTTLE = 300  # 5 minutes; dark pool prints are not high-frequency
CONFIRM_WINDOW = 86400  # 24h lookback for confirmation
MIN_NOTIONAL = 500000  # $500k+ block to count as institutional
WINDOW_DAYS = 1  # per-session aggregate window (ET calendar days)
BATCH = 6  # symbols polled per scan; the cursor rotates the universe
FALLBACK_UNIVERSE = ("SPY", "QQQ", "IWM")


def _rpc(method, params=None, rpc_id=1):
    body = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
    if params is not None:
        body["params"] = params
    return body


def _headers(api_key):
    return {"X-API-Key": api_key, "Content-Type": "application/json",
            "Accept": "application/json"}


def discover_tools(api_key, timeout=15):
    """Call tools/list, return the raw tool list. Raises on transport error."""
    import httpx
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(MCP_URL, headers=_headers(api_key),
                           json=_rpc("tools/list"))
    resp.raise_for_status()
    data = resp.json()
    if data.get("error"):
        raise RuntimeError("MCP tools/list error: %s" % (data["error"],))
    return (data.get("result") or {}).get("tools") or []


def find_darkpool_tool(tools):
    """Pick the dark-pool flow tool from a tools/list result. None if absent."""
    candidates = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "")
        desc = str(t.get("description") or "")
        blob = (name + " " + desc).lower()
        if "dark" in blob and ("pool" in blob or "print" in blob or "flow" in blob):
            candidates.append(t)
    if not candidates:
        return None
    # Prefer a name with both 'dark' and 'pool'.
    for t in candidates:
        if "dark" in t.get("name", "").lower() and "pool" in t.get("name", "").lower():
            return t
    return candidates[0]


def call_tool(api_key, tool_name, arguments=None, timeout=30):
    """Call one MCP tool via tools/call. Returns the result payload.

    Raises on a tool-level error result (result.isError) as well as on a
    JSON-RPC error: the pre-2026-12-10 version checked only the envelope,
    so a validation error from the tool (e.g. a now-required argument)
    was silently parsed as an empty result — the swallow that wrote a
    fake 'ok' with zero prints on every dark-pool scan.
    """
    import httpx
    params = {"name": tool_name, "arguments": arguments or {}}
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(MCP_URL, headers=_headers(api_key),
                           json=_rpc("tools/call", params))
    resp.raise_for_status()
    data = resp.json()
    if data.get("error"):
        raise RuntimeError("MCP tools/call error: %s" % (data["error"],))
    result = data.get("result")
    if isinstance(result, dict) and result.get("isError"):
        text = ""
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                text = str(block.get("text") or "")
                break
        raise RuntimeError("MCP tool %s error: %s"
                           % (tool_name, text[:300] or "isError"))
    return result


def _extract_aggregate(result):
    """Parse a get_dark_pool result into its aggregate payload dict.

    Returns {'ticker', 'window_days', 'summary', 'total_prints',
    'truncated', 'failed'} or None when the result carries no aggregate
    (unparsable content, or a legacy tape-shaped payload).
    """
    if not isinstance(result, dict):
        return None
    content = result.get("content")
    if not isinstance(content, list):
        return None
    import json as _json
    for block in content:
        if not (isinstance(block, dict) and block.get("type") == "text"):
            continue
        try:
            parsed = _json.loads(block.get("text") or "")
        except Exception:
            continue
        if isinstance(parsed, dict) and isinstance(parsed.get("summary"), dict):
            summary = parsed["summary"]
            return {
                "ticker": str(parsed.get("ticker") or "").upper(),
                "window_days": parsed.get("windowDays"),
                "summary": {
                    "print_count": summary.get("printCount"),
                    "total_notional": summary.get("totalNotional"),
                    "net_notional": summary.get("netNotional"),
                    "accumulation_notional": summary.get("accumulationNotional"),
                    "distribution_notional": summary.get("distributionNotional"),
                    "largest_print": summary.get("largestPrint"),
                },
                "total_prints": parsed.get("totalPrints"),
                "truncated": bool(parsed.get("truncated")),
                "failed": bool(parsed.get("failed")),
            }
    return None


def _normalize_snapshot(agg, now):
    """Normalize one aggregate payload into an archive snapshot dict."""
    s = agg["summary"]
    def num(v):
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None
    return {
        "symbol": agg["ticker"],
        "aggregate": True,
        "day": _et_day(now),
        "window_days": agg.get("window_days") or WINDOW_DAYS,
        "print_count": int(num(s.get("print_count")) or 0),
        "total_notional": num(s.get("total_notional")),
        "net_notional": num(s.get("net_notional")),
        "accumulation_notional": num(s.get("accumulation_notional")),
        "distribution_notional": num(s.get("distribution_notional")),
        "largest_print": num(s.get("largest_print")),
        "truncated": bool(agg.get("truncated")),
        "ts": now,
    }


def _extract_prints(result):
    """Normalize a tools/call result into a list of print dicts.

    MCP tools return content blocks; be liberal in what we accept.
    """
    if result is None:
        return []
    # Direct list
    if isinstance(result, list):
        items = result
    elif isinstance(result, dict):
        # MCP content envelope
        content = result.get("content")
        if isinstance(content, list):
            items = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    import json as _json
                    try:
                        parsed = _json.loads(block.get("text") or "")
                        if isinstance(parsed, list):
                            items.extend(parsed)
                        elif isinstance(parsed, dict):
                            # Maybe {"prints": [...]} or {"data": [...]}
                            for key in ("prints", "data", "results", "trades"):
                                if isinstance(parsed.get(key), list):
                                    items.extend(parsed[key])
                                    break
                            else:
                                items.append(parsed)
                    except Exception:
                        continue
        else:
            items = []
            for key in ("prints", "data", "results", "trades"):
                if isinstance(result.get(key), list):
                    items = result[key]
                    break
    else:
        items = []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append(it)
    return out


def _normalize_print(raw):
    """Best-effort normalization of one dark pool print."""
    def num(*keys):
        for k in keys:
            v = raw.get(k)
            try:
                if v is not None:
                    return float(v)
            except (TypeError, ValueError):
                continue
        return None
    symbol = str(raw.get("symbol") or raw.get("ticker") or "").upper()
    # Direction: explicit field, else infer from price vs vwap/prev close if present.
    direction = str(raw.get("direction") or raw.get("side") or "").lower()
    if direction not in ("bullish", "bearish", "buy", "sell", "b", "s"):
        direction = None
    elif direction in ("buy", "b"):
        direction = "bullish"
    elif direction in ("sell", "s"):
        direction = "bearish"
    return {
        "symbol": symbol,
        "direction": direction,
        "notional": num("notional", "dollar_volume", "value", "premium", "size_usd"),
        "shares": num("shares", "volume", "size"),
        "price": num("price", "execution_price"),
        "ts": num("ts", "timestamp", "time", "executed_at"),
        "raw": {k: v for k, v in raw.items()
                if k not in ("symbol", "ticker", "direction", "side")},
    }


def _print_key(p):
    """Stable dedup key for one archived item. A print (legacy tape era)
    or an aggregate snapshot (current era) is a fact: the MCP tool
    re-serves the same window on every scan, so the same content must
    land in the archive exactly once."""
    if p.get("aggregate"):
        return identity('darkpool_print', p.get("symbol"), p.get("day"),
                        p.get("window_days"), p.get("print_count"),
                        p.get("total_notional"), p.get("net_notional"),
                        p.get("largest_print"))
    if p.get("ts") is not None:
        return identity('darkpool_print', p.get("symbol"), p.get("ts"),
                        p.get("price"), p.get("shares"), p.get("notional"))
    return identity('darkpool_print', p.get("symbol"), p.get("price"),
                    p.get("shares"), p.get("notional"), p.get("direction"),
                    p.get("raw") or {})


def archive_prints(db, c, prints, now, tool_name=None):
    """Append-only events archive for dark pool data (2026-12-06).

    Until now prints lived only in the darkpool:latest state row,
    overwritten every scan — past prints were gone within minutes, which
    left dark-pool accumulation techniques untestable. Each distinct
    item lands once as a 'darkpool_print' event (kind registered in
    archive_prune.EVENT_POLICY and copy_archive.RETENTION, so the R2
    copy pump keeps the second copy like chain_eod/chain_open). In the
    aggregate era (2026-12-10) the items are per-symbol window
    snapshots, deduped on their summary values (see _print_key).

    Returns the number of NEW items archived, or None on failure.
    Never raises: the appends run inside a savepoint so even a database
    error cannot poison the scan's own transaction — capture is
    best-effort beside the live state row, never a failure mode for it.
    """
    try:
        new = 0
        with c.begin_nested():
            for p in prints or []:
                symbol = p.get("symbol")
                if not symbol:
                    continue
                payload = dict(p)
                payload['tool'] = tool_name
                payload['scan_at'] = now
                ts = p.get("ts")
                if db.append(c, 'darkpool_print', 'darkpool', symbol,
                             ts if ts is not None else now, payload,
                             key=_print_key(p)):
                    new += 1
        return new
    except Exception:
        return None


def _discover(db, c, api_key):
    """Discover (or rediscover) the dark-pool tool. Returns its name, or
    None after recording a no_tool latest row."""
    tools = discover_tools(api_key)
    tool = find_darkpool_tool(tools)
    if tool is None:
        db.put(c, 'darkpool:latest',
               {'at': time.time(), 'status': 'no_tool',
                'reason': 'no dark-pool tool in MCP tools/list',
                'tool_count': len(tools)})
        return None
    tool_name = tool.get("name")
    db.put(c, 'darkpool:tool_name', tool_name)
    db.put(c, 'darkpool:tool_schema', tool.get("inputSchema") or {})
    return tool_name


def _poll_symbol(api_key, tool_name, symbol):
    """One aggregate poll. Returns the aggregate dict (see
    _extract_aggregate). Raises on transport or tool errors."""
    result = call_tool(api_key, tool_name,
                       {"symbol": symbol, "days": WINDOW_DAYS})
    agg = _extract_aggregate(result)
    if agg is None:
        raise RuntimeError("MCP tool %s returned no aggregate for %s"
                           % (tool_name, symbol))
    if not agg["ticker"]:
        agg["ticker"] = symbol
    return agg


def scan(db, c, cfg, now):
    """Throttled pass: poll dark-pool aggregates for a rotating batch of
    the watch universe, store latest, archive distinct snapshots."""
    if not getattr(cfg, 'darkpool', True):
        return {'ran': False, 'reason': 'disabled'}
    api_key = getattr(cfg, 'matrix', '') or ''
    if not api_key:
        return {'ran': False, 'reason': 'no_api_key'}
    if now - db.get(c, 'darkpool:scanned_at', 0) < SCAN_THROTTLE:
        return {'ran': False, 'reason': 'throttled'}
    db.put(c, 'darkpool:scanned_at', now)
    try:
        tool_name = db.get(c, 'darkpool:tool_name', '')
        if not tool_name:
            tool_name = _discover(db, c, api_key)
            if tool_name is None:
                return {'ran': True, 'status': 'no_tool'}
        universe = [str(s).upper()
                    for s in (getattr(cfg, 'watch_symbols', None) or ())]
        if not universe:
            universe = list(FALLBACK_UNIVERSE)
        cursor = int(db.get(c, 'darkpool:cursor', 0) or 0) % len(universe)
        batch = [universe[(cursor + i) % len(universe)]
                 for i in range(min(BATCH, len(universe)))]
        db.put(c, 'darkpool:cursor', (cursor + len(batch)) % len(universe))
        snapshots, failed, errors = [], [], {}
        rediscovered = False
        for symbol in batch:
            try:
                agg = _poll_symbol(api_key, tool_name, symbol)
            except RuntimeError as e:
                # A cached tool name can go stale when the vendor
                # renames tools: clear it, rediscover once, retry.
                if rediscovered:
                    errors[symbol] = type(e).__name__
                    continue
                rediscovered = True
                db.put(c, 'darkpool:tool_name', '')
                tool_name = _discover(db, c, api_key)
                if tool_name is None:
                    return {'ran': True, 'status': 'no_tool'}
                try:
                    agg = _poll_symbol(api_key, tool_name, symbol)
                except Exception as e2:
                    errors[symbol] = type(e2).__name__
                    continue
            except Exception as e:
                errors[symbol] = type(e).__name__
                continue
            if agg["failed"]:
                # The tool fails OPEN: an empty summary on a vendor
                # data-store error. Never archive it, never let it
                # overwrite the symbol's last good snapshot.
                failed.append(symbol)
                continue
            snapshots.append(_normalize_snapshot(agg, now))
        previous = db.get(c, 'darkpool:latest', {}) or {}
        merged = dict(previous.get('aggregates') or {})
        for snap in snapshots:
            merged[snap["symbol"]] = snap
        if snapshots:
            status = 'ok'
        elif failed and not errors:
            status = 'unavailable'
        elif previous.get('status') == 'ok':
            status = 'ok'  # keep last good state; errors ride along below
        else:
            status = 'error'
        print_count = sum(int(s.get('print_count') or 0)
                          for s in merged.values())
        db.put(c, 'darkpool:latest',
               {'at': now, 'status': status, 'tool': tool_name,
                'print_count': print_count,
                'symbols': sorted(merged),
                'aggregates': merged,
                'prints': [],
                'failed_symbols': failed,
                'errors': errors})
        if status == 'ok':
            db.health('darkpool', 'available',
                      '%d symbols, %d prints (aggregate) via %s'
                      % (len(merged), print_count, tool_name), poll_ts=now)
        elif status == 'unavailable':
            db.health('darkpool', 'unavailable',
                      'vendor dark-pool read failed (fail-open empty) via %s'
                      % tool_name, poll_ts=now)
        else:
            db.health('darkpool', 'error',
                      'MCP dark pool polls failed: %s' % (errors,),
                      poll_ts=now)
        # Append-only archive of distinct snapshots (the state row above
        # keeps only the latest per symbol). Zero-print snapshots are a
        # dark window, not a fact: they write nothing. Failure-isolated:
        # archive_prints never raises, and the extra guard keeps even a
        # surprise there from failing the scan.
        try:
            archived = archive_prints(
                db, c, [s for s in snapshots if s["print_count"] > 0],
                now, tool_name)
        except Exception:
            archived = None
        return {'ran': True, 'tool': tool_name, 'polled': len(snapshots),
                'failed': failed, 'errors': errors, 'archived': archived}
    except Exception as e:
        db.health('darkpool', 'error', 'MCP dark pool fetch failed: %s' % type(e).__name__,
                  poll_ts=now)
        return {'ran': True, 'status': 'error', 'error': type(e).__name__}


def confirmation_for(symbol, direction, db, c, now):
    """Check stored dark pool data for same-direction institutional activity.

    Aggregate era: the symbol's latest window snapshot confirms when its
    total notional clears MIN_NOTIONAL and its net notional leans the
    pulse's way (accumulation for bullish, distribution for bearish —
    a lean, per the vendor, never proof of intent). Legacy tape-era
    latest rows (a 'prints' list) are still read so a pre-fix state row
    degrades gracefully.

    Returns {'confirmed': bool, 'notional': float, 'print_count': int, 'asof': ts}.
    Evidence only: a confirming input to Flow Pulse, never a trigger alone.
    """
    symbol = str(symbol or "").upper()
    latest = db.get(c, 'darkpool:latest', {}) or {}
    if latest.get('status') != 'ok':
        return {'confirmed': False, 'reason': latest.get('status') or 'no_data',
                'asof': latest.get('at')}
    aggregates = latest.get('aggregates') or {}
    if symbol in aggregates:
        agg = aggregates[symbol] or {}
        asof = agg.get('ts')
        if asof is None or now - asof > CONFIRM_WINDOW:
            return {'confirmed': False, 'reason': 'stale', 'asof': asof}
        total = agg.get('total_notional') or 0
        net = agg.get('net_notional') or 0
        if total < MIN_NOTIONAL or net == 0:
            return {'confirmed': False, 'reason': 'below_min_notional',
                    'notional': round(total, 2), 'net_notional': round(net, 2),
                    'print_count': agg.get('print_count') or 0, 'asof': asof}
        confirmed = (net > 0) == (direction == 'bullish')
        return {'confirmed': confirmed,
                'strong': bool(confirmed and abs(net) >= 0.5 * total),
                'notional': round(total, 2),
                'net_notional': round(net, 2),
                'print_count': agg.get('print_count') or 0,
                'asof': asof}
    if aggregates:
        return {'confirmed': False, 'reason': 'no_data', 'asof': latest.get('at')}
    prints = latest.get('prints') or []
    matched = [p for p in prints
               if p.get('symbol') == symbol
               and (p.get('ts') or 0) >= now - CONFIRM_WINDOW
               and (p.get('notional') or 0) >= MIN_NOTIONAL
               and (p.get('direction') in (None, direction))]
    # Direction-agnostic prints count as weak confirmation; same-direction is strong.
    strong = [p for p in matched if p.get('direction') == direction]
    notional = sum(p.get('notional') or 0 for p in matched)
    return {'confirmed': bool(matched),
            'strong': bool(strong),
            'notional': round(notional, 2),
            'print_count': len(matched),
            'asof': latest.get('at')}


def display(db, c, now):
    """Recent dark pool state for the dashboard panel."""
    latest = db.get(c, 'darkpool:latest', {})
    aggregates = latest.get('aggregates') or {}
    ranked = sorted(aggregates.values(),
                    key=lambda s: -(s.get('total_notional') or 0))
    return {'asof': now, 'version': VERSION,
            'status': latest.get('status', 'waiting'),
            'tool': latest.get('tool'),
            'print_count': latest.get('print_count', 0),
            'symbols': latest.get('symbols', []),
            'prints': (latest.get('prints') or [])[:50],
            'aggregates': ranked[:50],
            'last_scan': latest.get('at'),
            'note': ('Evidence only. Confirmation input for Flow Pulse. '
                     'Per-symbol aggregates (vendor no longer serves a '
                     'per-print tape).')}
