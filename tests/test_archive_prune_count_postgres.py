"""Large-table repro for the prune exact count (2026-12-11).

Production failure: quote/2026-W48 sat in the prune's refused[] from
November 2026 on — its verify count (SELECT count(*) WHERE kind =
'quote' AND ts in a one-hour slice) was canceled by the 30s statement
timeout on every attempt. Both events indexes are (kind, symbol, ts),
so the ts bound sits behind the symbol column: with no symbol
predicate the planner can only use the kind prefix, and every slice
count had to visit every live row of the kind — for quote, the bulk
of a 182M-row table — to find one hour's worth.

This test rebuilds that geometry at 1/60th scale on the isolated CI
Postgres (3M quote rows over three weeks, ~200 symbols, production
index shape) and proves the three claims the fix rests on:

- the pre-fix slice count, under a tight statement_timeout, is
  canceled — and EXPLAIN ANALYZE shows its scan physically visiting
  the kind's whole population to return one hour's rows;
- the probe statement the new counter uses (SELECT id, kind, ts WHERE
  id > cursor ORDER BY id LIMIT n) is served by the primary-key index;
- the module's chunked counter returns the week's exact count.

The timing assertion is deliberately one-sided: the OLD shape is put
under a 50 ms timeout it cannot meet at this population, while the new
counter runs under the session's normal limits — the claim is that
per-statement work is bounded by the probe, not a wall-clock race.
Runs only where the pg fixture's isolated Postgres is provided (CI);
skips elsewhere.
"""
import pytest
from sqlalchemy import text

from compass import archive_prune_copy as apc
from compass import copy_archive as ca
from tests.test_smoothers_postgres_handoff import pg  # noqa: F401

DAY = 86400
WS = 1758499200.0  # Monday 2025-09-22 00:00 UTC
QUOTES_PER_WEEK = 1_000_000
BARS_IN_WEEK = 50_000


def _insert_week(db, prefix, kind, base_ts, n, span):
    with db.tx() as c:
        c.execute(text(
            "INSERT INTO events (key, kind, source, symbol, ts, received,"
            " payload) SELECT :prefix || g, :kind, 'repro',"
            " 'S' || (g % 200), :base + (g % :span), :base + (g % :span),"
            " '{}' FROM generate_series(1, :n) AS g"),
            {'prefix': prefix, 'kind': kind, 'base': base_ts,
             'span': span, 'n': n})


@pytest.fixture
def big_db(pg):  # noqa: F811
    _insert_week(pg, 'a', 'quote', WS - 7 * DAY, QUOTES_PER_WEEK, 7 * DAY)
    _insert_week(pg, 'b', 'quote', WS, QUOTES_PER_WEEK, 7 * DAY)
    _insert_week(pg, 'c', 'quote', WS + 7 * DAY, QUOTES_PER_WEEK, 7 * DAY)
    _insert_week(pg, 'd', 'bar', WS, BARS_IN_WEEK, 7 * DAY)
    with pg.tx() as c:
        c.execute(text('ANALYZE events'))
    return pg


def _plan_nodes(node):
    yield node
    for child in node.get('Plans', []):
        yield from _plan_nodes(child)


def test_old_slice_count_shape_scans_the_whole_kind(big_db):
    """The pre-fix verify count: one hour of quotes. The scan must
    physically visit the kind's whole population (the ts bound is
    unreachable behind the symbol column, so nearly every visited
    row is discarded by the filter), and under a 50 ms statement
    timeout the count is canceled outright — the production symptom.
    (Visited = returned + removed-by-filter from EXPLAIN ANALYZE;
    the plain-EXPLAIN Plan Rows figure is the post-filter estimate
    and says nothing about how much was visited.)"""
    slice_sql = ("SELECT count(*) FROM events WHERE kind = 'quote'"
                 " AND ts >= :lo AND ts < :hi")
    with big_db.tx() as c:
        plan = c.execute(
            text('EXPLAIN (ANALYZE, FORMAT JSON) ' + slice_sql),
            {'lo': WS, 'hi': WS + 3600}).scalar()
    nodes = list(_plan_nodes(plan[0]['Plan']))
    scans = [n for n in nodes if n.get('Relation Name') == 'events']
    assert scans, 'expected a scan over events in the plan'
    visited = max(n.get('Actual Rows', 0)
                  + n.get('Rows Removed by Filter', 0) for n in scans)
    assert visited > 500_000
    with pytest.raises(Exception) as excinfo:
        with big_db.tx() as c:
            c.execute(text("SET LOCAL statement_timeout = '50ms'"))
            c.execute(text(slice_sql), {'lo': WS, 'hi': WS + 3600})
    assert 'statement timeout' in str(excinfo.value)


def test_count_probe_is_served_by_the_primary_key(big_db):
    with big_db.tx() as c:
        rows = c.execute(text(
            'EXPLAIN SELECT id, kind, ts FROM events'
            ' WHERE id > 1000 AND id <= 3050000'
            ' ORDER BY id LIMIT 50000')).fetchall()
    plan = '\n'.join(r[0] for r in rows)
    assert 'events_pkey' in plan


def test_chunked_counter_returns_the_exact_week_count(big_db):
    end_id = apc._max_event_id(big_db)
    cursor, total = 0, 0
    while True:
        n, cursor, done = apc._count_id_chunk(
            big_db, 'bar', WS, WS + 7 * DAY, cursor, end_id)
        total += n
        if done:
            break
    assert total == BARS_IN_WEEK
    # The real gate path: resumable, banked, exact against the archive
    # record's predicate.
    live = apc._verify_live_count(big_db, 'quote', ca._week_str(WS),
                                  {}, WS, WS + 7 * DAY)
    assert live == QUOTES_PER_WEEK
    with big_db.tx() as c:
        truth = c.execute(text(
            "SELECT count(*) FROM events WHERE kind = 'quote'"
            " AND ts >= :lo AND ts < :hi"),
            {'lo': WS, 'hi': WS + 7 * DAY}).scalar()
    assert truth == QUOTES_PER_WEEK
