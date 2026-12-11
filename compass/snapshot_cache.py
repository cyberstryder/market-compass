"""Coalesce concurrent read-only dashboard refreshes without rewriting clocks."""
from threading import Lock
from time import monotonic


class SnapshotCache:
    def __init__(self, ttl=2, clock=monotonic, stale_on_error=False):
        self.ttl, self.clock = ttl, clock
        self.stale_on_error = stale_on_error
        self.lock = Lock()
        self.value = None
        self.expires = 0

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
