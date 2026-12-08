"""Stage 11 final validation. Does not call Groq or expose environment values."""
import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
PLACEHOLDER="your_groq_api_key_here"
REQUIRED={
    "fastapi","uvicorn","groq","python-dotenv","qdrant-client",
    "fastembed","pypdf","python-multipart"
}

def env_values(path):
    values={}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line=line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key,value=line.split("=",1)
            values[key.strip()]=value.strip().strip('"').strip("'")
    return values

def config():
    real=env_values(ROOT/".env")
    example=env_values(ROOT/".env.example")
    actual=real.get("GROQ_API_KEY","")
    sample=example.get("GROQ_API_KEY","")
    if not actual or actual==PLACEHOLDER:
        raise AssertionError("Actual Groq configuration is missing.")
    if sample!=PLACEHOLDER or sample==actual:
        raise AssertionError("Unsafe .env.example: replace GROQ_API_KEY with the literal placeholder.")
    if example.get("GROQ_MODEL")!="openai/gpt-oss-120b":
        raise AssertionError("Expected model example is missing.")
    ignore={line.strip() for line in (ROOT/".gitignore").read_text(encoding="utf-8-sig").splitlines()}
    for item in (".env",".env.*","!.env.example","venv/","*.pyc","*.sqlite3","*.sqlite3-*","data/vector_db/","data/raw/"):
        if item not in ignore:
            raise AssertionError("A required .gitignore rule is missing: "+item)

def requirements():
    names=set()
    for line in (ROOT/"requirements.txt").read_text(encoding="utf-8-sig").splitlines():
        line=line.strip()
        if not line or line.startswith("#"):
            continue
        match=re.match(r"^([A-Za-z0-9_.-]+)==[^\s]+$",line)
        if not match:
            raise AssertionError("Dependency list contains a non-pinned or local/URL requirement; review privately.")
        names.add(re.sub(r"[-_.]+","-",match.group(1).lower()))
    missing=REQUIRED-names
    if missing:
        raise AssertionError("Missing required dependency names: "+", ".join(sorted(missing)))

def run_script(name,live):
    path=ROOT/"scripts"/name
    if not path.is_file():
        raise AssertionError("Missing evaluation script: "+name)
    cmd=[sys.executable,str(path)]
    if live:
        cmd.append("--live")
    result=subprocess.run(cmd,cwd=ROOT,timeout=240)
    if result.returncode:
        raise AssertionError("Evaluation script exited with code "+str(result.returncode))

def pip_check():
    result=subprocess.run([sys.executable,"-m","pip","check"],cwd=ROOT,timeout=60)
    if result.returncode:
        raise AssertionError("Dependency conflicts detected; see pip check output.")

def git_check():
    if not shutil.which("git"):
        print("SKIP | Git not installed; verify before publishing.")
        return
    try:
        result=subprocess.run(["git","rev-parse","--is-inside-work-tree"],cwd=ROOT,
            capture_output=True,text=True,timeout=10)
        if result.returncode or result.stdout.strip()!="true":
            print("SKIP | No accessible Git repository; verify before publishing.")
            return
        tracked=subprocess.run(["git","ls-files","-z"],cwd=ROOT,capture_output=True,timeout=10)
        if tracked.returncode:
            print("SKIP | Could not inspect tracked files; verify before publishing.")
            return
        paths=tracked.stdout.decode("utf-8","replace").split("\0")
        for path in paths:
            path=path.replace("\\","/").lower()
            name=path.rsplit("/",1)[-1]
            if ((name==".env" or name.startswith(".env.")) and name!=".env.example"
                or path.startswith(("venv/",".venv/","data/vector_db/","data/raw/","data/processed/","uploads/"))
                or re.search(r"\.(?:db|sqlite|sqlite3)(?:-.*)?$",name)):
                raise AssertionError("Sensitive or local data is tracked in Git. Review tracked files privately.")
        print("PASS | No tracked sensitive/local paths detected")
    except (OSError,subprocess.TimeoutExpired):
        print("SKIP | Git audit unavailable; verify before publishing.")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true",help="Also run local API verification; start/restart FastAPI first.")
    args=parser.parse_args()
    print("NYAYA AI - STAGE 11 FINAL EVALUATION",flush=True)
    print("No Groq calls. Rate-limit test runs last.",flush=True)
    results=[]
    def check(name,fn):
        print("\n--- "+name+" ---",flush=True)
        try:fn();results.append(True);print("PASS | "+name,flush=True)
        except Exception as exc:results.append(False);print("FAIL | "+name+" | "+str(exc),flush=True)
    check("Secret configuration and ignore rules",config)
    check("Pinned required dependencies",requirements)
    check("Installed dependency consistency",pip_check)
    # If Git is not initialized this is explicitly deferred rather than counted as passed.
    try:git_check()
    except AssertionError as exc:
        print("FAIL | Git tracked-file audit | "+str(exc))
        results.append(False)
    check("Request and PDF security",lambda:run_script("evaluate_request_security.py",args.live))
    check("Browser security",lambda:run_script("evaluate_browser_security.py",args.live))
    check("Performance and capacity",lambda:run_script("evaluate_performance.py",False))
    check("Privacy-safe logging",lambda:run_script("evaluate_logging.py",args.live))
    check("Rate limiting",lambda:run_script("evaluate_rate_limit.py",args.live))
    print(f"\nStage 11 final evaluation: {sum(results)}/{len(results)} groups passed",flush=True)
    if args.live:
        print("Wait 60 seconds or restart FastAPI after the final rate-limit test.")
    print("Automated tests do not establish production security; deployment controls remain pending.")
    return 0 if all(results) else 1

if __name__=="__main__":
    sys.exit(main())
