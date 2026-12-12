"""Prune events rows ONLY where the COPY archive holds a verified R2 copy.

This is the prune half of compass.copy_archive, written separately from the
legacy compass.archive_prune (which gates on the retired archive system's
schedule frontier and must never be pointed at copy-archive data).

Gate design (Josh's rule, 2026-10-19: verify R2 has the data, THEN prune):
- A (kind, week) is prunable only when copy_archive's progress record exists
  with rows > 0 and a sha256.
- Verification happens HERE, at prune time, not at upload time: the R2 object
  is downloaded again and its sha256 recomputed; it must equal the progress
  record before a single row is deleted.
- The live row count for the week must equal the archived row count exactly.
  A mismatch means rows were written after archiving (late/backfilled data);
  the week is REFUSED and reported, never silently destroyed.
- Deletion is batched and resumable; per-week prune state lives in
  copy-archive:prune:<kind>:<week> so an interrupted run never re-verifies
  mid-delete or double-counts.
- The completion recount (deleted == expected, certifying remaining == 0
  before a week may flip to 'done') is chunked and banked the same way:
  a count timeout stalls the week visibly (action='recount_pending')
  but can never wedge it silently behind a fieldless error.
- Both exact counts tile the (kind, symbol, ts) index: for each
  symbol the kind has ever written, the week's rows are counted in
  one-hour tiles by index-range COUNTs (_count_tile), so every
  statement's visited set is the tile it counts — never the table,
  never another week's rows, never a dead band. Two earlier counters
  died on exactly that distinction. The ts-slice count (retired
  2026-12-11) put the ts bound behind the symbol column, so the
  planner could only use the kind prefix and every slice visited the
  kind's whole live population (quote/2026-W48: its first one-hour
  slice timed out on every attempt from November 2026 on). The
  primary-key walk that replaced it (SELECT id, kind, ts WHERE
  id > cursor ORDER BY id LIMIT n) bounded its work by the rows it
  RETURNED but not by the dead entries it had to CROSS: the prune's
  own completed weeks leave deleted-not-yet-vacuumed bands in the id
  space (~300M rows deleted to date), and a probe starting below a
  band heap-checks every dead entry in it before it can return a
  single live row — a crossing that completes pays the cost once
  (the scan marks the index items dead), but a crossing canceled at
  the 30s statement timeout banks nothing, so every retry died at
  the same banked cursor (quote/2026-W48 again, 2026-12-11: five
  attempts, the failing probe pinned at id 1061286005; daily/
  2026-W24 died the same way at 1058186135). The tile count's
  statements cannot cross anything: their index range IS the
  counted population. The summed count is over exactly the predicate
  the slice count used (kind + ts in [ws, we) across every symbol —
  symbol is NOT NULL in the schema, so the per-symbol tiles
  partition the kind's rows), and the gate loses no strictness.
  Progress is banked per tile (verify_symbol / verify_tile /
  verify_total on the verify side, recount_symbol / recount_tile /
  recount_total on the recount side), so a failed tile still banks
  a verify_error refusal and burns an attempt exactly as before,
  but the tiles already counted are not thrown away — the refusal
  and the re-kick both carry the banked fields, so the next attempt
  resumes where the failed one stopped. A symbol that appears
  mid-count, or a row backfilled into an already-counted tile, is
  the completion recount's problem, exactly as in-flight writes
  into already-counted slices were for the slice count (the recount
  re-enumerates symbols from the live table). Banked progress is
  dropped if the archive record's row count changed since it was
  banked (a re-archive invalidates it); progress banked by retired
  counters (ts-slice fields, then id-walk fields) is ignored — the
  field names differ — so a pre-fix refusal simply recounts from
  the first tile under the new scheme.
"""
import hashlib
import logging
import os
import threading
import time
from datetime import datetime, timezone

from sqlalchemy import delete, func, select

from . import copy_archive as ca
from .store import events

_DIAG = logging.getLogger('uvicorn.error')

PRUNE_PREFIX = 'copy-archive:prune:'
DAY = 86400
# Verification (streaming ~2 GB R2 hash + exact count over tens of
# millions of rows) can outlast any HTTP connection — the first live W38
# attempts died at the connection timeout twice, restarting from zero
# each time because 'verified' saved only at the very end (2026-10-19).
# prune_next therefore runs verification on a daemon thread: it waits
# inline up to PRUNE_VERIFY_INLINE_SECONDS (small weeks behave exactly
# as before), then returns action='verifying' while the thread banks
# the outcome in prune state. The chunk lock keeps concurrent calls
# from double-verifying or double-deleting; contenders get 'busy'.
_CHUNK_LOCK = threading.Lock()
_VERIFY_THREADS = {}
_VERIFY_INLINE_SECONDS = float(
    os.environ.get('PRUNE_VERIFY_INLINE_SECONDS', '120'))
# The id-band binary search (_id_band) gets the same treatment for the
# same reason (2026-10-28): on the production table — 45M rows deleted
# out of the middle of the id space — it did not return within 270s,
# wedging every prune call behind the chunk lock before a single row
# was deleted (PRUNE-DIAG trace: 'band start' with no 'band done').
# The band is an optimization, never a gate: it is computed on a daemon
# thread under a short inline budget; on timeout the week is marked
# band_failed and the delete walk proceeds as a banked full pass.
_BAND_THREADS = {}
_BAND_RESULTS = {}
_BAND_INLINE_SECONDS = float(
    os.environ.get('PRUNE_BAND_INLINE_SECONDS', '25'))
# Deletion walks the primary key in probed ranges and deletes by
# explicit id list (see _prune_next_locked). _DELETE_SUB_BATCH caps one
# delete statement; _DELETE_PROBE caps one id-range probe.
_DELETE_SUB_BATCH = int(os.environ.get('PRUNE_DELETE_SUB_BATCH', '5000'))
_DELETE_PROBE = int(os.environ.get('PRUNE_DELETE_PROBE', '50000'))
_DELETE_CALL_SECONDS = float(
    os.environ.get('PRUNE_DELETE_CALL_SECONDS', '40'))
# Kinds the copy-archive pump deliberately does not walk (see run_copy_chunk).
# They can never become prunable (no progress records), which coverage shows.
PUMP_SKIPPED_KINDS = ('chain_archive', 'matrix_raw', 'vendor_flow', 'flow',
                      'alert_delivery')


def _kinds():
    return list(ca.RETENTION.keys()) + list(ca.AUDIT_KINDS)


def _week_start(period_str):
    """Timestamp of the Monday 00:00 UTC starting an ISO week label."""
    year, week = period_str.split('-W')
    dt = datetime.fromisocalendar(int(year), int(week), 1)
    return dt.replace(tzinfo=timezone.utc).timestamp()


def _all_copy_state(db):
    with db.tx() as c:
        return db.prefix(c, 'copy-archive:')


def _progress_records(state):
    """{(kind, period): record} for real archive progress entries only."""
    out = {}
    for key, rec in state.items():
        if not isinstance(rec, dict):
            continue
        parts = key.split(':')
        if len(parts) != 3:  # copy-archive:<kind>:<period>
            continue
        out[(parts[1], parts[2])] = rec
    return out


def _prune_states(state):
    out = {}
    for key, rec in state.items():
        if key.startswith(PRUNE_PREFIX) and isinstance(rec, dict):
            parts = key[len(PRUNE_PREFIX):].split(':')
            if len(parts) == 2:
                out[(parts[0], parts[1])] = rec
    return out


def _set_prune_state(db, kind, period_str, value):
    with db.tx() as c:
        db.put(c, f"{PRUNE_PREFIX}{kind}:{period_str}", value)


# Round-robin selection state: the (kind, period) the previous
# prune_next call served, so the next call serves the candidate after
# it (see _prune_next_locked). The key is deliberately NOT under
# PRUNE_PREFIX and does not parse as a progress record (two
# colon-separated parts, not three), so prune_status / coverage /
# verify_sample never see it.
_ROTATION_KEY = 'copy-archive:prune-rotation'


def _rotation_last(state):
    rec = state.get(_ROTATION_KEY)
    if isinstance(rec, dict):
        kind, pstr = rec.get('kind'), rec.get('period')
        if kind and pstr:
            return (kind, pstr)
    return None


def _set_rotation(db, kind, pstr):
    with db.tx() as c:
        db.put(c, _ROTATION_KEY,
               {'kind': kind, 'period': pstr, 'at': time.time()})


_HASH_CHUNK = 64 * 1024 * 1024  # 64 MiB ranged reads


def _hash_object(client, bucket, key):
    """Hash an R2 object via ranged GETs with per-chunk retries.

    Failure history: a whole-object read OOM'd the request
    (2026-10-19); plain streaming then truncated mid-object on the
    2.58 GB W39 week ('863894364 read, but total bytes expected is
    2580627842'). Ranged chunks bound the blast radius — a dropped
    connection loses one 64 MiB chunk, which is retried, never the
    whole object."""
    size = int(client.head_object(Bucket=bucket, Key=key)['ContentLength'])
    hasher = hashlib.sha256()
    offset = 0
    while offset < size:
        end = min(size - 1, offset + _HASH_CHUNK - 1)
        want = end - offset + 1
        data = None
        for _attempt in range(3):
            resp = client.get_object(Bucket=bucket, Key=key,
                                     Range=f'bytes={offset}-{end}')
            body = resp['Body']
            try:
                buf = body.read()
            finally:
                body.close()
            if len(buf) == want:
                data = buf
                break
        if data is None:
            raise IOError(f'ranged read failed at {offset}-{end} of {key}')
        hasher.update(data)
        offset += want
    return hasher.hexdigest(), size


# Exact counts tile the (kind, symbol, ts) index (see the module
# note): one COUNT per (symbol, _COUNT_WINDOW-second tile of the
# week), so a statement's visited set is the tile it counts.
_COUNT_WINDOW = int(os.environ.get('PRUNE_COUNT_WINDOW_SECONDS', '3600'))


def _count_tile(db, kind, symbol, lo, hi):
    """One tile of an exact (kind, ts in [ws, we)) count: the rows of
    (kind, symbol) with ts in [lo, hi), counted by a single
    index-range COUNT in its own transaction.

    Both events indexes lead with (kind, symbol, ts), so this range
    is the one count shape the table serves exactly: the scan visits
    the tile's own index entries and nothing else — not the kind's
    population (the retired slice count's failure), not the id space
    and its dead bands (the retired id walk's failure). The tile
    population is bounded by the write rate itself (a symbol cannot
    have written more rows in an hour than the stream produced), so
    no tile count can outlive the session statement timeout."""
    with db.tx() as c:
        return c.execute(
            select(func.count()).select_from(events)
            .where(events.c.kind == kind, events.c.symbol == symbol,
                   events.c.ts >= lo, events.c.ts < hi)).scalar() or 0


def _next_symbol(db, kind, after):
    """The smallest symbol the kind has ever written that sorts after
    `after` (the first symbol when after is None), or None when the
    kind's symbols are exhausted. One bounded probe on the
    (kind, symbol, ts) index prefix per call."""
    q = select(func.min(events.c.symbol)).where(events.c.kind == kind)
    if after is not None:
        q = q.where(events.c.symbol > after)
    with db.tx() as c:
        return c.execute(q).scalar()


def _symbol_span(db, kind, symbol, ws, we):
    """(min_ts, max_ts) of the symbol's rows inside the week, or None
    when it has none. Two index probes on the (kind, symbol, ts)
    range; the span bounds which tiles of the week can hold rows for
    this symbol, so a symbol with no in-week rows costs this one
    probe instead of a tile per hour."""
    with db.tx() as c:
        lo, hi = c.execute(
            select(func.min(events.c.ts), func.max(events.c.ts))
            .where(events.c.kind == kind, events.c.symbol == symbol,
                   events.c.ts >= ws, events.c.ts < we)).first()
    if lo is None:
        return None
    return lo, hi


def _advance_count(db, kind, ws, we, pos, bank=None, deadline=None):
    """Advance an exact (kind, ts in [ws, we)) count over (symbol,
    tile) cells, in symbol order, tiles in ts order within a symbol.

    pos is {'symbol': str | None, 'tile': int, 'total': int} and is
    mutated in place; it always names the NEXT tile to count (tile is
    the tile index within the current symbol, counted from the
    week's first tile), so banking pos at any moment is a safe resume
    point — a tile is only ever counted into total after its COUNT
    has returned. bank, when given, is called with pos after every
    tile that counted rows and at every symbol boundary. Returns
    True when the walk is complete, False when the deadline stopped
    it. A statement that raises propagates with pos still naming the
    failed tile, so the caller's bank-on-failure keeps every tile
    completed before it."""
    n_tiles = int((we - ws + _COUNT_WINDOW - 1) // _COUNT_WINDOW)
    while True:
        if pos['symbol'] is None:
            pos['symbol'] = _next_symbol(db, kind, None)
            pos['tile'] = 0
            if pos['symbol'] is None:
                return True
        span = _symbol_span(db, kind, pos['symbol'], ws, we)
        if span is not None:
            first = int((span[0] - ws) // _COUNT_WINDOW)
            last = int((span[1] - ws) // _COUNT_WINDOW)
            tile = max(pos['tile'], first)
            while tile <= last:
                pos['tile'] = tile
                if deadline is not None and time.time() >= deadline:
                    return False
                lo = ws + tile * _COUNT_WINDOW
                n = _count_tile(db, kind, pos['symbol'], lo,
                                min(we, lo + _COUNT_WINDOW))
                pos['total'] += n
                tile += 1
                pos['tile'] = tile
                if bank is not None and n:
                    bank(pos)
        if deadline is not None and time.time() >= deadline:
            return False
        nxt = _next_symbol(db, kind, pos['symbol'])
        if nxt is None:
            return True
        pos['symbol'] = nxt
        pos['tile'] = 0
        if bank is not None:
            bank(pos)


# The completion recount walks the same (symbol, tile) cells as the
# verify count. It runs over a week the delete walk has just emptied:
# every tile of the week then counts 0, and the walk's statements
# still visit only the tiles they count — the week's own just-deleted
# index entries inside its tiles, never the id space's dead bands
# (the id-walk recount's probes had to cross every band below the
# week, which is the failure the tile walk exists to retire).
def _recount_pos(st, n_tiles):
    """The recount's resume position from prune state, or a fresh one
    when the banked fields are absent or inconsistent (state banked
    by retired counters — ts-slice or id-walk fields — simply starts
    over under the tile scheme)."""
    symbol, tile, total = (st.get('recount_symbol'),
                           st.get('recount_tile'),
                           st.get('recount_total'))
    if (isinstance(tile, int) and isinstance(total, int)
            and 0 <= tile <= n_tiles and total >= 0
            and (tile == 0 or symbol)):
        return {'symbol': symbol, 'tile': tile, 'total': total}
    return {'symbol': None, 'tile': 0, 'total': 0}


def _bank_recount(db, kind, pstr, st, pos):
    st['recount_symbol'] = pos['symbol']
    st['recount_tile'] = pos['tile']
    st['recount_total'] = pos['total']
    st['updated_at'] = time.time()
    _set_prune_state(db, kind, pstr, st)


def _completion_recount(db, kind, pstr, st, ws, we, deadline):
    """Resumable exact recount of a week's live rows for the completion
    gate (deleted >= expected_rows). Returns the remaining count when
    the recount completes, or None while it is still pending.

    The recount this replaces called the ts-slice count once,
    all-or-nothing, AFTER the final deletions were already banked. On
    quote/2026-W40 a slice COUNT over the just-emptied range died on
    the statement timeout, the exception escaped prune_next into the
    route's fieldless error body, and every retry re-ran the recount
    from zero and banked nothing — the week wedged at 'deleting' with
    deleted == expected and, selection being oldest-week-first,
    blocked the whole prune queue behind it (2026-10-24). The recount
    then moved to banked one-hour slices of the same kind + ts
    predicate, then to primary-key probes (whose crossings of the id
    space's dead bands timed out exactly like the verify's — see the
    module note), and now walks the same (symbol, tile) cells as the
    verify count (_advance_count). The completed sum is over exactly
    the same predicate, so the gate loses no strictness; progress is
    banked in prune state (recount_symbol / recount_tile /
    recount_total) as tiles complete, bounded by the caller's
    deadline. A tile that raises is caught here: the last banked
    progress stays, recount_error notes the failure, and the caller
    returns a fielded 'recount_pending' — a recount failure must
    never escape prune_next or masquerade as the fieldless error
    body again."""
    n_tiles = int((we - ws + _COUNT_WINDOW - 1) // _COUNT_WINDOW)
    pos = _recount_pos(st, n_tiles)
    done = False
    try:
        done = _advance_count(
            db, kind, ws, we, pos,
            bank=lambda p: _bank_recount(db, kind, pstr, st, p),
            deadline=deadline)
        st.pop('recount_error', None)
    except Exception as e:
        st['recount_error'] = str(e)[:300]
    if done:
        return pos['total']
    # Pending: bank where the recount stopped (covers the
    # deadline-before-first-tile and tile-failure exits; a no-op
    # rewrite when the walk already banked this exact point).
    try:
        _bank_recount(db, kind, pstr, st, pos)
    except Exception:
        pass
    return None


# The verify-side twin of the banked recount fields: where the
# prune-time live count stopped in the (symbol, tile) walk
# (verify_symbol / verify_tile), and its running sum (verify_total).
# They ride through verify_error refusals and verify re-kicks so a
# retry resumes instead of recounting from the first tile; see
# _verify_live_count.
_VERIFY_COUNT_FIELDS = ('verify_symbol', 'verify_tile', 'verify_total')


def _bank_verify_count(db, kind, pstr, st, pos):
    st['verify_symbol'] = pos['symbol']
    st['verify_tile'] = pos['tile']
    st['verify_total'] = pos['total']
    st['updated_at'] = time.time()
    _set_prune_state(db, kind, pstr, st)


def _verify_pos(st, n_tiles):
    """The verify count's resume position from prune state, or a
    fresh one when the banked fields are absent or inconsistent
    (state banked by retired counters — ts-slice or id-walk fields —
    simply starts over under the tile scheme)."""
    symbol, tile, total = (st.get('verify_symbol'),
                           st.get('verify_tile'),
                           st.get('verify_total'))
    if (isinstance(tile, int) and isinstance(total, int)
            and 0 <= tile <= n_tiles and total >= 0
            and (tile == 0 or symbol)):
        return {'symbol': symbol, 'tile': tile, 'total': total}
    return {'symbol': None, 'tile': 0, 'total': 0}


def _verify_live_count(db, kind, pstr, st, ws, we):
    """Exact live count for the prune-time gate, resumable across
    attempts: (symbol, tile) index-range COUNTs (_advance_count),
    progress banked in prune state (verify_symbol / verify_tile /
    verify_total) as tiles complete.

    The ts-slice count this gate started with ran 168 one-hour COUNTs
    of the kind + ts-range predicate inside one _verify_week call.
    That predicate has no servable plan on the events table — both
    indexes are (kind, symbol, ts), so the ts bound sits behind the
    symbol column and every slice scanned the kind's whole live
    population — and a slice that died on the statement timeout
    (quote/2026-W48: its FIRST slice, on every attempt, from
    November 2026 on) burned an attempt even though the slices
    already counted stayed banked. The primary-key walk that
    replaced it bounded the rows a probe returned but not the dead
    entries it had to cross, and died the same death at a banked
    cursor no retry could pass (quote/2026-W48 again, 2026-12-11 —
    see the module note). The refusal contract is unchanged — a
    failed tile raises out of here after banking, the worker banks
    the same verify_error refusal and burns the same attempt — only
    the work is no longer repeated and no single statement's visited
    set exceeds the tile it counts. Tiles are counted exactly once,
    in (symbol, ts) order, so the completed sum is exactly the
    week's live count; a symbol that appears mid-count, or a row
    backfilled into an already-counted tile, is the completion
    recount's problem, not this gate's, exactly as rows written into
    an already-counted slice were. State banked before this fix
    carries retired counters' fields, which the tile walk ignores;
    missing tile fields mean a fresh count from the first tile."""
    n_tiles = int((we - ws + _COUNT_WINDOW - 1) // _COUNT_WINDOW)
    pos = _verify_pos(st, n_tiles)
    try:
        _advance_count(
            db, kind, ws, we, pos,
            bank=lambda p: _bank_verify_count(db, kind, pstr, st, p))
    except Exception:
        _bank_verify_count(db, kind, pstr, st, pos)
        raise
    return pos['total']


def coverage(db, now=None):
    """Per-kind archive coverage: what fraction of archivable weeks hold a
    verified progress record, and what has already been pruned."""
    now = now or time.time()
    state = _all_copy_state(db)
    progress = _progress_records(state)
    pruned = _prune_states(state)
    out = {'kinds': {}, 'ready': True, 'at': now}
    totals = {'periods': 0, 'archived': 0, 'data_periods': 0,
              'empty_periods': 0, 'rows_archived': 0, 'bytes_archived': 0,
              'missing': 0, 'pruned_periods': 0, 'rows_pruned': 0}
    for kind in _kinds():
        periods = ca._periods_to_archive(kind, now)
        entry = {'periods': len(periods), 'archived': 0, 'data_periods': 0,
                 'empty_periods': 0, 'rows_archived': 0, 'bytes_archived': 0,
                 'missing': [], 'pruned_periods': 0, 'rows_pruned': 0,
                 'pump_skipped': kind in PUMP_SKIPPED_KINDS}
        for ws, _we in periods:
            pstr = ca._week_str(ws)
            rec = progress.get((kind, pstr))
            if not rec:
                entry['missing'].append(pstr)
                continue
            entry['archived'] += 1
            if rec.get('rows', 0) > 0:
                entry['data_periods'] += 1
                entry['rows_archived'] += rec['rows']
                entry['bytes_archived'] += rec.get('bytes', 0)
            else:
                entry['empty_periods'] += 1
            st = pruned.get((kind, pstr))
            if st and st.get('status') == 'done':
                entry['pruned_periods'] += 1
                entry['rows_pruned'] += st.get('deleted', 0)
        for k in ('periods', 'archived', 'data_periods', 'empty_periods',
                  'rows_archived', 'bytes_archived', 'pruned_periods',
                  'rows_pruned'):
            totals[k] += entry[k]
        totals['missing'] += len(entry['missing'])
        if entry['missing'] and not entry['pump_skipped']:
            out['ready'] = False
        out['kinds'][kind] = entry
    out['totals'] = totals
    return out


def verify_sample(db, client, bucket, per_kind=2):
    """Independent readback: re-download a sample of archived objects from
    R2 and recompute sha256 against the progress records."""
    state = _all_copy_state(db)
    progress = _progress_records(state)
    by_kind = {}
    for (kind, pstr), rec in progress.items():
        if rec.get('rows', 0) > 0 and rec.get('sha256'):
            by_kind.setdefault(kind, []).append((pstr, rec))
    samples, failed = [], []
    for kind in sorted(by_kind):
        items = sorted(by_kind[kind])
        picks = items[:per_kind]
        if len(items) > per_kind:
            picks += items[-per_kind:]
        seen = set()
        for pstr, rec in picks:
            if pstr in seen:
                continue
            seen.add(pstr)
            entry = {'kind': kind, 'period': pstr, 'ok': False}
            try:
                digest, size = _hash_object(
                    client, bucket, f"copy-archive/{kind}/{pstr}.jsonl.gz")
                entry['ok'] = (digest == rec['sha256']
                               and size == rec.get('bytes', size))
                if not entry['ok']:
                    entry['error'] = 'sha256_or_size_mismatch'
            except Exception as e:
                entry['error'] = str(e)[:200]
            samples.append(entry)
            if not entry['ok']:
                failed.append(entry)
    return {'ok': not failed, 'checked': len(samples), 'failed': failed,
            'samples': samples}


def prune_status(db):
    state = _all_copy_state(db)
    pruned = _prune_states(state)
    done = [(k, p, s) for (k, p), s in pruned.items()
            if s.get('status') == 'done']
    refused = [{'kind': k, 'period': p, 'reason': s.get('reason'),
                'detail': s.get('detail'), 'attempts': s.get('attempts')}
               for (k, p), s in pruned.items() if s.get('status') == 'refused']
    active = [{'kind': k, 'period': p, 'status': s.get('status'),
               'deleted': s.get('deleted', 0),
               'expected_rows': s.get('expected_rows')}
              for (k, p), s in pruned.items()
              if s.get('status') in ('verified', 'deleting', 'verifying')]
    return {'periods_done': len(done),
            'rows_deleted': sum(s.get('deleted', 0) for _k, _p, s in done),
            'refused': refused, 'active': active}


# Transient infrastructure failures (a canceled count, an R2 read blip)
# are NOT evidence about the archive's integrity, so they may be
# re-verified — up to a cap, after which the refusal sticks like any
# other. Evidence refusals (sha_mismatch, count_mismatch,
# final_count_mismatch) are sticky from the first occurrence.
RETRYABLE_REFUSALS = ('verify_error', 'r2_read_failed')
MAX_VERIFY_ATTEMPTS = 5


def _refuse(db, kind, pstr, reason, detail):
    prev = _prune_states(_all_copy_state(db)).get((kind, pstr), {})
    attempts = int(prev.get('attempts', 0)) + 1
    new = {'status': 'refused', 'reason': reason,
           'detail': detail, 'attempts': attempts,
           'at': time.time()}
    if reason == 'verify_error':
        # A verify_error from the live count leaves the banked count
        # progress in place so the retry resumes mid-week instead of
        # recounting from zero (_verify_live_count). Evidence refusals
        # never carry it: their counts either never ran or completed.
        # expected_rows rides along so the re-kick can tell whether
        # the progress still belongs to the current archive record.
        for f in _VERIFY_COUNT_FIELDS + ('expected_rows',):
            if prev.get(f) is not None:
                new[f] = prev[f]
    _set_prune_state(db, kind, pstr, new)
    return {'ok': False, 'action': 'refused', 'kind': kind, 'period': pstr,
            'reason': reason, 'detail': detail}


def rearm_verification(db, kind, pstr):
    """Deliberately re-arm ONE cap-exhausted retryable refusal.

    Josh's decision 2026-10-26: a code path, not a state edit. The
    W38/W39 refusals were banked under pre-fix verification code (a
    full-week count that timed out before counting was sliced; a
    whole-object hash read that truncated before ranged reads), and
    with attempts >= MAX_VERIFY_ATTEMPTS the candidate filter in
    prune_next never selects them again — the weeks are wedged even
    though the code that failed them no longer exists.

    Re-arming resets ONLY the attempt counter on the named entry. The
    week goes back through the untouched prune-time gate (R2 re-hash +
    exact live count in _verify_week) before a single row is deleted,
    and a fresh refusal under current code banks against the fresh
    budget exactly like any other week. Evidence refusals
    (sha_mismatch, count_mismatch, final_count_mismatch) are NEVER
    re-armed here: they are facts about the archive, not about the
    code that happened to run. Non-refused entries are untouched."""
    st = _prune_states(_all_copy_state(db)).get((kind, pstr))
    base = {'kind': kind, 'period': pstr}
    if st is None:
        return {'ok': False, 'action': 'rearm_ignored', **base,
                'detail': 'no prune state for this kind/period'}
    if st.get('status') != 'refused':
        return {'ok': False, 'action': 'rearm_ignored', **base,
                'detail': f"status is {st.get('status')!r}, not 'refused'"}
    if st.get('reason') not in RETRYABLE_REFUSALS:
        return {'ok': False, 'action': 'rearm_ignored', **base,
                'detail': f"refusal reason {st.get('reason')!r} is an "
                          'evidence refusal and is never re-armed'}
    attempts = int(st.get('attempts', 0))
    if attempts < MAX_VERIFY_ATTEMPTS:
        return {'ok': True, 'action': 'already_eligible', **base,
                'attempts': attempts}
    new = dict(st)
    new['attempts'] = 0
    new['rearmed_at'] = time.time()
    new['rearmed_from_attempts'] = attempts
    new['rearm_count'] = int(st.get('rearm_count', 0)) + 1
    _set_prune_state(db, kind, pstr, new)
    return {'ok': True, 'action': 'rearmed', **base,
            'attempts_before': attempts, 'reason': st.get('reason')}


def _verify_week(db, client, bucket, kind, pstr, rec, ws, we, now):
    """The prune gate, unchanged: re-hash the R2 object NOW (not trusting
    the upload-time check) and require the live row count to equal the
    archived count exactly. Banks 'verified' or a sticky refusal.
    Returns True iff verified."""
    try:
        digest, size = _hash_object(
            client, bucket, f"copy-archive/{kind}/{pstr}.jsonl.gz")
    except Exception as e:
        _refuse(db, kind, pstr, 'r2_read_failed', str(e)[:300])
        return False
    if digest != rec['sha256'] or size != rec.get('bytes', -1):
        _refuse(db, kind, pstr, 'sha_mismatch',
                {'record_sha256': rec['sha256'], 'r2_sha256': digest,
                 'record_bytes': rec.get('bytes'), 'r2_bytes': size})
        return False
    st = _prune_states(_all_copy_state(db)).get((kind, pstr), {})
    live = _verify_live_count(db, kind, pstr, st, ws, we)
    if live != rec['rows']:
        _refuse(db, kind, pstr, 'count_mismatch',
                {'db_rows': live, 'archived_rows': rec['rows']})
        return False
    _set_prune_state(db, kind, pstr,
                     {'status': 'verified', 'expected_rows': rec['rows'],
                      'verified_sha256': digest, 'deleted': 0,
                      'verified_at': now})
    return True


def _verify_worker(db, client, bucket, kind, pstr, rec, ws, we, now):
    try:
        _verify_week(db, client, bucket, kind, pstr, rec, ws, we, now)
    except Exception as e:  # never leave a week stuck in 'verifying'
        try:
            _refuse(db, kind, pstr, 'verify_error', str(e)[:300])
        except Exception:
            pass
    finally:
        _VERIFY_THREADS.pop((kind, pstr), None)


def _row_at_or_after(db, id_floor):
    with db.tx() as c:
        row = c.execute(select(events.c.id, events.c.ts)
                        .where(events.c.id >= id_floor)
                        .order_by(events.c.id).limit(1)).first()
    return (row[0], row[1]) if row else None


def _first_id_with_ts(db, target_ts, lo, hi):
    """Smallest id in [lo, hi] whose ts >= target_ts, or hi+1 if none.

    Binary search over the PK; each step is one indexed single-row
    probe. Assumes ts is near-monotonic in id (insert order) — late or
    backfilled stragglers violate it locally, which the caller's
    full-pass fallback and the exact final count absorb."""
    ans = hi + 1
    l, r = lo, hi
    while l <= r:
        mid = (l + r) // 2
        row = _row_at_or_after(db, mid)
        if row is None:
            break
        rid, rts = row
        if rid > hi:
            r = mid - 1
        elif (rts or 0) >= target_ts:
            ans = rid
            r = rid - 1
        else:
            l = rid + 1
    return ans


def _id_band(db, ws, we):
    """[lo, hi) id range holding the week's rows: lo is the first id
    with ts >= ws, hi the first id with ts >= we (hi = max_id+1 when
    the week runs to the table's end)."""
    with db.tx() as c:
        lo = c.execute(select(func.min(events.c.id))).scalar()
        hi = c.execute(select(func.max(events.c.id))).scalar()
    if lo is None or hi is None:
        return (0, 0)
    return (_first_id_with_ts(db, ws, lo, hi),
            _first_id_with_ts(db, we, lo, hi))


def _band_worker(db, kind, pstr, ws, we):
    try:
        _BAND_RESULTS[(kind, pstr)] = _id_band(db, ws, we)
        _DIAG.info('PRUNE-DIAG band thread done kind=%s period=%s',
                   kind, pstr)
    except Exception:
        _BAND_RESULTS[(kind, pstr)] = None
        _DIAG.exception('PRUNE-DIAG band thread failed kind=%s '
                        'period=%s', kind, pstr)


def _band_for(db, kind, pstr, st, ws, we):
    """Resolve the week's id band under a hard time budget.

    Returns band_lo (setting st['band_lo']/st['band_hi']) when a band
    is available: landed from the band thread, or computed within the
    inline budget. Returns None when the budget expires or the search
    failed; st then records band_failed so later calls do not re-pay
    the budget, and the caller walks a banked full pass instead. A
    late thread result is still adopted by a subsequent call."""
    got = _BAND_RESULTS.pop((kind, pstr), None)
    if isinstance(got, tuple):
        st['band_lo'], st['band_hi'] = got
        st.pop('band_failed', None)
        _DIAG.info('PRUNE-DIAG band adopted lo=%s hi=%s kind=%s '
                   'period=%s', got[0], got[1], kind, pstr)
        return got[0]
    if st.get('band_failed'):
        return None
    thread = _BAND_THREADS.get((kind, pstr))
    if thread is None or not thread.is_alive():
        _DIAG.info('PRUNE-DIAG band kick kind=%s period=%s', kind, pstr)
        thread = threading.Thread(target=_band_worker,
                                  args=(db, kind, pstr, ws, we),
                                  daemon=True)
        _BAND_THREADS[(kind, pstr)] = thread
        thread.start()
    thread.join(timeout=_BAND_INLINE_SECONDS)
    got = _BAND_RESULTS.pop((kind, pstr), None)
    if isinstance(got, tuple):
        st['band_lo'], st['band_hi'] = got
        st.pop('band_failed', None)
        _DIAG.info('PRUNE-DIAG band done lo=%s hi=%s kind=%s '
                   'period=%s', got[0], got[1], kind, pstr)
        return got[0]
    st['band_failed'] = True
    _set_prune_state(db, kind, pstr, st)
    _DIAG.info('PRUNE-DIAG band budget exceeded; full pass kind=%s '
               'period=%s', kind, pstr)
    return None


def prune_next(db, client, bucket, now=None, row_budget=50000):
    """Verify (once) and delete one batch of a prunable week.

    Candidates are served round-robin (oldest-first rotation order,
    banked in prune state) so no single slow week can starve the
    queue. Returns a summary dict; 'idle' when nothing prunable
    remains. Refusals are sticky per week and never block other
    weeks. Verification runs on
    a background thread (see module note): a call that kicks one off
    waits inline briefly, then returns action='verifying'; a call that
    finds another chunk in flight returns action='busy'."""
    _DIAG.info('PRUNE-DIAG enter t=%.3f', time.time())
    if not _CHUNK_LOCK.acquire(blocking=False):
        _DIAG.info('PRUNE-DIAG lock busy, returning')
        return {'ok': True, 'action': 'busy'}
    _t0 = time.time()
    _DIAG.info('PRUNE-DIAG lock acquired')
    try:
        result = _prune_next_locked(db, client, bucket, now=now,
                                    row_budget=row_budget)
        _DIAG.info('PRUNE-DIAG exit action=%s elapsed=%.1fs',
                   result.get('action'), time.time() - _t0)
        return result
    finally:
        _CHUNK_LOCK.release()


def _prune_next_locked(db, client, bucket, now=None, row_budget=50000):
    now = now or time.time()
    state = _all_copy_state(db)
    progress = _progress_records(state)
    pruned = _prune_states(state)
    candidates = []
    for (kind, pstr), rec in progress.items():
        if rec.get('rows', 0) <= 0 or not rec.get('sha256'):
            continue
        st = pruned.get((kind, pstr))
        if st and st.get('status') == 'done':
            continue
        if st and st.get('status') == 'refused' and not (
                st.get('reason') in RETRYABLE_REFUSALS
                and int(st.get('attempts', 1)) < MAX_VERIFY_ATTEMPTS):
            continue
        candidates.append((pstr, kind, rec, st))
    if not candidates:
        return {'ok': True, 'action': 'idle', **prune_status(db)}
    candidates.sort()  # oldest ISO week first — the rotation order
    # Round-robin selection (2026-11-30): strictly oldest-first let
    # one slow week starve the whole queue. daily/2025-W47's rows
    # were panel_backfill inserts (ts in Nov 2025, ids at the top of
    # the table), so its id band resolved to garbage (band_hi=1) and
    # the delete walk degraded to a banked full-table crawl deleting
    # 0 rows per call — while 11 quote periods (~59.9M rows) waited
    # behind it, exactly as a refusal would not (refusals are skipped
    # per week; slowness was not). The banked rotation pointer serves
    # the candidate after the last-served one, wrapping at the end,
    # so every prunable week gets its turn and a slow week delays
    # only itself. A last-served week that has since completed or
    # been refused (no longer a candidate) restarts at the oldest.
    idx = 0
    last = _rotation_last(state)
    if last is not None:
        for i, (cpstr, ckind, _rec, _st) in enumerate(candidates):
            if (ckind, cpstr) == last:
                idx = (i + 1) % len(candidates)
                break
    pstr, kind, rec, st = candidates[idx]
    _set_rotation(db, kind, pstr)
    _DIAG.info('PRUNE-DIAG candidate kind=%s period=%s status=%s '
               'deleted=%s cursor=%s band_hi=%s expected=%s',
               kind, pstr, (st or {}).get('status'),
               (st or {}).get('deleted'), (st or {}).get('delete_cursor'),
               (st or {}).get('band_hi'), (st or {}).get('expected_rows'))
    ws = _week_start(pstr)
    we = ws + 7 * DAY

    if not st or st.get('status') in ('verifying', 'refused'):
        # 'refused' here means a retryable refusal under its attempt cap
        # (the candidate filter already excluded the sticky ones).
        thread = _VERIFY_THREADS.get((kind, pstr))
        if thread is not None and thread.is_alive():
            return {'ok': True, 'action': 'verifying',
                    'kind': kind, 'period': pstr}
        # No state yet, or an orphaned 'verifying' whose thread died
        # with a previous process: (re-)kick verification. The attempt
        # count carries over so retryable refusals can exhaust their cap.
        kick = {'status': 'verifying', 'started_at': now,
                'attempts': int(st.get('attempts', 0)) if st else 0,
                'expected_rows': rec['rows']}
        if st and st.get('expected_rows') == rec['rows']:
            # Banked verify-count progress was counted against this
            # same archive record; carry it so the retry resumes the
            # count mid-week. A changed record (a re-archive rewrote
            # the progress record) drops it — the count starts over.
            for f in _VERIFY_COUNT_FIELDS:
                if st.get(f) is not None:
                    kick[f] = st[f]
        _set_prune_state(db, kind, pstr, kick)
        thread = threading.Thread(
            target=_verify_worker,
            args=(db, client, bucket, kind, pstr, rec, ws, we, now),
            daemon=True)
        _VERIFY_THREADS[(kind, pstr)] = thread
        _DIAG.info('PRUNE-DIAG verify kick kind=%s period=%s', kind, pstr)
        thread.start()
        thread.join(timeout=_VERIFY_INLINE_SECONDS)
        _DIAG.info('PRUNE-DIAG verify join done alive=%s kind=%s period=%s',
                   thread.is_alive(), kind, pstr)
        if thread.is_alive():
            return {'ok': True, 'action': 'verifying',
                    'kind': kind, 'period': pstr}
        st = _prune_states(_all_copy_state(db)).get((kind, pstr))
        if not st or st.get('status') != 'verified':
            return {'ok': False, 'action': 'refused', 'kind': kind,
                    'period': pstr, 'reason': (st or {}).get('reason'),
                    'detail': (st or {}).get('detail')}

    # Delete by walking the primary key. Every statement here is
    # index-true by construction — an id-range probe or a delete by
    # explicit id list — because the two previous shapes both died on
    # production's session limits (statement_timeout 30s,
    # transaction_timeout 60s, store.py): the single-transaction 50k
    # delete (kind+ts subquery, ORDER BY id) was killed and rolled back
    # on every call, and even a 5k sub-batch of the same shape hit the
    # 30s statement timeout — the (kind, symbol, ts) index cannot serve
    # a kind+ts range ordered by id, so the planner scans/sorts on a
    # 164M-row table (diagnosed 2026-10-20). The probe advances a
    # cursor banked in prune state; the cursor only ever moves past
    # rows whose fate is decided, so a call cut short by its budget or
    # deadline resumes exactly where it stopped.
    st = dict(st)
    deleted_before = st.get('deleted', 0)
    cursor = int(st.get('delete_cursor') or 0)
    # Start the walk at the week's id band, not the table's first row:
    # a cursor from 0 spends whole calls traversing older weeks' id
    # space before reaching a single matching row (observed live
    # 2026-10-21: full 40s calls deleting 0). The band is resolved
    # under a budget (_band_for): when it cannot be computed in time
    # the walk proceeds as a full pass from the banked cursor instead
    # of wedging (observed live 2026-10-28: the synchronous search
    # never returned). When the band is exhausted short of the
    # expected count the walk falls back to a full pass from 0 for
    # stragglers. Every probe advance is banked, so a call cut short
    # by its deadline, a disconnect, or a restart resumes where it
    # stopped rather than re-traversing decided id space.
    band_hi = st.get('band_hi')
    band_done = bool(st.get('band_done'))
    if band_hi is None and not band_done and not cursor:
        band_lo = _band_for(db, kind, pstr, st, ws, we)
        if band_lo is not None:
            band_hi = st['band_hi']
            cursor = max(0, band_lo - 1)
    n_all = 0
    deadline = time.time() + _DELETE_CALL_SECONDS
    probe_exhausted = False
    _DIAG.info('PRUNE-DIAG walk start kind=%s period=%s cursor=%s '
               'deleted=%s', kind, pstr, cursor, deleted_before)
    # The walk stops the moment the expected count is deleted: past
    # that point only the completion recount may speak (it refuses on
    # any straggler it finds), and further probing just burns the
    # budget the recount needs (2026-11-14, quote/2026-W42 below).
    while (n_all < row_budget and st['deleted'] < st['expected_rows']
           and time.time() < deadline):
        probe_q = (select(events.c.id, events.c.kind, events.c.ts)
                   .where(events.c.id > cursor)
                   .order_by(events.c.id).limit(_DELETE_PROBE))
        if band_hi and not band_done:
            probe_q = probe_q.where(events.c.id < band_hi)
        with db.tx() as c:
            rows = c.execute(probe_q).all()
        if not rows:
            if band_hi and not band_done:
                if st['deleted'] >= st['expected_rows']:
                    break
                band_done = True
                st['band_done'] = True
                cursor = 0
                st['delete_cursor'] = 0
                _set_prune_state(db, kind, pstr, st)
                continue
            probe_exhausted = True
            break
        last_probe_id = rows[-1][0]
        matches = [r[0] for r in rows
                   if r[1] == kind and ws <= (r[2] or 0) < we]
        if not matches:
            cursor = last_probe_id
            st['delete_cursor'] = cursor
            st['updated_at'] = time.time()
            st['status'] = 'deleting'
            _set_prune_state(db, kind, pstr, st)
            continue
        pos = 0
        stop = False
        while pos < len(matches):
            if n_all >= row_budget or time.time() >= deadline:
                stop = True
                break
            take = min(_DELETE_SUB_BATCH, row_budget - n_all)
            chunk = matches[pos:pos + take]
            with db.tx() as c:
                n = c.execute(delete(events).where(
                    events.c.id.in_(chunk))).rowcount or 0
            n_all += n
            # Rows already gone count as decided, not as deletions —
            # either way the cursor may pass them.
            pos += n if n > 0 else len(chunk)
            cursor = matches[pos - 1] if pos else cursor
            st['deleted'] = deleted_before + n_all
            st['delete_cursor'] = cursor
            st['updated_at'] = time.time()
            st['status'] = 'deleting'
            _set_prune_state(db, kind, pstr, st)
        if pos >= len(matches):
            cursor = last_probe_id
        if stop:
            break
    _DIAG.info('PRUNE-DIAG walk done kind=%s period=%s n_all=%s '
               'probe_exhausted=%s', kind, pstr, n_all, probe_exhausted)
    st['delete_cursor'] = 0 if (probe_exhausted
                                and st['deleted'] < st['expected_rows']
                                ) else cursor
    st['updated_at'] = time.time()
    st['status'] = 'deleting'
    _set_prune_state(db, kind, pstr, st)
    if st['deleted'] >= st['expected_rows']:
        # The recount gets a FRESH budget, never the walk's leftover:
        # on quote/2026-W42 (2026-11-14) the walk, its id band lost,
        # spent the whole shared 40s call budget chasing the live id
        # tail (cursor 1.09B -> 1.12B, n_all=0, probe_exhausted=False
        # on every call), so the recount inherited an expired deadline
        # on 49 consecutive calls and never banked its first slice —
        # the week sat at deleted == expected, wedged, exactly like
        # the pre-fix W39/W40 recount wedge one layer up.
        remaining = _completion_recount(db, kind, pstr, st, ws, we,
                                        time.time()
                                        + _DELETE_CALL_SECONDS)
        if remaining is None:
            # Recount incomplete (deadline reached or a chunk failed):
            # progress is banked in prune state and the week stays
            # 'deleting'; the driver sees a fielded pending instead of
            # the route's fieldless error body, and the next call
            # resumes the recount where this one stopped.
            return {'ok': True, 'action': 'recount_pending',
                    'kind': kind, 'period': pstr,
                    'deleted_this_call': n_all,
                    'deleted_total': st['deleted'],
                    'expected_rows': st['expected_rows'],
                    'status': st['status'],
                    'recount_symbol': st.get('recount_symbol'),
                    'recount_tile': st.get('recount_tile'),
                    'recount_total': st.get('recount_total'),
                    'recount_error': st.get('recount_error')}
        if remaining == 0 and st['deleted'] == st['expected_rows']:
            st['status'] = 'done'
        else:
            st['status'] = 'refused'
            st['reason'] = 'final_count_mismatch'
            st['detail'] = {'deleted': st['deleted'],
                            'expected_rows': st['expected_rows'],
                            'remaining': remaining}
        _set_prune_state(db, kind, pstr, st)
    return {'ok': st['status'] != 'refused', 'action': 'pruned_batch',
            'kind': kind, 'period': pstr, 'deleted_this_call': n_all,
            'deleted_total': st['deleted'],
            'expected_rows': st['expected_rows'], 'status': st['status']}
