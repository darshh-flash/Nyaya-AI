"""Bounded PDF extraction in a child process. No PDF is persisted by this module."""
import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_PAGES = 15
MAX_TEXT_LENGTH = 28000
EXTRACTION_TIMEOUT = 15.0
BASE_DIR = Path(__file__).resolve().parent.parent


def _check_file(data):
    if not data:
        raise ValueError("The uploaded file is empty.")
    if len(data) > MAX_FILE_SIZE:
        raise ValueError("PDF size must not exceed 5 MB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF file.")


def _extract_in_worker(data):
    from pypdf import PdfReader

    _check_file(data)
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs are not supported.")
        count = len(reader.pages)
        if count < 1 or count > MAX_PAGES:
            raise ValueError("PDF must contain between 1 and 15 pages.")

        extracted = []
        missing = []
        total_chars = 0
        for index, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                missing.append(index)
                continue
            total_chars += len(text)
            if total_chars > MAX_TEXT_LENGTH:
                raise ValueError("PDF extracted text is too long. Upload a shorter document.")
            extracted.append({"page": index, "text": text})
        if not extracted:
            raise ValueError("No readable text found. Scanned PDFs may require OCR.")
        return {"total_pages": count, "extracted_pages": extracted, "missing_pages": missing}
    except ValueError as exc:
        # Never include parser messages or document text in the API error.
        safe = (
            "Password-protected PDFs are not supported.",
            "PDF must contain between 1 and 15 pages.",
            "PDF extracted text is too long. Upload a shorter document.",
            "No readable text found. Scanned PDFs may require OCR.",
        )
        if str(exc) in safe:
            raise
        raise ValueError("Unable to read the PDF.") from None
    except Exception:
        raise ValueError("Unable to read the PDF.") from None


def extract_pdf_text(file_bytes: bytes):
    _check_file(file_bytes)
    # Do not pass the Groq credential to the extraction worker.
    env = os.environ.copy()
    env.pop("GROQ_API_KEY", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    options = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        process = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker"],
            input=file_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=EXTRACTION_TIMEOUT,
            cwd=BASE_DIR,
            env=env,
            **options,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("PDF extraction timed out.") from None
    except OSError:
        raise RuntimeError("PDF extraction worker could not start.") from None
    try:
        payload = json.loads(process.stdout.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError()
    except (UnicodeError, ValueError):
        raise ValueError("Unable to read the PDF safely.") from None

    if process.returncode != 0 or "error" in payload:
        message = payload.get("error")
        if not isinstance(message, str):
            message = "Unable to read the PDF safely."
        raise ValueError(message)
    return payload


def _worker_main():
    # POSIX deployment gets an address-space ceiling in addition to a timeout.
    # Windows has no portable resource.RLIMIT_AS; use external isolation for public deployment.
    if os.name == "posix":
        try:
            import resource
            ceiling = 512 * 1024 * 1024
            current = resource.getrlimit(resource.RLIMIT_AS)[1]
            if current != resource.RLIM_INFINITY:
                ceiling = min(ceiling, current)
            resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
        except (ImportError, AttributeError, OSError, ValueError):
            pass
    try:
        data = sys.stdin.buffer.read(MAX_FILE_SIZE + 1)
        payload = _extract_in_worker(data)
        print(json.dumps(payload, ensure_ascii=True))
        return 0
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True))
        return 1
    except Exception:
        print(json.dumps({"error": "Unable to read the PDF safely."}))
        return 1


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    sys.exit(_worker_main())
