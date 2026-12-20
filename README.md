# Multimodal Document Intelligence Engine

A document question-answering project for text, tables, charts, diagrams and scanned PDFs, with source evidence and abstention when evidence is missing.

## Current implementation

Steps 1 and 2 provide the backend setup and PDF ingestion: validation, duplicate detection, background processing, layout extraction, selective OCR, structured tables, rendered pages and persistent metadata. Retrieval, Gemini calls and the React frontend follow in subsequent validated steps. No question-answering evaluation has run yet.

```mermaid
flowchart LR
    Client[Browser or API client] --> API[FastAPI]
    API --> Validate[Validate PDF and detect duplicates]
    Validate --> Queue[Bounded ingestion queue]
    Queue --> PyMuPDF[PyMuPDF validation and page rendering]
    Queue --> Docling[Docling layout, tables and selective OCR]
    Docling --> Layout[Separate native text columns when needed]
    Layout --> Data[Local PDF, pages, metadata and content JSON]
    PyMuPDF --> Data
    API --> Data
    Env[Environment or .env] --> Config[Validated settings]
    Config --> API
```

## Setup

Use Python 3.13 (tested on Windows). Run commands from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Calling the virtual environment's Python directly avoids PowerShell activation policy restrictions. Dependencies include FastAPI, Pydantic, Uvicorn, PyMuPDF, Docling, ONNX Runtime, Sentence Transformers, FAISS and the official Google Gen AI SDK. Installing Docling and PyTorch requires a substantial initial download. The first upload also downloads local layout, table and OCR model weights. Later uploads reuse cached models. No Gemini API key is needed for ingestion.

`requirements.txt` pins direct dependencies; `requirements.lock` constrains the complete resolved environment. Both files are needed for installation.

Start the backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/health for `{"status":"ok"}` and http://127.0.0.1:8000/docs for Swagger. The health endpoint reports that the API is running; it does not test Gemini credentials or document processing.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -m integration
.\.venv\Scripts\python.exe -m pip check
```

The default test run covers API and storage behavior without loading document models. Integration tests run real Docling/ONNX extraction on reproducibly generated PDFs, including scans, merged headers and tables spanning pages; they may download weights.

## Document API

Use Swagger's `POST /api/documents` to upload a PDF, or:

```powershell
curl.exe -F "file=@C:/path/report.pdf;type=application/pdf" http://127.0.0.1:8000/api/documents
```

New uploads return HTTP 202 with a generated `doc_id` and `processing` status. Poll `GET /api/documents/{doc_id}` until status becomes `ready` or `failed`. `ready` currently means ingestion completed; retrieval and question answering are not implemented yet. Duplicate files return HTTP 200 and `duplicate: true`. Failed duplicates retain their error; delete and re-upload them to retry.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/health` | API liveness |
| POST / GET | `/api/documents` | Upload / list documents |
| GET / DELETE | `/api/documents/{doc_id}` | Inspect / remove a document |
| GET | `/api/documents/{doc_id}/file` | Preview or download the original PDF |
| GET | `/api/documents/{doc_id}/pages/{page}/image` | Rendered page preview |
| GET | `/api/documents/{doc_id}/content` | Inspect extracted text, tables and visual regions |

Page numbers are one-based. Bounding boxes use PDF points with the origin at the top left. Images have a maximum edge of 2400 pixels. Tables preserve cell row/column offsets, spans, header flags, header text and source pages in JSON, alongside Markdown. Potential adjacent-page table continuations are linked as candidates; tables remain separate to avoid silently merging unrelated content. Page images and region bounds remain available for later multimodal fallback.

One worker processes documents sequentially, with a bounded waiting queue (HTTP 429 when full). Heavy validation and parsing run outside the API event loop. Interrupted jobs become `failed` on restart. Run a single server instance without `--workers`; multiple processes sharing this local store are unsupported.

## Verification and limitations

The fast suite passed 20 checks, including upload limits, corrupt/encrypted PDFs, duplicates, persistence, interrupted jobs, queue saturation and API responsiveness. Three real extraction tests passed for multi-column layout, merged headers, scanned invoice OCR and multi-page table provenance. `pip check` found no broken requirements. These checks do not establish model answer accuracy.

OCR currently uses the English recognizer. Low-resolution scans, handwriting and complex tables may fail; pages with little readable text carry a warning for visual review. A table with provenance spanning several pages retains all source pages but leaves ambiguous cell page numbers null. More representative documents and cell-level visual validation are needed before claiming broad merged-cell support. Docling emits upstream deprecation warnings during integration tests. Processing timings include cold model initialization and downloads when applicable; the configured parsing timeout is managed by Docling, not a hard process-kill deadline.

## Configuration

Configuration loads from the root `.env` file, with environment variables taking precedence. Relative data paths resolve against the repository root. Keep credentials in `.env`, which Git ignores.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Empty | Required for future multimodal processing; health works without it |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Configurable multimodal model |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Local embedding model |
| `MAX_FILE_SIZE_MB` | `50` | Upload limit |
| `MAX_PAGES` | `100` | Document page limit |
| `TOP_K` | `8` | Retrieval limit |
| `INGESTION_QUEUE_SIZE` | `3` | Maximum waiting uploads, plus one active job |
| `PARSE_TIMEOUT_SECONDS` | `300` | Docling conversion timeout |
| `RENDER_DPI` | `120` | Page image resolution, from 72 to 200 DPI |
| `DATA_DIR` | `data` | Local runtime storage |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed browser origin |
| `GEMINI_INPUT_USD_PER_MILLION` | Unset | Optional verified input token price |
| `GEMINI_OUTPUT_USD_PER_MILLION` | Unset | Optional verified output token price |

The default model is listed in [Google's model lifecycle documentation](https://docs.cloud.google.com/gemini/platform/models/model-versions). Actual access will be checked when integrating Gemini. Pricing remains unset until verified; unknown costs must be reported as null.

## Next steps

Multimodal processing, hybrid retrieval, grounded reasoning, the React frontend, evaluation and final cleanup follow in that order. Each step requires user validation before implementation continues. This version does not yet answer questions.
