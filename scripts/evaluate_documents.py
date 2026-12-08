"""Stage 10 final checks. Run against the local Nyaya AI server with a fictional PDF."""
import argparse
import json
import re
import sys
import time
import unicodedata
import uuid
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

BASE = "http://127.0.0.1:8000"
MAX_SIZE = 5 * 1024 * 1024

def http(path, data=None, headers=None):
    req = Request(BASE + path, data=data, headers=headers or {})
    try:
        with urlopen(req, timeout=155) as r:
            return r.status, r.headers, r.read()
    except HTTPError as e:
        return e.code, e.headers, e.read()

def upload(pdf, *, filename="sample_rental_agreement.pdf", operation="summary",
           question="", language="auto", consent="true"):
    boundary = "nyaya-" + uuid.uuid4().hex
    body = bytearray()
    for key, value in {"operation":operation, "question":question,
                       "language":language, "consent":consent}.items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode("utf-8"))
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/pdf\r\n\r\n'.encode("utf-8"))
    body.extend(pdf)
    body.extend(f"\r\n--{boundary}--\r\n".encode("ascii"))
    status, headers, raw = http("/analyze-document", bytes(body),
        {"Content-Type":f"multipart/form-data; boundary={boundary}"})
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        payload = {}
    return status, headers, payload

def require(ok, detail):
    if not ok:
        raise AssertionError(detail)

def digits(text):
    result = ""
    for c in text:
        try:
            result += str(unicodedata.decimal(c))
        except ValueError:
            result += c
    return result.replace(",", "").replace("\u202f", "").replace("\xa0", "")

def script_present(text, lang):
    if lang == "en":
        return bool(re.search(r"[A-Za-z]{3,}",text))
    low, high = ("\u0c80","\u0cff") if lang == "kn" else ("\u0900","\u097f")
    return sum(low <= c <= high and unicodedata.category(c).startswith("L") for c in text) >= 5

def check_answer(result, lang, operation, expected=(), pages=None, abstain=False):
    status, headers, payload = result
    require(status == 200, f"HTTP {status}: {payload.get('detail', 'Unexpected response')}")
    require("no-store" in headers.get("Cache-Control",""), "No-store header missing")
    require(payload.get("operation") == operation, "Wrong operation")
    require(payload.get("language") == lang, f"Wrong language field: {payload.get('language')}")
    require(payload.get("total_pages") == 2, "Expected two PDF pages")
    require(payload.get("missing_pages") == [], "Missing-readable-text pages")
    require(bool(payload.get("disclaimer")), "Disclaimer missing")
    answer = payload.get("answer", "")
    require(isinstance(answer,str) and answer.strip(), "Empty answer")
    require(script_present(answer,lang), "Expected language script not found")
    sources = payload.get("sources")
    require(isinstance(sources,list), "Sources missing")
    refs = {int(n) for n in re.findall(r"\[(\d+)\]",answer)}
    if abstain:
        require(not sources and not refs, "Abstention must not cite sources")
        require("नहीं" in answer or "नही" in answer, "Expected a Hindi unavailable-information message")
        return
    require(bool(refs) and refs.issubset({1,2}), "Missing or out-of-range page citations")
    require(all(isinstance(s,dict) and s.get("page")==s.get("citation") for s in sources), "Page/citation mismatch")
    require(refs == {s["page"] for s in sources}, "Answer citations and source list differ")
    if pages is not None:
        require(set(pages).issubset(refs), f"Expected cited pages {pages}")
    for value in expected:
        require(value in digits(answer), f"Expected value {value} not found")
    return

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--pdf",type=Path,default=Path.home()/"Downloads"/"sample_rental_agreement.pdf")
    parser.add_argument("--delay",type=float,default=8.0,help="Seconds between live Groq calls")
    args=parser.parse_args()
    if not args.pdf.is_file():
        parser.error(f"Sample PDF not found: {args.pdf}. Pass --pdf with the correct path.")
    pdf=args.pdf.read_bytes()
    if not pdf.startswith(b"%PDF-") or not 0<len(pdf)<=MAX_SIZE:
        parser.error("Use the original fictional two-page rental agreement.")
    print("NYAYA AI - STAGE 10 FINAL EVALUATION",flush=True)
    print("Uses the fictional sample only. Live tests call Groq.",flush=True)
    results=[]
    def run(name,fn):
        t=time.monotonic()
        try:
            fn()
            results.append(True)
            print(f"PASS | {name} | {time.monotonic()-t:.1f}s",flush=True)
        except Exception as e:
            results.append(False)
            print(f"FAIL | {name} | {e}",flush=True)
    def health():
        status,_,raw=http("/health")
        require(status==200 and json.loads(raw).get("status")=="healthy","Health endpoint not healthy")
    def page():
        status,_,raw=http("/document-analysis")
        require(status==200 and b'id="language"' in raw and b'id="analysis-form"' in raw,"Document frontend not updated")
    def chatbot():
        status,_,raw=http("/")
        require(status==200 and b'id="chat-form"' in raw,"Existing chatbot frontend unavailable")
    run("Backend health",health)
    if not results[-1]:
        print("Start FastAPI before running this script.")
        return 1
    run("Document frontend and language selector",page)
    run("Existing chatbot frontend",chatbot)
    def reject(expected_status,**kw):
        status,_,payload=upload(**kw)
        require(status==expected_status, f"Expected HTTP {expected_status}, got {status}: {payload.get('detail')}")
    run("Consent required",lambda:reject(400,pdf=pdf,consent="false"))
    run("Non-PDF extension rejected",lambda:reject(400,pdf=b"not a PDF",filename="sample.txt"))
    run("Invalid PDF content rejected",lambda:reject(400,pdf=b"not a PDF"))
    run("Empty PDF rejected",lambda:reject(400,pdf=b""))
    run("Oversized PDF rejected",lambda:reject(413,pdf=b"%PDF-"+b"x"*MAX_SIZE))
    run("Question required in question mode",lambda:reject(400,pdf=pdf,operation="question",question=""))
    run("Unsupported language rejected",lambda:reject(422,pdf=pdf,language="xx"))
    run("Unsupported operation rejected",lambda:reject(422,pdf=pdf,operation="invalid"))

    cases=[
        ("English summary",dict(operation="summary",language="en"),"en",("15000","60000"),[1,2],False),
        ("Important clauses",dict(operation="clauses",language="en"),"en",("15000","60000"),[1,2],False),
        ("English question",dict(operation="question",question="What is the security deposit amount?",language="en"),"en",("60000",),[1],False),
        ("Kannada automatic output",dict(operation="question",question="ಮಾಸಿಕ ಬಾಡಿಗೆ ಎಷ್ಟು?",language="auto"),"kn",("15000",),[1],False),
        ("Hindi automatic output",dict(operation="question",question="मासिक किराया कितना है?",language="auto"),"hi",("15000",),[1],False),
        ("English question, Kannada answer",dict(operation="question",question="What is the early termination notice period?",language="kn"),"kn",("30",),[2],False),
        ("Missing information abstains in Hindi",dict(operation="question",question="Are pets allowed in the apartment?",language="hi"),"hi",(),None,True),
    ]
    for i,(name,kw,lang,expected,pages,abstain) in enumerate(cases):
        if i:
            time.sleep(max(0,args.delay))
        run(name,lambda kw=kw,lang=lang,expected=expected,pages=pages,abstain=abstain:
            check_answer(upload(pdf,**kw),lang,kw["operation"],expected,pages,abstain))
    print(f"\nStage 10 final evaluation: {sum(results)}/{len(results)} checks passed",flush=True)
    print("These checks do not establish legal accuracy. Review claims against the original PDF.",flush=True)
    return 0 if all(results) else 1

if __name__=="__main__":
    sys.exit(main())
