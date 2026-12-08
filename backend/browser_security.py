"""Browser hardening for the local Nyaya AI web application."""
import json

APP_CSP = (
    "default-src 'self'; "
    "script-src 'self' "
    "https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js "
    "https://cdn.jsdelivr.net/npm/dompurify@3.2.6/dist/purify.min.js; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)

# FastAPI's generated development docs use inline scripts and external assets.
# Disable these docs on a public deployment rather than applying this policy to app pages.
DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' data: https://fonts.gstatic.com; connect-src 'self'; "
    "worker-src 'self' blob:; object-src 'none'; base-uri 'self'; "
    "form-action 'self'; frame-ancestors 'none'"
)
DOCS_PATHS = {"/docs", "/redoc", "/docs/oauth2-redirect"}

BASE_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"x-xss-protection": b"0",
    b"referrer-policy": b"no-referrer",
    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
}

def incoming_headers(scope):
    headers = {}
    for key, value in scope.get("headers", []):
        headers.setdefault(key.lower(), []).append(value)
    return headers

def write_origin_allowed(scope):
    if scope.get("method") not in ("POST", "PUT", "PATCH", "DELETE"):
        return True
    headers = incoming_headers(scope)
    origins = headers.get(b"origin", [])
    sites = headers.get(b"sec-fetch-site", [])
    if len(origins) > 1 or len(sites) > 1:
        return False
    if sites and sites[0].lower() in (b"cross-site", b"same-site"):
        return False
    if not origins:
        # CLI clients and automated local tests may omit browser headers.
        return True
    hosts = headers.get(b"host", [])
    if len(hosts) != 1:
        return False
    expected = scope.get("scheme", "http").encode("ascii") + b"://" + hosts[0]
    return origins[0] == expected


class BrowserSecurityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        write = scope.get("method") in ("POST", "PUT", "PATCH", "DELETE")
        private = write or path == "/chats" or path.startswith("/chats/")

        async def secured_send(message):
            if message["type"] == "http.response.start":
                new = dict(BASE_HEADERS)
                policy = DOCS_CSP if path in DOCS_PATHS else APP_CSP
                new[b"content-security-policy"] = policy.encode("ascii")
                if private:
                    new[b"cache-control"] = b"no-store"
                # HSTS is deliberately omitted for this HTTP localhost prototype.
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() not in new]
                if write:
                    # Preserve any existing Vary value while adding our origin checks.
                    headers.append((b"vary", b"Origin, Sec-Fetch-Site"))
                headers.extend(new.items())
                message = {**message, "headers": headers}
            await send(message)

        if not write_origin_allowed(scope):
            body = json.dumps({"detail": "Cross-origin request not allowed."}).encode("utf-8")
            await secured_send({"type": "http.response.start", "status": 403, "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ]})
            await secured_send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, secured_send)
