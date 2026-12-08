"""Privacy-safe structured logging tests, no Groq calls."""
import argparse
import asyncio
import io
import json
import logging
import re
import sys
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.request_logging import (
    RequestLoggingMiddleware, LOGGER, service_failure, safe_pdf_error, REQUEST_ID
)

SECRET="PRIVATE_TEST_VALUE_NEVER_LOG_THIS"

async def simulate(path,method="GET",failure=False):
    output=[]
    async def downstream(scope,receive,send):
        if failure:
            raise RuntimeError(SECRET)
        await send({"type":"http.response.start","status":200,"headers":[]})
        await send({"type":"http.response.body","body":b"ok"})
    async def receive():
        raise AssertionError("Logging must not read request body")
    async def send(message):output.append(message)
    scope={"type":"http","method":method,"path":path,
           "query_string":SECRET.encode(),"headers":[(b"authorization",SECRET.encode())]}
    await RequestLoggingMiddleware(downstream)(scope,receive,send)
    headers={k.decode():v.decode() for k,v in output[0]["headers"]}
    return output,headers["x-request-id"]

async def unit():
    stream=io.StringIO()
    handler=logging.StreamHandler(stream)
    LOGGER.addHandler(handler)
    try:
        out,first=await simulate("/health")
        assert out[0]["status"]==200 and re.fullmatch(r"[a-f0-9]{32}",first)
        out,second=await simulate("/chats/"+SECRET)
        assert second!=first
        print("PASS | Unique server-generated request IDs")
        records=[json.loads(x) for x in stream.getvalue().splitlines()]
        assert records[0]["route"]=="/health" and records[0]["status"]==200
        assert records[0]["duration_ms"]>=0
        print("PASS | Request status and elapsed time logged")
        assert records[1]["route"]=="/chats/{chat_id}" and SECRET not in stream.getvalue()
        print("PASS | Chat IDs, query strings and authorization omitted")
        out,third=await simulate("/unknown/"+SECRET,failure=True)
        assert out[0]["status"]==500 and SECRET.encode() not in out[1]["body"]
        assert any(k==b"cache-control" and v==b"no-store" for k,v in out[0]["headers"])
        print("PASS | Unexpected exception returns sanitized HTTP 500")
        records=[json.loads(x) for x in stream.getvalue().splitlines()]
        errors=[r for r in records if r["event"]=="service_error"]
        assert errors[-1]["request_id"]==third and errors[-1]["error_type"]=="RuntimeError"
        assert SECRET not in stream.getvalue() and records[-1]["route"]=="other"
        print("PASS | Error correlated to request without exception contents")
        assert safe_pdf_error(ValueError("Invalid PDF file."))=="Invalid PDF file."
        assert SECRET not in safe_pdf_error(ValueError(SECRET))
        print("PASS | PDF error messages restricted to safe values")
        assert REQUEST_ID.get() is None
        print("PASS | Request context reset")
    finally:
        LOGGER.removeHandler(handler)
    print("Unit evaluation: 7/7 checks passed")

def local_request(path,body=None):
    req=Request("http://127.0.0.1:8000"+path,data=body,
                headers={"Content-Type":"application/json"} if body is not None else {})
    try:
        with urlopen(req,timeout=10) as r:return r.status,r.headers,r.read()
    except HTTPError as e:return e.code,e.headers,e.read()

def live():
    status,h,body=local_request("/health")
    assert status==200 and re.fullmatch(r"[a-f0-9]{32}",h.get("X-Request-ID",""))
    first=h["X-Request-ID"]
    print("PASS | Live request ID header")
    status,h,body=local_request("/ask",json.dumps({"question":SECRET,"language":"unsupported"}).encode())
    assert status==422 and SECRET.encode() not in body and b'"input"' not in body
    assert h.get("X-Request-ID") and h["X-Request-ID"]!=first
    assert h.get("Cache-Control")=="no-store"
    print("PASS | Live validation error sanitized")
    print("Live evaluation: 2/2 checks passed")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    asyncio.run(unit())
    if args.live:live()
