"""Audit the actual Git index before the first Nyaya AI commit.

No network access, no printing credentials or file contents, no Git changes.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
ALLOWED_ROOT={".gitignore",".env.example","README.md","requirements.txt"}
MAX_BLOB=2*1024*1024
REQUIRED={
    ".gitignore",".env.example","README.md","requirements.txt",
    "backend/main.py","backend/retriever.py","backend/document_analyzer.py",
    "frontend/index.html","frontend/document-analysis.html",
    "scripts/evaluate_stage11.py","scripts/audit_git_index.py",
}
PATTERNS=[
    re.compile(rb"gsk_[A-Za-z0-9_-]{20,}"),
    re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}"),
]

def git(*args):
    p=subprocess.run(["git",*args],cwd=ROOT,capture_output=True,timeout=30)
    if p.returncode:
        raise RuntimeError("Git command failed. Initialize Git and stage the project first.")
    return p.stdout

def allowed(path):
    if path in ALLOWED_ROOT:
        return True
    parts=path.split("/")
    if len(parts)!=2:
        return False
    directory,name=parts
    suffix=Path(name).suffix.lower()
    return ((directory in {"backend","scripts"} and suffix==".py")
            or (directory=="frontend" and suffix in {".html",".css",".js"}))

def active_key():
    path=ROOT/".env"
    if not path.is_file():
        return b""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line:
            k,v=line.split("=",1)
            if k.strip()=="GROQ_API_KEY":
                value=v.strip().strip('"').strip("'")
                error=value in ("","your_groq_api_key_here")
                return b"" if error else value.encode("utf-8")
    return b""

def main():
    print("NYAYA AI - PRE-COMMIT INDEX AUDIT")
    if git("rev-parse","--is-inside-work-tree").strip()!=b"true":
        raise RuntimeError("Run inside the initialized project Git repository.")
    key=active_key()
    if not key:
        raise RuntimeError("Configured Groq key not available for exact-match audit.")
    entries=git("ls-files","--stage","-z").split(b"\0")
    paths=set()
    problems=[]
    for entry in entries:
        if not entry:continue
        meta,raw=entry.split(b"\t",1)
        mode,oid,stage=meta.decode("ascii").split()
        path=raw.decode("utf-8","replace")
        paths.add(path)
        if not allowed(path):
            problems.append("Unapproved indexed path (inspect git status privately).")
            continue
        if mode not in ("100644","100755") or stage!="0":
            problems.append(f"Unexpected index mode or conflict: {path}")
            continue
        size=int(git("cat-file","-s",oid))
        if size>MAX_BLOB:
            problems.append(f"Unexpected large file: {path}")
            continue
        content=git("cat-file","blob",oid)
        if b"\0" in content:
            problems.append(f"Unexpected binary file: {path}")
            continue
        if key in content or any(pattern.search(content) for pattern in PATTERNS):
            problems.append(f"Possible secret in staged file: {path} (value withheld)")
        if path==".env.example":
            try:
                lines=content.decode("utf-8-sig").splitlines()
                expected=["GROQ_API_KEY=your_groq_api_key_here","GROQ_MODEL=openai/gpt-oss-120b"]
                if lines!=expected:
                    problems.append("Staged .env.example does not match the safe two-line template.")
            except UnicodeError:
                problems.append("Invalid example file encoding.")
    for missing in sorted(REQUIRED-paths):
        problems.append(f"Required file not staged: {missing}")
    if problems:
        for item in problems:print("FAIL | "+item)
        print("INDEX AUDIT FAILED. Do not commit or push.")
        return 1
    # Earlier commits are not included in the index scan.
    history=subprocess.run(["git","rev-parse","--verify","HEAD"],cwd=ROOT,capture_output=True,timeout=10)
    if history.returncode==0:
        print("WARNING | Existing commits found. Audit prior history before publishing.")
    print("PASS | Actual configured key not found in indexed content")
    print("PASS | No matching common secret patterns")
    print("PASS | Only expected project source/configuration paths")
    print("PASS | Staged .env.example has placeholders only")
    print(f"INDEX AUDIT PASSED | {len(paths)} files checked")
    print("This is a targeted check, not a comprehensive secret scanner.")
    return 0

if __name__=="__main__":
    try:sys.exit(main())
    except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired) as error:
        print("AUDIT ERROR | "+type(error).__name__+". Check Git setup and staged files.")
        sys.exit(1)
