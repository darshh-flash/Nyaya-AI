# Nyaya AI

**[Open Nyaya AI on Streamlit](https://darshan-nyaya-ai.streamlit.app/)**

Select **Browse the Acts** to search 668 passages from three Karnataka Acts by keyword and PDF page. Try “heritable” in the Land Reforms Act. If Streamlit is asleep, wake it and wait for the app to load.

The [Streamlit app](cloud/nyaya.py) uses the Python backend directly. Chat and PDF analysis require the host’s GROQ_API_KEY in Streamlit Secrets. Use only public sample documents. Questions and relevant text are sent to Groq. The FastAPI setup and deployment limitations below describe the separate local server.
### Retrieval-augmented legal information assistant

Nyaya AI is a Python and FastAPI prototype that helps users understand selected Karnataka legal documents. It combines document retrieval, page-level references, language routing and a Groq-hosted large language model. A separate document analysis feature summarizes uploaded PDFs, extracts key clauses and answers questions about the uploaded document.


## Features

- Retrieval-augmented generation (RAG) over selected Karnataka Acts.
- Page-level source citations and links to the indexed PDFs.
- English, Kannada and Hindi chatbot and document analysis, with automatic language detection.
- Follow-up questions using conversation context.
- Optional local SQLite conversation history with browser-scoped ownership.
- PDF summary, key-clause identification and document question answering.
- Explicit consent before uploaded document text is sent to Groq.
- Citation-format and language validation; abstention when supported information is unavailable.
- Local rate limiting, request-size validation, a time-limited PDF extraction worker, browser security headers, concurrency limits and privacy-conscious request logging.
- Automated evaluation scripts for application functionality and local security controls.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript |
| Backend | Python, FastAPI, Uvicorn |
| LLM | Groq, configured GPT-OSS model |
| Embeddings | FastEmbed, BAAI/bge-small-en-v1.5 |
| Vector store | Qdrant local mode |
| PDF processing | pypdf |
| Optional chat persistence | SQLite |
| Configuration | python-dotenv |
| Testing | Python evaluation scripts and FastAPI Swagger UI |

## Architecture

```mermaid
flowchart TD
    U[Browser] --> A[FastAPI and request protections]
    A --> R[RAG chatbot]
    A --> D[PDF document analysis]
    R --> Q[Qdrant legal index]
    Q --> R
    R --> G[Groq LLM]
    D --> P[PDF extraction worker]
    P --> D
    D --> G
    G --> V[Response and citation validation]
    V --> U
    R -. optional history .-> S[(SQLite)]
```

The chatbot retrieves relevant indexed excerpts, constructs a grounded prompt, and validates the returned citations. The PDF analysis route analyzes only the uploaded document; it does not add uploaded PDFs to the legal index.

Citation validation checks identifiers and available PDF pages. It is not proof that the cited text supports every claim.

## Project structure

```text
Nyaya-AI/
├── backend/
│   ├── main.py
│   ├── retriever.py
│   ├── llm.py
│   ├── language.py
│   ├── memory.py
│   ├── chat_store.py
│   ├── pdf_extractor.py
│   ├── document_analyzer.py
│   ├── rate_limit.py
│   ├── request_guard.py
│   ├── browser_security.py
│   ├── performance.py
│   └── request_logging.py
├── frontend/
│   ├── index.html
│   ├── style.css
│   ├── script.js
│   ├── document-analysis.html
│   └── document-analysis.js
├── scripts/
│   ├── prepare_dataset.py
│   ├── build_vector_db.py
│   └── evaluate_*.py
├── data/
│   ├── raw/                 # source PDFs (local)
│   ├── processed/           # extracted and chunked text (local)
│   └── vector_db/           # generated local Qdrant index
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

The raw datasets, generated index, virtual environment, actual credentials and local chat database are intentionally excluded from version control.

## Local setup (Windows PowerShell)

The original development environment uses Python 3.13 on Windows. Install a compatible Python version and run the following from the project root.

### 1. Create and activate a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
```

### 2. Configure Groq

```powershell
Copy-Item .env.example .env
```

Edit the newly created .env with your own Groq API key. Do not run the copy command if you already have a configured .env, and never commit the real key.

```dotenv
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b
```

Keep the placeholder in .env.example unchanged.

### 3. Prepare the legal dataset

Create the following local directory and place the appropriate text-based PDF editions in it.

```powershell
New-Item -ItemType Directory -Force data/raw
```

| Document | Expected filename |
|---|---|
| Karnataka Land Reforms Act, 1961 | karnataka_land_reforms_1961.pdf |
| Karnataka Rent Act, 1999 | karnataka_rent_1999.pdf |
| Karnataka Shops and Commercial Establishments Act, 1961 | karnataka_shops_1961.pdf |

Obtain the actual documents from authoritative sources and record their source URLs, dates and editions before indexing. The prototype's retrieval filters include PDF-page locations tied to the original indexed editions; if a different PDF edition is used, review the page filters in backend/retriever.py and rerun the retrieval tests.

This repository does not bundle the source PDFs or represent a comprehensive database of Indian law.

### 4. Extract, chunk and index

Keep FastAPI stopped during dataset preparation or re-indexing.

```powershell
python scripts/prepare_dataset.py
python scripts/build_vector_db.py
```

The first embedding-model initialization may require internet access. A new index is generated in data/vector_db. If the document editions change, use a fresh index directory or carefully rebuild the index so outdated chunks are not retained.

### 5. Start the application

```powershell
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

Use a single local worker with the embedded Qdrant database.

| Local endpoint | Purpose |
|---|---|
| http://127.0.0.1:8000/ | Legal chatbot |
| http://127.0.0.1:8000/document-analysis | PDF analysis |
| http://127.0.0.1:8000/docs | Development API documentation |
| http://127.0.0.1:8000/health | Health endpoint |

## API examples

### POST /ask

```json
{
  "question": "Under the Karnataka Rent Act, what are the grounds for eviction of a tenant?",
  "language": "en",
  "save_chat": false
}
```

The response contains an answer, citations, selected response language and a disclaimer. The answer is generated from the available indexed excerpts; it is not guaranteed to be complete or correct.

### POST /analyze-document

Use multipart/form-data with the following fields:

| Field | Description |
|---|---|
| file | Text-based PDF file |
| operation | summary, clauses or question |
| question | Required in question mode |
| language | auto, en, kn or hi |
| consent | Explicit true value required to enable processing |

The file is limited to 5 MiB and 15 pages. Extraction is time-limited, and password-protected files and documents without readable text are rejected. Use fictional documents for testing. Do not upload confidential or sensitive material.

### Saved conversations

Optional browser-scoped local chat history uses SQLite. Saved conversations can be retrieved and deleted through the application. Browser cookies are not a substitute for production user authentication.

## Evaluation

Start the server, then use a second activated virtual environment terminal.

```powershell
python scripts/evaluate_rag.py
python scripts/evaluate_memory.py
python scripts/evaluate_history.py
python scripts/evaluate_languages.py
python scripts/evaluate_documents.py
```

The document evaluation uses the fictional sample rental agreement saved in Downloads, or a supplied --pdf path. The sample contains known amounts and conditions for testing. Live AI calls depend on Groq availability and account rate limits.

Run the local security suites:

```powershell
python scripts/evaluate_stage11.py --live
```

This runner executes local request, PDF, browser, logging, performance and rate-limit checks without calling Groq. Restart the local server or wait for the rate-limit window before additional evaluation scripts.

To benchmark real Qdrant retrieval, stop the server first:

```powershell
python scripts/evaluate_performance.py --retrieval
```

Automated tests check specific technical behaviors and known sample facts. They do not verify comprehensive legal accuracy or eliminate security risks.

## Security and privacy considerations

- Store API keys only in local .env; use placeholders in version-controlled configuration.
- Do not commit sensitive documents, uploaded PDFs, local conversation databases or generated indexes.
- PDF analysis sends extracted text and the question to the configured Groq provider after consent.
- Application logs omit raw questions, PDF text, chat identifiers, query strings and API keys. Review third-party and infrastructure logging settings separately.
- Local rate limits and concurrency limits operate per process and reset on restart.
- The PDF extraction worker has process separation and a timeout; on Windows it is not a complete sandbox.
- Source citations must be checked against the document before relying on the answer.

## Deployment status and limitations

Nyaya AI is currently a local development prototype, not a public production legal service. Before public deployment, address:

- HTTPS and explicitly configured trusted public hosts.
- Authentication, authorization and stronger per-user data isolation.
- Shared rate limiting and resource limits across workers.
- Stronger isolation of untrusted PDF parsing, including memory and CPU limits.
- Production secret management, dependency review and vulnerability scanning.
- Logging retention, monitoring and incident response.
- Disabling or restricting development API documentation.
- Verification of PDF editions, legal accuracy, source provenance and data permissions.

## Future improvements

- Expanded and updated authoritative legal corpus with version tracking.
- Section-aware retrieval and more comprehensive grounded-answer evaluation.
- OCR for scanned documents with separate validation.
- Improved multilingual legal terminology and human review.
- Secure deployment with stronger document-processing isolation.
