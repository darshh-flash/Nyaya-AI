"""Bounded, process-local rate limiting for Nyaya AI's expensive endpoints."""
import json
import math
import threading
import time
from collections import deque

WINDOW_SECONDS = 60
ROUTE_LIMITS = {"/ask": 20, "/analyze-document": 20}
GLOBAL_LIMIT = 100
MAX_CLIENT_KEYS = 2048


class SlidingWindowLimiter:
    def __init__(self, limits=None, window=WINDOW_SECONDS,
                 global_limit=GLOBAL_LIMIT, max_keys=MAX_CLIENT_KEYS,
                 clock=time.monotonic):
        self.limits = dict(ROUTE_LIMITS if limits is None else limits)
        self.window = window
        self.global_limit = global_limit
        self.max_keys = max_keys
        self.clock = clock
        self.lock = threading.Lock()
        self.clients = {}
        self.total = deque()

    def _expire(self, entries, cutoff):
        while entries and entries[0] <= cutoff:
            entries.popleft()

    def allow(self, client, path):
        """Return 0 if allowed, or the whole seconds until retry."""
        limit = self.limits.get(path)
        if limit is None:
            return 0
        key = (client, path)

        with self.lock:
            now = self.clock()
            cutoff = now - self.window
            self._expire(self.total, cutoff)
            # Discard expired keys to bound memory for inactive clients.
            for k, entries in list(self.clients.items()):
                self._expire(entries, cutoff)
                if not entries:
                    del self.clients[k]

            entries = self.clients.get(key)
            waits = []
            if len(self.total) >= self.global_limit:
                waits.append(self.total[0] + self.window - now)
            if entries is not None and len(entries) >= limit:
                waits.append(entries[0] + self.window - now)
            if entries is None and len(self.clients) >= self.max_keys:
                waits.append(self.window)
            if waits:
                return max(1, math.ceil(max(waits)))

            if entries is None:
                entries = self.clients[key] = deque()
            entries.append(now)
            self.total.append(now)
            return 0


class RateLimitMiddleware:
    """Pure ASGI middleware: reject before FastAPI parses the request body."""
    def __init__(self, app, limiter=None):
        self.app = app
        self.limiter = limiter or SlidingWindowLimiter()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("method") == "POST":
            path = scope.get("path", "")
            client = scope.get("client")
            address = str(client[0]) if client else "unknown"
            retry = self.limiter.allow(address, path)
            if retry:
                body = json.dumps({
                    "detail": "Too many requests. Please wait and try again.",
                    "retry_after": retry
                }).encode("utf-8")
                await send({
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"retry-after", str(retry).encode("ascii")),
                        (b"cache-control", b"no-store"),
                    ],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
