"""Security-header and origin verification checks. No Groq calls."""
import argparse
import asyncio
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.browser_security import BrowserSecurityMiddleware, APP_CSP, DOCS_CSP

def check_headers(headers, docs=False):
    expected={
        "x-content-type-options":"nosniff",
        "x-frame-options":"DENY",
        "referrer-policy":"no-referrer",
        "x-xss-protection":"0",
    }
    for k,v in expected.items():
        assert headers.get(k)==v, f"Missing or incorrect {k}"
    csp=headers.get("content-security-policy","")
    assert "frame-ancestors 'none'" in csp
    script=next(x for x in csp.split(";") if x.strip().startswith("script-src"))
    assert ("'unsafe-inline'" in script)==docs
    assert "camera=()" in headers.get("permissions-policy","")

async def simulate(method,path,extra,expected,docs=False):
    output=[]; forwarded=[]
    async def downstream(scope,receive,send):
        forwarded.append(True)
        await send({"type":"http.response.start","status":200,"headers":[]})
        await send({"type":"http.response.body","body":b"test"})
    async def send(msg):output.append(msg)
    async def receive():raise AssertionError("No body should be needed")
    scope={"type":"http","method":method,"path":path,"scheme":"http",
           "headers":[(b"host",b"127.0.0.1:8000")]+extra}
    await BrowserSecurityMiddleware(downstream)(scope,receive,send)
    assert output[0]["status"]==expected
    assert bool(forwarded)==(expected==200)
    headers={k.decode():v.decode() for k,v in output[0]["headers"]}
    check_headers(headers,docs)
    if method=="POST" or path.startswith("/chats"):
        assert headers.get("cache-control")=="no-store"
    return headers

async def unit_tests():
    await simulate("GET","/",[],200)
    print("PASS | Application security headers and CSP")
    await simulate("GET","/docs",[],200,True)
    print("PASS | Development docs have separate CSP")
    await simulate("POST","/ask",[(b"origin",b"http://127.0.0.1:8000"),(b"sec-fetch-site",b"same-origin")],200)
    print("PASS | Same-origin browser request allowed")
    await simulate("POST","/ask",[(b"origin",b"https://evil.example")],403)
    print("PASS | Cross-origin request rejected")
    await simulate("POST","/analyze-document",[(b"sec-fetch-site",b"cross-site")],403)
    print("PASS | Cross-site upload rejected")
    await simulate("POST","/ask",[(b"origin",b"null")],403)
    print("PASS | Null origin rejected")
    await simulate("POST","/ask",[],200)
    print("PASS | Local non-browser clients remain compatible")
    await simulate("GET","/chats/example",[],200)
    print("PASS | Chat history responses not cached")
    print("Unit evaluation: 8/8 checks passed")

def get(path,body=None,headers=None):
    req=Request("http://127.0.0.1:8000"+path,data=body,headers=headers or {})
    try:
        with urlopen(req,timeout=10) as r:return r.status,{k.lower():v for k,v in r.headers.items()},r.read()
    except HTTPError as e:return e.code,{k.lower():v for k,v in e.headers.items()},e.read()

def live():
    status,headers,body=get("/")
    assert status==200
    check_headers(headers)
    print("PASS | Live homepage security headers")
    status,headers,body=get("/document-analysis")
    assert status==200 and b'/static/document-analysis.js' in body and b'<script>' not in body
    check_headers(headers)
    print("PASS | Document page uses external script")
    status,headers,body=get("/static/document-analysis.js")
    assert status==200 and "javascript" in headers.get("content-type","")
    print("PASS | JavaScript served with correct MIME type")
    status,headers,_=get("/docs")
    assert status==200
    check_headers(headers,True)
    print("PASS | Swagger UI available")
    status,headers,_=get("/ask",b"{}",{"Content-Type":"application/json","Origin":"https://evil.example"})
    assert status==403
    check_headers(headers)
    print("PASS | Cross-origin POST blocked")
    status,_,_=get("/ask",b"{}",{"Content-Type":"application/json","Sec-Fetch-Site":"cross-site"})
    assert status==403
    print("PASS | Cross-site POST blocked")
    status,_,_=get("/ask",b"{}",{"Content-Type":"application/json","Origin":"http://127.0.0.1:8000"})
    assert status==422
    print("PASS | Same-origin request reaches input validation")
    status,_,_=get("/health",headers={"Host":"evil.example"})
    assert status==400
    print("PASS | Untrusted Host rejected")
    print("Live evaluation: 8/8 checks passed")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    asyncio.run(unit_tests())
    if args.live:live()
