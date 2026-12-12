"""Large-table repro for the prune exact count (2026-12-11).

Production failure, twice over. First: quote/2026-W48 sat in the
prune's refused[] from November 2026 on — its verify count (SELECT
count(*) WHERE kind = 'quote' AND ts in a one-hour slice) was
canceled by the 30s statement timeout on every attempt. Both events
indexes are (kind, symbol, ts), so the ts bound sits behind the
symbol column: with no symbol predicate the planner can only use
the kind prefix, and every slice count had to visit every live row
of the kind — for quote, the bulk of a 182M-row table — to find one
hour's worth.

The primary-key walk that replaced the slice count bounded the rows
a probe RETURNED but not the dead entries it had to CROSS: the
prune's own completed weeks leave deleted-not-yet-vacuumed bands in
the id space (~300M rows deleted to date), and a probe starting
below a band heap-checks every dead entry in it before returning a
single live row. A crossing that completes pays that cost once
(the scan marks the index items dead for the next one), but a
crossing canceled at the statement timeout banks nothing — the
walk's cursor only advances when a probe completes — so every retry
died at the same banked cursor. quote/2026-W48 again, the day the
id walk shipped: rearmed, verified for an hour, then refused five
times with the failing probe pinned at id 1061286005; daily/
2026-W24 died the same way at 1058186135. The first version of this
repro missed it because its table was freshly loaded: zero dead
tuples, so every probe's visited set equaled its returned set.

This test rebuilds both geometries at 1/60th scale on the isolated
CI Postgres (3M quote rows over three weeks, ~200 symbols,
production index shape) and proves the claims the tile fix rests
on:

- the pre-fix slice count, forced to the visit-everything plan
  shape production's planner chose (at this fixture's 200-symbol
  scale Postgres 18's skip scan can dodge it), is canceled under a
  tight statement_timeout — and EXPLAIN ANALYZE shows its scan
  physically visiting the kind's whole population to return one
  hour's rows;
- on a table carrying a 1M-row dead band (the oldest week DELETEd,
  autovacuum off, no VACUUM — the state the prune itself leaves
  behind), the id-walk probe is canceled under a tight timeout
  before it can cross, and EXPLAIN (ANALYZE, BUFFERS) shows the
  crossing probe touching several times the pages of the same probe
  starting inside the live week — its cost is the dead entries
  crossed, not the rows returned;
- the tile counter's statements are served by the (kind, symbol,
  ts) index, and the module's counter returns the week's exact
  count on BOTH the clean table and the dead-band table.

The timing assertions are deliberately one-sided: the BROKEN shapes
are put under timeouts they cannot meet at these populations, while
the tile counter runs under the session's normal limits — the claim
is that per-statement work is bounded by the tile, not a wall-clock
race. Runs only where the pg fixture's isolated Postgres is
provided (CI); skips elsewhere.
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
    """The pre-fix verify count: one hour of quotes.

    At this fixture's scale (200 symbols) Postgres 18's skip scan can
    dodge the trap, so the repro forces the plan shape production's
    planner chose on the 182M-row table — the one whose QueryCanceled
    is recorded verbatim in quote/2026-W48's refusal: a scan that must
    visit the kind's whole population because the ts bound sits
    behind the symbol column. Forced to that shape (index paths off,
    no parallel workers), EXPLAIN ANALYZE must show the scan
    physically visiting the whole kind to return one hour's rows, and
    under a 10 ms statement timeout the count is canceled outright.
    (Visited = returned + removed-by-filter; the plain-EXPLAIN Plan
    Rows figure is the post-filter estimate and says nothing about
    how much was visited.)"""
    slice_sql = ("SELECT count(*) FROM events WHERE kind = 'quote'"
                 " AND ts >= :lo AND ts < :hi")
    force_shape = (
        "SET LOCAL enable_indexscan = 'off'",
        "SET LOCAL enable_indexonlyscan = 'off'",
        "SET LOCAL enable_bitmapscan = 'off'",
        "SET LOCAL max_parallel_workers_per_gather = 0",
    )
    with big_db.tx() as c:
        for stmt in force_shape:
            c.execute(text(stmt))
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
            for stmt in force_shape:
                c.execute(text(stmt))
            c.execute(text("SET LOCAL statement_timeout = '10ms'"))
            c.execute(text(slice_sql), {'lo': WS, 'hi': WS + 3600})
    assert 'statement timeout' in str(excinfo.value)


@pytest.fixture
def dead_db(pg):  # noqa: F811
    """big_db's geometry plus the production condition the first
    repro missed: the oldest week's 1M quote rows DELETEd with
    autovacuum off and no VACUUM, leaving a dead band in the id
    space directly below the target week — the state the prune
    itself leaves behind after every completed week (~300M rows
    deleted in production)."""
    _insert_week(pg, 'a', 'quote', WS - 7 * DAY, QUOTES_PER_WEEK, 7 * DAY)
    _insert_week(pg, 'b', 'quote', WS, QUOTES_PER_WEEK, 7 * DAY)
    _insert_week(pg, 'c', 'quote', WS + 7 * DAY, QUOTES_PER_WEEK, 7 * DAY)
    _insert_week(pg, 'd', 'bar', WS, BARS_IN_WEEK, 7 * DAY)
    with pg.tx() as c:
        c.execute(text(
            'ALTER TABLE events SET (autovacuum_enabled = false)'))
        c.execute(text(
            "DELETE FROM events WHERE kind = 'quote'"
            ' AND ts >= :lo AND ts < :hi'),
            {'lo': WS - 7 * DAY, 'hi': WS})
        c.execute(text('ANALYZE events'))
    return pg


def _buffers(plan_json):
    total = 0

    def walk(node):
        nonlocal total
        total += node.get('Shared Hit Blocks', 0)
        total += node.get('Shared Read Blocks', 0)
        total += node.get('Local Hit Blocks', 0)
        total += node.get('Local Read Blocks', 0)
        for child in node.get('Plans', []):
            walk(child)

    walk(plan_json[0]['Plan'])
    return total


def _probe_plan(db, cursor):
    with db.tx() as c:
        return c.execute(text(
            'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)'
            ' SELECT id, kind, ts FROM events'
            ' WHERE id > :cursor ORDER BY id LIMIT 50000'),
            {'cursor': cursor}).scalar()


def test_id_walk_probe_dies_crossing_the_dead_band(dead_db):
    """The id walk's failure, reproduced: a probe that must cross
    the dead band to reach the target week's first live rows.

    The timeout attempt runs FIRST, before any successful crossing:
    a completed crossing marks the band's index items dead and the
    next crossing is cheap — which is precisely why production's
    retries died at one banked cursor (a canceled crossing banks
    nothing, so the next attempt re-pays the uncrossed remainder
    from the same cursor until the attempt cap exhausts)."""
    probe_sql = ('SELECT id, kind, ts FROM events'
                 ' WHERE id > 0 ORDER BY id LIMIT 50000')
    with pytest.raises(Exception) as excinfo:
        with dead_db.tx() as c:
            c.execute(text("SET LOCAL statement_timeout = '20ms'"))
            c.execute(text(probe_sql))
    assert 'statement timeout' in str(excinfo.value)
    # Mechanism, not just wall-clock: the crossing probe (from below
    # the band) touches several times the pages of the same probe
    # starting at the target week's first live row.
    with dead_db.tx() as c:
        b_min = c.execute(text(
            "SELECT min(id) FROM events WHERE key LIKE 'b%'")).scalar()
    crossing = _probe_plan(dead_db, 0)
    plan_text = str(crossing)
    assert 'events_pkey' in plan_text
    inside = _probe_plan(dead_db, b_min - 1)
    assert _buffers(crossing) > 3 * _buffers(inside)


def test_tile_counter_returns_the_exact_week_count(dead_db):
    # The real gate path: resumable, banked, exact against the
    # archive record's predicate — with the dead band in place.
    live = apc._verify_live_count(dead_db, 'quote', ca._week_str(WS),
                                  {}, WS, WS + 7 * DAY)
    assert live == QUOTES_PER_WEEK
    with dead_db.tx() as c:
        truth = c.execute(text(
            "SELECT count(*) FROM events WHERE kind = 'quote'"
            " AND ts >= :lo AND ts < :hi"),
            {'lo': WS, 'hi': WS + 7 * DAY}).scalar()
    assert truth == QUOTES_PER_WEEK


def test_tile_count_is_served_by_the_kind_symbol_index(big_db):
    with big_db.tx() as c:
        rows = c.execute(text(
            'EXPLAIN SELECT count(*) FROM events'
            " WHERE kind = 'quote' AND symbol = 'S42'"
            ' AND ts >= :lo AND ts < :hi'),
            {'lo': WS, 'hi': WS + 3600}).fetchall()
    plan = '\n'.join(r[0] for r in rows)
    assert 'events_kind_symbol' in plan
    assert 'Seq Scan' not in plan


def test_tile_counter_returns_the_exact_week_count_clean(big_db):
    # One tile-shape unit: the fixture's 50k bars spread evenly over
    # 200 symbols, so S7's week slice is exactly 250 rows.
    assert apc._count_tile(big_db, 'bar', 'S7', WS, WS + 7 * DAY) == 250
    live = apc._verify_live_count(big_db, 'quote', ca._week_str(WS),
                                  {}, WS, WS + 7 * DAY)
    assert live == QUOTES_PER_WEEK
