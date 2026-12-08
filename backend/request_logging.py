"""Privacy-conscious, structured console logging and request correlation."""
import json
import logging
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from backend.browser_security import BASE_HEADERS, APP_CSP

REQUEST_ID = ContextVar("nyaya_request_id", default=None)
LOGGER = logging.getLogger("nyaya.requests")
LOGGER.setLevel(logging.INFO)
LOGGER.propagate = False
if not LOGGER.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    LOGGER.addHandler(handler)

ROUTES = {
    "/", "/health", "/ask", "/analyze-document", "/document-analysis",
    "/chats", "/chats/preferences", "/docs", "/redoc", "/openapi.json",
}
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
PHASES = {
    "language detection", "query translation", "conversation resolution",
    "retrieval and answer generation", "answer validation", "chat persistence",
    "document analysis", "request handling",
}
PDF_ERRORS = {
    "The uploaded file is empty.", "PDF size must not exceed 5 MB.",
    "Invalid PDF file.", "Unable to read the PDF.",
    "Unable to read the PDF safely.", "Password-protected PDFs are not supported.",
    "PDF must contain between 1 and 15 pages.", "PDF must not exceed 15 pages.",
    "No readable text found. Scanned PDFs may require OCR.",
    "PDF extraction timed out.", "PDF extracted text is too long. Upload a shorter document.",
    "Invalid analysis operation.", "Please enter a question.", "Question is too long.",
    "Unsupported language", "Document text is too long. Please upload a shorter PDF.",
}

def route_label(path):
    if path in ROUTES:
        return path
    if path.startswith("/chats/"):
        return "/chats/{chat_id}"
    if path.startswith("/documents/"):
        return "/documents/{filename}"
    if path.startswith("/static/"):
        return "/static/{asset}"
    return "other"

def emit(event, **fields):
    record = {
        "time": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "request_id": REQUEST_ID.get(),
        **fields,
    }
    LOGGER.info(json.dumps(record, ensure_ascii=True, separators=(",", ":")))

def service_failure(error, phase):
    status = getattr(error, "status_code", None)
    emit(
        "service_error",
        phase=phase if phase in PHASES else "request handling",
        error_type=type(error).__name__,
        upstream_status=status if type(status) is int else None,
    )

def safe_pdf_error(error):
    message = str(error)
    return message if message in PDF_ERRORS else "Invalid document or analysis request."

class RequestLoggingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid.uuid4().hex
        token = REQUEST_ID.set(request_id)
        start = time.perf_counter()
        method = scope.get("method", "")
        method = method if method in METHODS else "OTHER"
        path = route_label(scope.get("path", ""))
        status = None

        async def observe(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [(k,v) for k,v in message.get("headers",[])
                           if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, observe)
        except Exception as exc:
            service_failure(exc, "request handling")
            if status is not None:
                # A response already started; don't pretend it completed successfully.
                raise
            body = json.dumps({"detail": "Internal server error.",
                               "request_id": request_id}).encode("utf-8")
            headers = dict(BASE_HEADERS)
            headers.update({
                b"content-type": b"application/json",
                b"content-length": str(len(body)).encode("ascii"),
                b"cache-control": b"no-store",
                b"content-security-policy": APP_CSP.encode("ascii"),
            })
            await observe({"type": "http.response.start", "status": 500,
                           "headers": list(headers.items())})
            await observe({"type": "http.response.body", "body": body})
        finally:
            emit("request", method=method, route=path, status=status,
                 duration_ms=round((time.perf_counter()-start)*1000,2))
            REQUEST_ID.reset(token)
