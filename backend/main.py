from fastapi import UploadFile, File, Form

from backend.document_analyzer import analyze_document

from backend.pdf_extractor import MAX_FILE_SIZE
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path
from typing import Annotated, Literal
from backend.llm import generate_response
from backend.memory import resolve_question
from backend import chat_store
from backend.language import (
    answer_language, normalize_question, finalize_language, DISCLAIMERS
)

from contextlib import asynccontextmanager
from backend.retriever import close_retriever


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        close_retriever()


app = FastAPI(
    lifespan=lifespan,
    title="Nyaya AI",
    description="AI-powered Legal Intelligence Platform",
    version="1.0.0"
)

from backend.rate_limit import RateLimitMiddleware

from backend.request_guard import RequestGuardMiddleware

app.add_middleware(RequestGuardMiddleware)
from backend.performance import CapacityMiddleware
app.add_middleware(CapacityMiddleware)
app.add_middleware(RateLimitMiddleware)
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.browser_security import BrowserSecurityMiddleware

app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.add_middleware(BrowserSecurityMiddleware)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from backend.request_logging import (
    RequestLoggingMiddleware, service_failure, safe_pdf_error
)

app.add_middleware(RequestLoggingMiddleware)


@app.exception_handler(RequestValidationError)
async def private_validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"detail": "Invalid request parameters."},
        headers={"Cache-Control": "no-store"}
    )


# Locate the frontend directory

BASE_DIR = Path(__file__).resolve().parent.parent

FRONTEND_DIR = BASE_DIR / "frontend"


# Serve CSS and JavaScript files

app.mount(
    "/static",
    StaticFiles(directory=str(FRONTEND_DIR)),
    name="static"
)


# Request validation

class LegalQuestion(BaseModel):

    question: str = Field(
        min_length=3,
        max_length=5000
    )
    # Optional, so older clients and the original evaluation still work.
    history: list[Annotated[str, Field(min_length=3, max_length=5000)]] = Field(
        default_factory=list,
        max_length=4
    )
    save_chat: bool = False
    language: Literal["auto", "en", "kn", "hi"] = "auto"
    chat_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class HistoryPreference(BaseModel):
    enabled: bool


def browser_owner(request):
    return chat_store.owner_from_token(request.cookies.get(chat_store.OWNER_COOKIE))


def saving_enabled(request):
    return bool(browser_owner(request) and
                request.cookies.get(chat_store.SAVE_COOKIE) == "1")


def check_origin(request):
    # Browser mutations are accepted only from the application origin.
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Origin not allowed")


@app.get("/chats")
def saved_chats(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    owner = browser_owner(request)
    return {"enabled": saving_enabled(request),
            "chats": chat_store.list_chats(owner) if owner else []}


@app.post("/chats/preferences")
def set_history_preference(preference: HistoryPreference,
                           request: Request, response: Response):
    check_origin(request)
    response.headers["Cache-Control"] = "no-store"
    if preference.enabled and not browser_owner(request):
        response.set_cookie(chat_store.OWNER_COOKIE, chat_store.new_owner_token(),
                            max_age=30 * 24 * 60 * 60, httponly=True, samesite="strict")
    response.set_cookie(chat_store.SAVE_COOKIE, "1" if preference.enabled else "0",
                        max_age=30 * 24 * 60 * 60, httponly=True, samesite="strict")
    return {"enabled": preference.enabled}


@app.get("/chats/{chat_id}")
def read_chat(chat_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    owner = browser_owner(request)
    chat = chat_store.get_chat(owner, chat_id) if owner else None
    if not chat:
        raise HTTPException(status_code=404, detail="Saved conversation not found")
    return chat


@app.delete("/chats/{chat_id}")
def remove_chat(chat_id: str, request: Request):
    check_origin(request)
    owner = browser_owner(request)
    if not owner or not chat_store.delete_chat(owner, chat_id):
        raise HTTPException(status_code=404, detail="Saved conversation not found")
    return {"deleted": True}


# Display the website

@app.get("/", include_in_schema=False)
def home():

    return FileResponse(
        str(FRONTEND_DIR / "index.html")
    )


# Backend health check

@app.get("/health")
def health_check():

    return {"status": "healthy"}


LEGAL_PDF_DIR = BASE_DIR / "data" / "raw"

ALLOWED_PDFS = {
    "karnataka_land_reforms_1961.pdf",
    "karnataka_rent_1999.pdf",
    "karnataka_shops_1961.pdf"
}


@app.get("/documents/{filename}")
def get_legal_document(filename: str):

    if filename not in ALLOWED_PDFS:
        raise HTTPException(
            status_code=404,
            detail="Document not found"
        )

    file_path = LEGAL_PDF_DIR / filename

    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="PDF file not found"
        )

    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "inline"
        }
    )



# AI chatbot endpoint

@app.post("/ask")
def ask_question(request: LegalQuestion, http_request: Request, response: Response):

    response.headers["Cache-Control"] = "no-store"
    owner = browser_owner(http_request)
    history = request.history
    if request.save_chat:
        check_origin(http_request)
        if not saving_enabled(http_request):
            raise HTTPException(status_code=403, detail="Enable saved chats first")
        if request.chat_id:
            chat = chat_store.get_chat(owner, request.chat_id)
            if chat is None:
                raise HTTPException(status_code=404, detail="Saved conversation not found")
            history = chat["history"]
    elif request.chat_id:
        raise HTTPException(status_code=400, detail="chat_id requires save_chat")

    phase = "language detection"
    try:


        language = answer_language(request.question, request.language)
        phase = "query translation"
        english_question = normalize_question(request.question)
        phase = "conversation resolution"
        resolved_question = resolve_question(english_question, history)
        phase = "retrieval and answer generation"
        answer,sources = generate_response(
            english_question,
            retrieval_question=resolved_question,
            language=language
        )
        phase = "answer validation"
        answer, sources = finalize_language(answer, sources, language)


        result = {
            "question": request.question,
            "resolved_question": resolved_question,
            "answer": answer,
            "sources": sources,
            "language": language,
            "disclaimer": DISCLAIMERS[language]
        }
        if request.save_chat:
            phase = "chat persistence"
            try:
                result["chat_id"] = chat_store.save_turn(
                    owner, request.chat_id, request.question,
                    resolved_question, answer, sources
                )
            except LookupError:
                raise HTTPException(status_code=404, detail="Saved conversation not found")
        return result

    except HTTPException:
        raise
    except Exception as e:

        error_name = type(e).__name__
        upstream_status = getattr(e, "status_code", None)
        service_failure(e, phase)

        if upstream_status == 429:
            raise HTTPException(
                status_code=429,
                detail="AI provider rate limit reached. Please wait and try again.",
            )
        if error_name == "APITimeoutError":
            raise HTTPException(status_code=504, detail="AI provider timed out. Please try again.")

        raise HTTPException(
            status_code=502,
            detail="AI service is temporarily unavailable. Please try again."
        )
# Legal document analysis endpoint

@app.post("/analyze-document")
def analyze_uploaded_document(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    operation: Literal[
        "summary", "clauses", "question"
    ] = Form("summary"),
    question: str = Form(""),
    language: Literal["auto", "en", "kn", "hi"] = Form("auto"),
    consent: bool = Form(...)
):

    check_origin(request)

    response.headers["Cache-Control"] = "no-store"

    if not consent:
        raise HTTPException(
            status_code=400,
            detail="Consent is required to send document text to the AI provider."
        )

    if not file.filename or not file.filename.lower().endswith(".pdf"):

        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported."
        )

    try:

        file_bytes = file.file.read(MAX_FILE_SIZE + 1)

        if len(file_bytes) > MAX_FILE_SIZE:

            raise HTTPException(
                status_code=413,
                detail="PDF file must not exceed 5 MB."
            )

        result = analyze_document(
            file_bytes=file_bytes,
            operation=operation,
            question=question,
            language=language
        )

        result["filename"] = file.filename

        return result

    except HTTPException:
        raise

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=safe_pdf_error(error)
        )

    except Exception as error:

        service_failure(error, "document analysis")

        if getattr(error, "status_code", None) == 429:

            raise HTTPException(
                status_code=429,
                detail="AI provider rate limit reached. Please try again later."
            )

        if type(error).__name__ == "APITimeoutError":

            raise HTTPException(
                status_code=504,
                detail="AI provider timed out. Please try again."
            )

        raise HTTPException(
            status_code=502,
            detail="Unable to analyze the document. Please try again."
        )

    finally:
        file.file.close()
        
@app.get("/document-analysis", include_in_schema=False)
def document_analysis_page():

    return FileResponse(
        str(FRONTEND_DIR / "document-analysis.html")
    )       