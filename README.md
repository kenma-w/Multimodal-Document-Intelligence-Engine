# Multimodal Document Intelligence Engine

A document question-answering project for text, tables, charts, diagrams and scanned PDFs, with source evidence and abstention when evidence is missing.

## Current implementation

Steps 1 through 3 provide PDF ingestion and multimodal extraction: validation, duplicate detection, background processing, layout extraction, selective OCR, structured tables, rendered pages, chart and diagram descriptions, and persistent evidence. Retrieval, question answering and the React frontend follow in subsequent validated steps. No question-answering evaluation has run yet.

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
    Data --> Regions[Layout regions, embedded images, vector graphics and scan fallbacks]
    Regions --> Gemini[Gemini structured image understanding]
    Gemini --> ValidateVisual[Validate descriptions and numeric labels]
    ValidateVisual --> Data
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

Calling the virtual environment's Python directly avoids PowerShell activation policy restrictions. Dependencies include FastAPI, Pydantic, Uvicorn, PyMuPDF, Docling, ONNX Runtime, Sentence Transformers, FAISS and the official Google Gen AI SDK. Installing Docling and PyTorch requires a substantial initial download. The first upload also downloads local layout, table and OCR model weights. Later uploads reuse cached models. Local ingestion works without Gemini; visual understanding requires `GEMINI_API_KEY`.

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

The default test run covers API and storage behavior with external model calls mocked. Integration tests run real Docling/ONNX extraction and, when a key is configured, real Gemini image calls on generated samples. They may download weights and incur API usage. Use `-m 'integration and not gemini'` for local extraction only, or `-m gemini` for the real Gemini test. A missing key skips the Gemini test explicitly.

## Document API

Use Swagger's `POST /api/documents` to upload a PDF, or:

```powershell
curl.exe -F "file=@C:/path/report.pdf;type=application/pdf" http://127.0.0.1:8000/api/documents
```

New uploads return HTTP 202 with a generated `doc_id` and `processing` status. Poll `GET /api/documents/{doc_id}` until status becomes `ready` or `failed`. `ready` means local ingestion completed; also check `visual_status` for multimodal extraction. It progresses from `pending` through `processing` to `ready`, `failed` or `unavailable`. Retrieval and question answering are not implemented yet. Duplicate files return HTTP 200 and `duplicate: true`. Failed ingestion duplicates retain their error; delete and re-upload them to retry.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/health` | API liveness |
| POST / GET | `/api/documents` | Upload / list documents |
| GET / DELETE | `/api/documents/{doc_id}` | Inspect / remove a document |
| GET | `/api/documents/{doc_id}/file` | Preview or download the original PDF |
| GET | `/api/documents/{doc_id}/pages/{page}/image` | Rendered page preview |
| GET | `/api/documents/{doc_id}/content` | Inspect extracted text, tables and visual regions |
| GET / POST | `/api/documents/{doc_id}/visuals` | Inspect visual results / enqueue visual extraction or retry |
| GET | `/api/documents/{doc_id}/regions/{region_id}/image` | Preview the supporting visual crop |

Page numbers are one-based. Bounding boxes use PDF points with the origin at the top left. Images have a maximum edge of 2400 pixels. Tables preserve cell row/column offsets, spans, header flags, header text and source pages in JSON, alongside Markdown. Potential adjacent-page table continuations are linked as candidates; tables remain separate to avoid silently merging unrelated content. Page images and region bounds remain available for later multimodal fallback.

One worker processes documents sequentially, with a bounded waiting queue (HTTP 429 when full). Heavy validation and parsing run outside the API event loop. Interrupted jobs become `failed` on restart. Run a single server instance without `--workers`; multiple processes sharing this local store are unsupported.

## Visual extraction

With a key configured, ingestion automatically finds visual regions using Docling layout, PDF image locations and clustered vector graphics. Scan pages receive page-level interpretation; empty structured tables receive image fallback. Recognized table borders are excluded from vector candidates. Regions are deduplicated, cropped and processed with bounded Gemini concurrency. Text-only digital pages with no detected visual regions require no Gemini calls.

Responses preserve chart axes, legends, categories, values and units; diagram labels and directed relationships; readable image observations; and limitations. Exact chart values require a reported printed label whose number matches the value. Approximate axis readings remain approximate, and unreadable values remain null. Pydantic validates every response. Descriptions are stored as retrieval-ready text, with original pages, crop images, bounding boxes and structured visual data. Existence of a matching label is a consistency check, not proof that the model read the image correctly; question answering must still use the image evidence.

Successful regions are checkpointed and reused for retries with the same document, region and model. Interrupted visual jobs can be retried with `POST /api/documents/{doc_id}/visuals`; local ingestion is retained. Missing credentials or model failures appear in `visual_status` and `visual_error`, rather than as insufficient evidence. Restart the server after changing `.env`. Existing PDFs can use the visual retry endpoint without re-uploading.

Per-region latency, model name and available token usage are recorded. `visual_cost_usd` stays null unless pricing and token counts are available; configured output pricing includes reported thinking tokens. Cached-token pricing is not configured, so responses with cached-token usage have unknown cost. This field describes known recorded API responses, not a billing statement. Pricing is not hardcoded. HTTP retries are limited to transient failures, and permanent errors stop immediately. Document instructions are treated as untrusted data; model tool execution is disabled.

## Verification and limitations

The fast suite passed 29 checks, including upload limits, corrupt/encrypted PDFs, duplicates, persistence, interrupted jobs, queue saturation, API responsiveness, visual caching, exact-label consistency and retry handling. Three real local extraction tests passed for multi-column layout, merged headers, scanned invoice OCR and multi-page table provenance. One real Gemini 3.5 Flash integration test passed on generated chart and diagram pages: Q1-Q4 values were 10, 20, 15 and 30 USD million, and directed relationships were Client -> Gateway -> Database. That run took 207.48 seconds including retries. All 33 checks passed across those runs; `pip check` found no broken requirements. These checks do not establish question-answering accuracy across unseen documents.

A subsequent live multipart upload through Uvicorn completed local ingestion in 13.28 seconds and visual processing in 24.54 seconds. Both source crops returned HTTP 200, and the actual visual outputs matched the generated chart values and directed diagram relationships. Pricing was unset, so the estimated visual cost remained null.

OCR currently uses the English recognizer. Low-resolution scans, handwriting and complex tables may fail; pages with little readable text carry a warning for visual review. A table with provenance spanning several pages retains all source pages but leaves ambiguous cell page numbers null. More representative documents and cell-level visual validation are needed before claiming broad merged-cell support. Docling emits upstream deprecation warnings during integration tests. Processing timings include cold model initialization and downloads when applicable; the configured parsing timeout is managed by Docling, not a hard process-kill deadline.

Visual region detection is heuristic and can miss or over-group graphics. Page-level scan fallback costs more than a tight crop. Blurry labels and small crop text remain limitations; higher-resolution targeted rendering and broader visual evaluation are future improvements. Visual descriptions remain model-generated observations and can be wrong. Gemini schema requests omit large array bounds to fit the service's constraint budget; the bounds are still enforced locally.

Gemini 3.8 Flash returned repeated HTTP 503 responses and timeouts during testing; Gemini 3.5 Flash passed and is the default. External image requests were slow and occasionally required retries. Latency and model availability remain provider-dependent; successful region checkpoints prevent repeating completed work. Broader testing of line, pie, grouped and stacked charts remains part of the evaluation step.

## Configuration

Configuration loads from the root `.env` file, with environment variables taking precedence. Relative data paths resolve against the repository root. Keep credentials in `.env`, which Git ignores.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Empty | Required for future multimodal processing; health works without it |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Configurable multimodal model |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Local embedding model |
| `MAX_FILE_SIZE_MB` | `50` | Upload limit |
| `MAX_PAGES` | `100` | Document page limit |
| `TOP_K` | `8` | Retrieval limit |
| `INGESTION_QUEUE_SIZE` | `3` | Maximum waiting uploads, plus one active job |
| `PARSE_TIMEOUT_SECONDS` | `300` | Docling conversion timeout |
| `RENDER_DPI` | `120` | Page image resolution, from 72 to 200 DPI |
| `VISUAL_WORKERS` | `2` | Maximum simultaneous visual requests, from 1 to 4 |
| `MAX_VISUAL_REGIONS` | `80` | Region limit per document; exceeding it fails visual processing explicitly |
| `GEMINI_TIMEOUT_SECONDS` | `90` | Timeout per Gemini request |
| `GEMINI_ATTEMPTS` | `3` | Maximum attempts for transient failures or invalid output |
| `GEMINI_THINKING_LEVEL` | `LOW` | Visual extraction effort; use `default` for models without thinking-level support |
| `DATA_DIR` | `data` | Local runtime storage |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed browser origin |
| `GEMINI_INPUT_USD_PER_MILLION` | Unset | Optional verified input token price |
| `GEMINI_OUTPUT_USD_PER_MILLION` | Unset | Optional verified output token price |

The default model is listed in [Google's model lifecycle documentation](https://docs.cloud.google.com/gemini/platform/models/model-versions). Actual access will be checked when integrating Gemini. Pricing remains unset until verified; unknown costs must be reported as null.

## Next steps

Hybrid retrieval, grounded reasoning, the React frontend, evaluation and final cleanup follow in that order. Each step requires user validation before implementation continues. This version does not yet answer questions.
