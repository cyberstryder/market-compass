from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time
import pytest
from compass.snapshot_cache import SnapshotCache


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_concurrent_dashboard_refreshes_share_one_query_and_original_clock():
    started, release = Event(), Event()
    calls = []
    cache = SnapshotCache(clock=lambda: 10)
    def build():
        calls.append(1)
        started.set()
        assert release.wait(5)
        return {'asof': 123, 'quote': {'ts': 120}}
    with ThreadPoolExecutor(max_workers=16) as pool:
        first = pool.submit(cache.get, build)
        assert started.wait(5)
        followers = [pool.submit(cache.get, build) for _ in range(15)]
        release.set()
        results = [f.result(timeout=5) for f in [first, *followers]]
    assert len(calls) == 1
    assert all(r == {'asof': 123, 'quote': {'ts': 120}} for r in results)


def test_expiry_and_failed_refresh_do_not_return_old_evidence():
    clock = [1]
    cache = SnapshotCache(clock=lambda: clock[0])
    assert cache.get(lambda: {'asof': 1}) == {'asof': 1}
    clock[0] = 3
    def failed():
        raise RuntimeError('database unavailable')
    with pytest.raises(RuntimeError, match='database unavailable'):
        cache.get(failed)
    assert cache.get(lambda: {'asof': 3}) == {'asof': 3}


def test_stale_on_error_serves_last_good_and_retries_next_call():
    # Opt-in mode (the public /api/simple cache): a failed refresh
    # serves the last good payload instead of propagating, but expiry
    # is not extended — the next call retries the build.
    clock = [1]
    cache = SnapshotCache(ttl=2, clock=lambda: clock[0],
                          stale_on_error=True)
    assert cache.get(lambda: {'asof': 1}) == {'asof': 1}
    clock[0] = 5
    def failed():
        raise RuntimeError('database unavailable')
    assert cache.get(failed) == {'asof': 1}
    assert cache.get(lambda: {'asof': 5}) == {'asof': 5}


def test_stale_on_error_without_prior_value_still_raises():
    cache = SnapshotCache(stale_on_error=True)
    def failed():
        raise RuntimeError('database unavailable')
    with pytest.raises(RuntimeError, match='database unavailable'):
        cache.get(failed)


def swr_cache(clock):
    return SnapshotCache(ttl=2, clock=lambda: clock[0],
                         stale_on_error=True, background_refresh=True)


def test_background_refresh_serves_expired_value_instantly_while_building():
    # Stale-while-revalidate: an expired value is returned at once even
    # though the rebuild behind it is still running — the caller never
    # pays the build.
    clock = [1]
    cache = swr_cache(clock)
    assert cache.get(lambda: {'v': 1}) == {'v': 1}
    clock[0] = 10
    started, release = Event(), Event()
    def slow_build():
        started.set()
        assert release.wait(10)
        return {'v': 2}
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(cache.get, slow_build)
        assert started.wait(5)
        # The build is still blocked, yet get() already answered.
        assert result.result(timeout=2) == {'v': 1}
        release.set()
    assert wait_for(lambda: cache.value == {'v': 2})


def test_background_refresh_eventually_replaces_the_value():
    clock = [1]
    cache = swr_cache(clock)
    assert cache.get(lambda: {'v': 1}) == {'v': 1}
    clock[0] = 10
    assert cache.get(lambda: {'v': 2}) == {'v': 1}
    assert wait_for(lambda: cache.value == {'v': 2})
    # The refreshed value is now served fresh, without rebuilding.
    assert cache.get(lambda: {'v': 3}) == {'v': 2}


def test_background_refresh_is_single_flight():
    clock = [1]
    cache = swr_cache(clock)
    assert cache.get(lambda: {'v': 1}) == {'v': 1}
    clock[0] = 10
    calls = []
    started, release = Event(), Event()
    def slow_build():
        calls.append(1)
        started.set()
        assert release.wait(10)
        return {'v': 2}
    for _ in range(5):
        assert cache.get(slow_build) == {'v': 1}
    assert started.wait(5)
    assert len(calls) == 1
    release.set()
    assert wait_for(lambda: cache.value == {'v': 2})
    assert len(calls) == 1


def test_background_refresh_failure_keeps_stale_and_retries_next_call():
    clock = [1]
    cache = swr_cache(clock)
    assert cache.get(lambda: {'v': 1}) == {'v': 1}
    clock[0] = 10
    attempted = Event()
    def failed_build():
        attempted.set()
        raise RuntimeError('database unavailable')
    assert cache.get(failed_build) == {'v': 1}
    assert attempted.wait(5)
    # The failed build unwedges the single-flight flag and the stale
    # value survives.
    assert wait_for(lambda: not cache._refreshing)
    assert cache.value == {'v': 1}
    # The next request retries the background build, which now succeeds.
    assert cache.get(lambda: {'v': 2}) == {'v': 1}
    assert wait_for(lambda: cache.value == {'v': 2})
