"""Bound the number of expensive requests running concurrently."""
import json
import threading

MAX_ACTIVE = 2
MAX_UPLOADS = 1
PROTECTED = {"/ask", "/analyze-document"}


class CapacityLimiter:
    def __init__(self, max_active=MAX_ACTIVE, max_uploads=MAX_UPLOADS):
        self.max_active = max_active
        self.max_uploads = max_uploads
        self.active = 0
        self.uploads = 0
        self.lock = threading.Lock()

    def acquire(self, path):
        with self.lock:
            if self.active >= self.max_active:
                return False
            if path == "/analyze-document" and self.uploads >= self.max_uploads:
                return False
            self.active += 1
            if path == "/analyze-document":
                self.uploads += 1
            return True

    def release(self, path):
        with self.lock:
            self.active -= 1
            if path == "/analyze-document":
                self.uploads -= 1


class CapacityMiddleware:
    def __init__(self, app, limiter=None):
        self.app = app
        self.limiter = limiter or CapacityLimiter()

    async def __call__(self, scope, receive, send):
        path = scope.get("path")
        if (scope["type"] != "http" or scope.get("method") != "POST"
                or path not in PROTECTED):
            return await self.app(scope, receive, send)

        if not self.limiter.acquire(path):
            body = json.dumps({
                "detail": "AI service is busy. Please wait a few seconds and try again."
            }).encode("utf-8")
            await send({"type": "http.response.start", "status": 503, "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"retry-after", b"2"),
                (b"cache-control", b"no-store"),
            ]})
            await send({"type": "http.response.body", "body": body})
            return

        try:
            await self.app(scope, receive, send)
        finally:
            self.limiter.release(path)
