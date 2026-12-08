"""Unit tests and optional local HTTP verification. No Groq requests."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.rate_limit import SlidingWindowLimiter, RateLimitMiddleware, ROUTE_LIMITS

def unit_tests():
    now=[0.0]
    limiter=SlidingWindowLimiter(limits={"/ask":2,"/analyze-document":2},
                                 window=60,global_limit=5,clock=lambda:now[0])
    assert limiter.allow("A","/ask")==0
    assert limiter.allow("A","/ask")==0
    assert limiter.allow("A","/ask")==60
    print("PASS | Per-client request limit")
    assert limiter.allow("B","/ask")==0
    assert limiter.allow("A","/analyze-document")==0
    print("PASS | Separate client and endpoint budgets")
    assert limiter.allow("C","/ask")==0
    assert limiter.allow("D","/ask")==60
    print("PASS | Global request limit")
    assert limiter.allow("A","/health")==0
    print("PASS | Unprotected routes unaffected")
    now[0]=60
    assert limiter.allow("A","/ask")==0
    print("PASS | Window resets and expired keys removed")
    small=SlidingWindowLimiter(limits={"/ask":5},max_keys=1,clock=lambda:now[0])
    assert small.allow("A","/ask")==0
    assert small.allow("B","/ask")>0
    print("PASS | Bounded client map")

    async def middleware_test():
        sent=[]
        forwarded=[]
        async def app(scope,receive,send): forwarded.append(scope["path"])
        async def receive(): raise AssertionError("Request body must not be read")
        async def send(message): sent.append(message)
        layer=RateLimitMiddleware(app,SlidingWindowLimiter(limits={"/ask":1}))
        scope={"type":"http","method":"POST","path":"/ask","client":("127.0.0.1",1234)}
        await layer(scope,receive,send)
        await layer(scope,receive,send)
        assert forwarded==["/ask"]
        assert sent[0]["status"]==429
        assert dict(sent[0]["headers"])[b"retry-after"]
        assert json.loads(sent[1]["body"])["retry_after"]>0
    asyncio.run(middleware_test())
    print("PASS | Middleware 429 and Retry-After header")
    print("Unit evaluation: 7/7 checks passed")

def live_test():
    # Invalid JSON schema never calls Groq; only the limiter and validation.
    url="http://127.0.0.1:8000/ask"
    for i in range(ROUTE_LIMITS["/ask"]+1):
        req=Request(url,data=b"{}",headers={"Content-Type":"application/json"})
        try:
            with urlopen(req,timeout=10) as res:
                raise AssertionError(f"Expected invalid-request rejection, got {res.status}")
        except HTTPError as e:
            if e.code==429:
                assert e.headers.get("Retry-After")
                print(f"PASS | Live rate limiter returned 429 after {i+1} test requests")
                break
            assert e.code==422, f"Unexpected HTTP {e.code}"
    else:
        raise AssertionError("No 429 after exceeding the configured limit")
    with urlopen("http://127.0.0.1:8000/health",timeout=10) as res:
        assert res.status==200
    print("PASS | Health endpoint remains available")
    print("Live test complete. Wait 60 seconds or restart the local server before chatting.")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    unit_tests()
    if args.live:
        live_test()
