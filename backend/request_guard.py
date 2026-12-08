"""Reject unsupported and excessive request bodies before application parsing."""
import asyncio
import json

BODY_LIMITS = {
    "/ask": (128 * 1024, "application/json"),
    "/chats/preferences": (16 * 1024, "application/json"),
    "/analyze-document": (5 * 1024 * 1024 + 128 * 1024, "multipart/form-data"),
}
BODY_TIMEOUT = 20.0


async def reject(send, status, detail):
    body = json.dumps({"detail": detail}).encode("utf-8")
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
    ]})
    await send({"type": "http.response.body", "body": body})


class RequestGuardMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST":
            return await self.app(scope, receive, send)
        rule = BODY_LIMITS.get(scope.get("path", ""))
        if rule is None:
            return await self.app(scope, receive, send)

        limit, expected_type = rule
        headers = {}
        for key, value in scope.get("headers", []):
            headers.setdefault(key.lower(), []).append(value)
        content_types = headers.get(b"content-type", [])
        if (len(content_types) != 1 or
            content_types[0].split(b";", 1)[0].strip().lower() != expected_type.encode("ascii")):
            return await reject(send, 415, "Unsupported request content type.")

        encodings = headers.get(b"content-encoding", [])
        if encodings and encodings != [b"identity"]:
            return await reject(send, 415, "Compressed request bodies are not supported.")

        lengths = headers.get(b"content-length", [])
        declared = None
        if lengths:
            if len(lengths) != 1 or not lengths[0].isdigit() or len(lengths[0]) > 20:
                return await reject(send, 400, "Invalid Content-Length.")
            declared = int(lengths[0])
            if declared > limit:
                return await reject(send, 413, "Request body is too large.")

        body = bytearray()
        deadline = asyncio.get_running_loop().time() + BODY_TIMEOUT
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return await reject(send, 408, "Request body timed out.")
            try:
                message = await asyncio.wait_for(receive(), timeout=remaining)
            except asyncio.TimeoutError:
                return await reject(send, 408, "Request body timed out.")
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                return await reject(send, 413, "Request body is too large.")
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if declared is not None and declared != len(body):
            return await reject(send, 400, "Request body length does not match.")

        # Deliver the bounded body to FastAPI once. Preserve later disconnects.
        delivered = False
        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
