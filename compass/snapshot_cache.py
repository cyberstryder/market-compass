"""Coalesce concurrent read-only dashboard refreshes without rewriting clocks."""
from threading import Lock, Thread
from time import monotonic


class SnapshotCache:
    def __init__(self, ttl=2, clock=monotonic, stale_on_error=False,
                 background_refresh=False):
        self.ttl, self.clock = ttl, clock
        self.stale_on_error = stale_on_error
        self.background_refresh = background_refresh
        self.lock = Lock()
        self.value = None
        self.expires = 0
        self._refreshing = False

    def get(self, build):
        # Only one request may build the large snapshot. Followers share that
        # completed result briefly rather than occupying more DB connections.
        # Failed builds are not cached; expired evidence is never returned as
        # a successful refresh after a failure.
        #
        # Opt-in exception (stale_on_error, used by the public /api/simple
        # cache only): when a refresh fails and a previous good payload
        # exists, serve that payload instead of propagating the error —
        # the page's readers need valid JSON, not a 500, while the
        # database is under load. Expiry is NOT extended, so the next
        # request retries the build; staleness lasts only while builds
        # keep failing. With no prior payload the error still propagates.
        #
        # Opt-in stale-while-revalidate (background_refresh, also used by
        # the /api/simple cache): once any value exists, get() NEVER waits
        # for a rebuild. An expired value is served immediately and a
        # single-flight background thread rebuilds behind it; a failed
        # background build keeps the last good value and clears the
        # in-flight flag, so the next request retries the refresh. Only
        # the first-ever build (no value at all) still runs synchronously
        # in the caller, coalesced by the lock exactly as before.
        if self.background_refresh and self.value is not None:
            with self.lock:
                if self.clock() < self.expires:
                    return self.value
                self._start_background_refresh(build)
                return self.value
        with self.lock:
            if self.value is not None and self.clock() < self.expires:
                return self.value
            try:
                value = build()
            except Exception:
                if self.stale_on_error and self.value is not None:
                    return self.value
                raise
            self.value, self.expires = value, self.clock() + self.ttl
            return value

    def _start_background_refresh(self, build):
        # Caller must hold self.lock. Single-flight: at most one
        # background build runs at a time; concurrent expired requests
        # just serve the stale value.
        if self._refreshing:
            return
        self._refreshing = True

        def run():
            try:
                value = build()
            except Exception:
                # Keep serving the last good value; clearing the flag
                # lets the next request retry the background build.
                with self.lock:
                    self._refreshing = False
                return
            with self.lock:
                self.value, self.expires = value, self.clock() + self.ttl
                self._refreshing = False

        Thread(target=run, daemon=True).start()
