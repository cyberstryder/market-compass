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
- Every distinct board state is also archived as an append-only
  'tm_best_setups' event (archive_boards, 2026-12-07): the cache row
  alone would lose each board within 15 minutes, leaving the vendor
  board impossible to score forward. Capture is failure-isolated and
  never changes what boards() returns.
- refresh() is the engine-side driver (engine._refresh_best_setups_if_due
  mirrors _refresh_tmgex_if_due): boards() otherwise fetches only when
  a pick check runs, so without a periodic driver the archive — and
  the trend-day watcher's cache — would sit empty on quiet days.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .store import identity

CACHE_KEY = 'tradermatrix:best_setups'
CACHE_TTL = 15 * 60  # boards are a slow-moving convergence read
HORIZONS = ('today', 'swing')
FETCH_LIMIT = 50  # pull the full published board so lookups rarely miss
TOOL_NAME = 'get_best_setups'
ARCHIVE_KIND = 'tm_best_setups'
CT = ZoneInfo('America/Chicago')
# Capture window for the engine driver (CT, Mon-Fri): mirrors the tm_gex
# SPX window — covers the premarket board publication through the close.
CAPTURE_WINDOW = (3 * 60, 16 * 60 + 45)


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


def _board_key(horizon, payload):
    """Stable dedup key for one horizon's board state. The board is
    re-served on every refresh, so a state must land in the archive
    exactly once: the key covers the full row content (rank/ticker/
    side/boxes/plan incl. each row's pricedAt), so an unchanged board
    hashes identically and a repriced or re-ranked board is a new
    state."""
    return identity(ARCHIVE_KIND, horizon,
                    payload.get('bullish') or [],
                    payload.get('bearish') or [])


def archive_boards(db, c, boards_map, now):
    """Append-only events archive for Best Setups board states
    (2026-12-07).

    Until now the board lived only in the tradermatrix:best_setups
    state row, overwritten every refresh — past boards were gone
    within 15 minutes, which left TraderMatrix's board impossible to
    score forward. Each distinct board state per horizon now lands
    once as a 'tm_best_setups' event (kind registered in
    archive_prune.EVENT_POLICY and copy_archive.RETENTION, so the R2
    copy pump keeps the second copy like chain_eod/darkpool_print).

    Returns the number of NEW board states archived, or None on
    failure. Never raises: the appends run inside a savepoint so even
    a database error cannot poison the caller's transaction — capture
    is best-effort beside the live cache row, never a failure mode
    for it.
    """
    try:
        new = 0
        with c.begin_nested():
            for horizon in HORIZONS:
                payload = (boards_map or {}).get(horizon)
                if not isinstance(payload, dict):
                    continue
                event = {'horizon': horizon, 'fetched_at': now,
                         'bullish': payload.get('bullish') or [],
                         'bearish': payload.get('bearish') or []}
                if db.append(c, ARCHIVE_KIND, 'tradermatrix', horizon,
                             now, event, key=_board_key(horizon, payload)):
                    new += 1
        return new
    except Exception:  # noqa: BLE001 - capture is best-effort
        return None


def capture_open(now):
    """True when `now` is inside the engine driver's capture window
    (Mon-Fri, CAPTURE_WINDOW minutes CT) — mirrors tm_gex.capture_open."""
    dt = datetime.fromtimestamp(now, CT)
    if dt.weekday() >= 5:
        return False
    minutes = dt.hour * 60 + dt.minute
    return CAPTURE_WINDOW[0] <= minutes <= CAPTURE_WINDOW[1]


def refresh(db, cfg, now):
    """Engine-driver entry point (mirrors tm_gex.refresh): run one
    boards() pass in its own transaction so a fresh board — and its
    archive event — lands on the driver's cadence, not only when a
    pick check happens to run. Outside the capture window this is a
    no-op. Never raises into the engine."""
    if not capture_open(now):
        return None
    try:
        with db.tx() as c:
            return boards(db, c, cfg, now)
    except Exception:  # noqa: BLE001 - driver degradation
        return None


def boards(db, c, cfg, now):
    """Current Best Setups boards: {'fetched_at': ts, 'boards': {...}}.

    Serves the state-row cache inside CACHE_TTL; otherwise refetches,
    rewrites the cache row and archives the new board states. Returns
    None when no boards are available (no API key, fetch failure,
    empty cache) — never raises.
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
        # Append-only archive of the new board states (the cache row
        # above keeps only the latest). Failure-isolated: archive_boards
        # never raises, and the extra guard keeps even a surprise there
        # from failing the read.
        try:
            archive_boards(db, c, fresh, now)
        except Exception:  # noqa: BLE001 - capture must not sink the read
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
