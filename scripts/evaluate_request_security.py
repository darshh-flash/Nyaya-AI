"""Request-body and PDF protection checks. No Groq calls."""
import argparse
import asyncio
import sys
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.request_guard import RequestGuardMiddleware, BODY_LIMITS
from backend.pdf_extractor import extract_pdf_text, MAX_FILE_SIZE

def require(condition, message):
    if not condition:
        raise AssertionError(message)

async def guard_case(headers, chunks, expected, path="/ask", method="POST", expected_body=None):
    sent=[]
    forwarded=[]
    async def downstream(scope, receive, send):
        forwarded.append(True)
        if expected_body is not None:
            msg=await receive()
            require(msg["body"]==expected_body,"Body replay mismatch")
        await send({"type":"http.response.start","status":200,"headers":[]})
        await send({"type":"http.response.body","body":b"ok"})
    async def receive():
        if not chunks:
            raise AssertionError("Unexpected read")
        return chunks.pop(0)
    async def send(msg):
        sent.append(msg)
    scope={"type":"http","method":method,"path":path,"headers":headers}
    await RequestGuardMiddleware(downstream)(scope,receive,send)
    require(sent[0]["status"]==expected,f"Expected {expected}, got {sent[0]['status']}")
    require(bool(forwarded)==(expected==200),"Unexpected downstream execution")

async def test_guard():
    json_header=[(b"content-type",b"application/json")]
    limit=BODY_LIMITS["/ask"][0]
    await guard_case(json_header+[(b"content-length",str(limit+1).encode())],[],413)
    print("PASS | Oversized Content-Length rejected before reading")
    await guard_case(json_header,[{"type":"http.request","body":b"x"*limit,"more_body":True},{"type":"http.request","body":b"x","more_body":False}],413)
    print("PASS | Oversized streamed body rejected")
    await guard_case([(b"content-type",b"text/plain")],[],415)
    print("PASS | Unsupported content type rejected")
    await guard_case(json_header+[(b"content-encoding",b"gzip")],[],415)
    print("PASS | Compressed request bodies rejected")
    await guard_case(json_header+[(b"content-length",b"5"),(b"content-length",b"6")],[],400)
    print("PASS | Duplicate Content-Length rejected")
    await guard_case(json_header+[(b"content-length",b"3")],[{"type":"http.request","body":b"{}","more_body":False}],400)
    print("PASS | Mismatched Content-Length rejected")
    await guard_case(json_header,[{"type":"http.request","body":b"{","more_body":True},{"type":"http.request","body":b"}","more_body":False}],200,expected_body=b"{}")
    print("PASS | Valid chunked body forwarded unchanged")
    await guard_case([],[],200,path="/health",method="GET")
    print("PASS | Health endpoint unaffected")

def pdf_reject(data,label):
    try:extract_pdf_text(data)
    except ValueError:print("PASS | "+label)
    else:raise AssertionError("Accepted invalid PDF: "+label)

def make_pdf(pages,password=None):
    from pypdf import PdfWriter
    writer=PdfWriter()
    for _ in range(pages):writer.add_blank_page(width=100,height=100)
    if password:writer.encrypt(password)
    buf=BytesIO();writer.write(buf);return buf.getvalue()

def test_pdf(sample):
    result=extract_pdf_text(sample.read_bytes())
    require(result["total_pages"]==2 and not result["missing_pages"],"Sample PDF extraction failed")
    print("PASS | Fictional sample extracted in worker")
    pdf_reject(b"not PDF","Invalid PDF signature rejected")
    pdf_reject(b"%PDF-1.7\nnot a real PDF","Malformed PDF rejected safely")
    pdf_reject(b"%PDF-"+b"x"*MAX_FILE_SIZE,"Oversized PDF rejected")
    pdf_reject(make_pdf(1,"test-password"),"Encrypted PDF rejected")
    pdf_reject(make_pdf(16),"Excessive page count rejected")
    pdf_reject(make_pdf(1),"PDF without readable text rejected")
    import subprocess
    with patch("backend.pdf_extractor.subprocess.run",side_effect=subprocess.TimeoutExpired("worker",15)):
        pdf_reject(sample.read_bytes(),"Worker timeout rejected")
    print("Unit evaluation: 16/16 checks passed")

def live():
    def request(path,body,content_type,expected,extra=None):
        headers={"Content-Type":content_type}
        headers.update(extra or {})
        req=Request("http://127.0.0.1:8000"+path,data=body,headers=headers)
        try:
            with urlopen(req,timeout=10) as res:status=res.status
        except HTTPError as e:status=e.code
        require(status==expected,f"{path}: expected HTTP {expected}, got {status}")
    request("/ask",b"x"*(BODY_LIMITS["/ask"][0]+1),"application/json",413)
    print("PASS | Live oversized JSON rejected")
    request("/ask",b"{}", "text/plain",415)
    print("PASS | Live unsupported content type rejected")
    request("/ask",b"{}", "application/json",415,{"Content-Encoding":"gzip"})
    print("PASS | Live compressed request rejected")
    request("/analyze-document",b"x"*(BODY_LIMITS["/analyze-document"][0]+1),"multipart/form-data; boundary=test",413)
    print("PASS | Live oversized upload rejected")
    request("/ask",b"{}", "application/json",422)
    print("PASS | Live valid-size request reaches validation")
    print("Live evaluation: 5/5 checks passed")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--pdf",type=Path,default=Path.home()/"Downloads"/"sample_rental_agreement.pdf")
    args=parser.parse_args()
    asyncio.run(test_guard())
    test_pdf(args.pdf)
    if args.live:live()
