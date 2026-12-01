"""TraderMatrix Best Setups board via the TM MCP server.

Best Setups is TraderMatrix's convergence board: tickers where several
independent TM scanners (flow, chart, events, insider, smart money, sector,
dark pool, dealer gamma) agree on a direction, published per horizon
('today' and 'swing') as bullish/bearish ranked lists with an
agree/against/net box count and a priced plan per row. There is no REST
endpoint and no per-ticker argument — the boards are fetched whole and the
ticker is looked up locally.

Design (mirrors darkpool.py, which already calls TM MCP from production):
- boards() serves a state-row cache (key 'tradermatrix:best_setups') and
  refetches at most every CACHE_TTL seconds.
- Any fetch/parse failure returns None; callers degrade to no_data.
  This module never raises into its caller.
- Evidence only: an input to the pick checker, never a trigger or a gate.
"""
import json

CACHE_KEY = 'tradermatrix:best_setups'
CACHE_TTL = 15 * 60  # boards are a slow-moving convergence read
HORIZONS = ('today', 'swing')
FETCH_LIMIT = 50  # pull the full published board so lookups rarely miss
TOOL_NAME = 'get_best_setups'


def _parse_board(result):
    """Normalize one tools/call result into the board payload dict.

    MCP tools return content blocks; the payload is a JSON object in a text
    block with 'bullish'/'bearish' row lists. Returns None when the payload
    is not a recognizable board.
    """
    if isinstance(result, dict) and isinstance(result.get('bullish'), list):
        return result
    content = result.get('content') if isinstance(result, dict) else None
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get('type') == 'text':
                try:
                    parsed = json.loads(block.get('text') or '')
                except Exception:  # noqa: BLE001 - unparsable block, keep looking
                    continue
                if isinstance(parsed, dict) and \
                        isinstance(parsed.get('bullish'), list):
                    return parsed
    return None


def _fetch_boards(api_key):
    """Fetch both horizons via MCP. Returns {horizon: payload}; may be
    partial if one horizon fails. Raises only if every horizon failed."""
    from .darkpool import call_tool
    boards = {}
    errors = []
    for horizon in HORIZONS:
        try:
            result = call_tool(api_key, TOOL_NAME,
                               {'horizon': horizon, 'limit': FETCH_LIMIT},
                               timeout=20)
            payload = _parse_board(result)
            if payload is None:
                errors.append('%s: unparsable payload' % horizon)
            else:
                boards[horizon] = payload
        except Exception as e:  # noqa: BLE001 - one horizon must not sink both
            errors.append('%s: %s' % (horizon, type(e).__name__))
    if not boards:
        raise RuntimeError('best setups fetch failed (%s)' % '; '.join(errors))
    return boards


def boards(db, c, cfg, now):
    """Current Best Setups boards: {'fetched_at': ts, 'boards': {...}}.

    Serves the state-row cache inside CACHE_TTL; otherwise refetches and
    rewrites the cache row. Returns None when no boards are available
    (no API key, fetch failure, empty cache) — never raises.
    """
    try:
        cached = db.get(c, CACHE_KEY, {}) or {}
        if cached.get('boards') and \
                now - (cached.get('fetched_at') or 0) < CACHE_TTL:
            return cached
        api_key = getattr(cfg, 'matrix', '') or '' if cfg is not None else ''
        if not api_key:
            return None
        try:
            fresh = _fetch_boards(api_key)
        except Exception:  # noqa: BLE001 - failure degrades to 'unavailable';
            return None  # a stale board is never served silently
        row = {'fetched_at': now, 'boards': fresh}
        try:
            db.put(c, CACHE_KEY, row)
        except Exception:  # noqa: BLE001 - cache write must not sink the read
            pass
        return row
    except Exception:  # noqa: BLE001 - evidence-only degradation
        return None


def find(symbol, boards_map):
    """Look a symbol up on fetched boards.

    boards_map is the {'today': payload, 'swing': payload} mapping.
    Returns {horizon: {'side': 'long'|'short', 'row': row}} for each horizon
    listing the symbol (a symbol appears at most once per horizon — the
    board groups rows strictly by side).
    """
    hits = {}
    for horizon in HORIZONS:
        payload = (boards_map or {}).get(horizon) or {}
        for side_key, side in (('bullish', 'long'), ('bearish', 'short')):
            for row in payload.get(side_key) or []:
                if isinstance(row, dict) and \
                        str(row.get('ticker') or '').upper() == symbol:
                    hits[horizon] = {'side': side, 'row': row}
    return hits
