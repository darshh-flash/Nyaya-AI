"""Capacity tests and optional offline Qdrant retrieval benchmark."""
import argparse
import asyncio
import importlib.util
import sys
import time
import types
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from backend.performance import CapacityLimiter, CapacityMiddleware

async def unit_capacity():
    lim=CapacityLimiter()
    assert lim.acquire("/analyze-document")
    assert not lim.acquire("/analyze-document")
    print("PASS | One simultaneous PDF analysis")
    assert lim.acquire("/ask")
    assert not lim.acquire("/ask")
    print("PASS | Two simultaneous AI requests maximum")
    lim.release("/ask")
    lim.release("/analyze-document")
    assert lim.active==0 and lim.uploads==0
    print("PASS | Slots released correctly")

    active=asyncio.Event()
    unblock=asyncio.Event()
    sent=[]
    async def app(scope,receive,send):
        active.set()
        await unblock.wait()
    async def receive():raise AssertionError("Body must not be read")
    async def send(msg):sent.append(msg)
    middleware=CapacityMiddleware(app,CapacityLimiter(1,1))
    scope={"type":"http","method":"POST","path":"/ask"}
    task=asyncio.create_task(middleware(scope,receive,send))
    await active.wait()
    await middleware(scope,receive,send)
    assert sent[0]["status"]==503 and dict(sent[0]["headers"])[b"retry-after"]
    print("PASS | Overloaded request returns HTTP 503")
    unblock.set()
    await task
    assert middleware.limiter.active==0
    async def broken(scope,receive,send):raise RuntimeError("simulated failure")
    middleware=CapacityMiddleware(broken)
    try:await middleware(scope,receive,send)
    except RuntimeError:pass
    else:raise AssertionError("Expected error")
    assert middleware.limiter.active==0
    print("PASS | Capacity restored after downstream error")
    forwarded=[]
    async def lightweight(scope,receive,send):forwarded.append(scope["path"])
    middleware=CapacityMiddleware(lightweight,CapacityLimiter(0,0))
    await middleware({"type":"http","method":"GET","path":"/health"},receive,send)
    assert forwarded==["/health"]
    print("PASS | Health checks bypass capacity limit")

def unit_retriever():
    instances=[]
    class MockClient:
        def __init__(self,**kw):
            assert kw["force_disable_check_same_thread"] is True
            self.closed=False;instances.append(self)
        def query_points(self,**kw):
            assert not self.closed
            return types.SimpleNamespace(points=[types.SimpleNamespace(
                payload={"document":"Test","filename":"karnataka_rent_1999.pdf",
                         "page":26,"chunk_number":1,"text":"sample"},score=.7)])
        def close(self):self.closed=True
    fake=types.ModuleType("qdrant_client")
    fake.QdrantClient=MockClient
    fake.models=types.SimpleNamespace(**{
        name: (lambda **kw:kw) for name in ("FieldCondition","MatchValue","Range","Filter","Document")})
    with patch.dict(sys.modules,{"qdrant_client":fake}):
        spec=importlib.util.spec_from_file_location("_mock_retriever",ROOT/"backend/retriever.py")
        mod=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        a=mod.retrieve_documents("Karnataka Rent Act Section 27")
        b=mod.retrieve_documents("Karnataka Rent Act Section 27")
        assert len(instances)==1 and a==b and a[0]["page"]==26
        print("PASS | Persistent client reused with stable results")
        mod.close_retriever()
        assert instances[0].closed and mod._CLIENT is None
        print("PASS | Retrieval client closes on shutdown")
        mod.close_retriever()
        mod.retrieve_documents("Karnataka Rent Act Section 27")
        assert len(instances)==2
        mod.close_retriever()
        print("PASS | Client can reopen safely")

def benchmark():
    from backend.retriever import retrieve_documents,close_retriever
    question="Under the Karnataka Rent Act, what are the grounds for eviction of a tenant?"
    print("OFFLINE RETRIEVAL BENCHMARK (FastAPI must be stopped)")
    timings=[]
    first=None
    try:
        for i in range(3):
            start=time.perf_counter()
            docs=retrieve_documents(question,limit=8)
            elapsed=time.perf_counter()-start
            assert docs,"No retrieved documents"
            fingerprint=[(d["filename"],d["page"],d["text"]) for d in docs]
            if first is None:first=fingerprint
            else:assert fingerprint==first,"Retrieval changed across repeated queries"
            timings.append(elapsed)
            print(f"Run {i+1}: {elapsed:.3f}s | {len(docs)} results")
        print(f"Cold retrieval: {timings[0]:.3f}s")
        print(f"Warm mean: {sum(timings[1:])/2:.3f}s")
        print("PASS | Actual repeated retrieval returns consistent documents")
        print("Timings are measurements, not an improvement guarantee.")
    finally:close_retriever()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--retrieval",action="store_true")
    args=parser.parse_args()
    asyncio.run(unit_capacity())
    unit_retriever()
    print("Unit evaluation: 9/9 checks passed")
    if args.retrieval:benchmark()
