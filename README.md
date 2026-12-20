# Multimodal Document Intelligence Engine

Upload a PDF and ask questions about its text, tables, charts, diagrams or scanned pages. Answers include source pages and passages, table cells or image regions. Unsupported questions return an explicit abstention; unclear questions request clarification.

The local application is complete. Deployment is deferred. Gemini credentials stay in the backend, and generated PDFs, images, indexes and secrets stay out of Git.

## Capabilities and stack

- Layout-aware text extraction, column separation, selective English OCR and rendered page previews.
- Structured table cells, merged headers, header hierarchies and candidate links between adjacent-page table continuations.
- Structured chart and diagram interpretation using actual visual regions, with exact, approximate and unreadable value flags.
- Document-scoped hybrid retrieval, persisted indexes and one bounded targeted retrieval/correction round.
- Validated source citations, separate model support checking and deterministic numerical calculations across pages.
- React interface with PDF upload, document selection/removal, processing/retry states, question history, source navigation, highlighted bounds, tables and calculation traces. History lasts until page reload.
- Upload validation, duplicate detection, bounded processing, retries/timeouts, safe errors, corruption checks and structured JSON metrics.

Backend: Python 3.13, FastAPI, Pydantic and Uvicorn. Processing: PyMuPDF, Docling and RapidOCR through ONNX Runtime. Retrieval: Sentence Transformers `all-MiniLM-L6-v2`, FAISS and BM25 with reciprocal-rank fusion. Reasoning: official Google Gen AI SDK, configurable Gemini model; tested default `gemini-3.5-flash-lite`. Frontend: React, Vite, plain CSS and Fetch. Storage: local files and JSON.

```text
backend/       API, parsing, visuals, retrieval, calculations, reasoning, storage, configuration, logging
frontend/      React application and Playwright browser check
tests/         API, extraction, retrieval, calculation, grounding and reliability tests
evaluation/    Reproducible PDF generator, 25 questions, runner and actual results
data/          Runtime PDFs, images, metadata and indexes; generated and ignored
```

## Architecture

```mermaid
flowchart TD
    UI[React browser] --> API[FastAPI]
    API --> Validate[PDF validation and duplicate detection]
    Validate --> Queue[Bounded background queue]
    Queue --> Parse[PyMuPDF rendering and Docling layout / tables / OCR]
    Parse --> Visual[Relevant crops and Gemini visual descriptions]
    Visual --> Files[Local PDF / images / content JSON]
    Files --> Chunk[Layout-aware text and table chunks]
    Chunk --> Index[MiniLM embeddings / FAISS / BM25]
    Index --> Persist[Atomic persistent index generations]
    API --> Query[Selected document question]
    Query --> Hybrid[Hybrid retrieval and bounded context expansion]
    Persist --> Hybrid
    Files --> Hybrid
    Hybrid --> Plan[Gemini cited answer or calculation plan with relevant images]
    Plan --> Check[Validate IDs / quotes / cells / values / units / bounds]
    Check --> Calc[Decimal arithmetic when required]
    Calc --> Verify[Gemini support verification with source images]
    Verify --> Reply[Answer and evidence / abstention / clarification]
    Reply --> UI
```

Ingestion streams uploads through size/hash validation, stores each under a generated ID, parses and renders it, interprets meaningful visual regions, then builds its index. Native text and OCR preserve one-based pages and top-left PDF-point bounding boxes. Tables retain row/column spans, header relationships and cell provenance. Potential continuations remain separate tables with candidate links, avoiding automatic merges of unrelated tables.

Question answering retrieves only from the selected document and attaches a bounded number of relevant images. Gemini returns a Pydantic-validated plan. Source IDs, original quotations, table coordinates, visual values, units and page bounds are checked against stored evidence. Decimal arithmetic executes an operation whitelist; model-generated code is never executed. The server renders calculated answers itself. A separate model check evaluates relevance and support. One extra retrieval/correction round is allowed, then the system answers, abstains or asks for clarification. Document content is treated as untrusted data.

## Setup and run

Tested on Windows with Python 3.13.17 and Node 26.14.0. Install Python and Node/npm first. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `GEMINI_API_KEY` in `.env`. Keep it out of the frontend and Git. Set `GEMINI_MODEL` to a text-and-image model available to your account. Direct dependencies are pinned in `requirements.txt`; `requirements.lock` constrains the resolved environment and is read automatically during installation.

Start the backend in one terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Start the frontend in a second terminal:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open [the app](http://127.0.0.1:5173), [Swagger](http://127.0.0.1:8000/docs) or [health](http://127.0.0.1:8000/health). Health checks API liveness, not credentials or model availability. On Linux/macOS use `.venv/bin/python` and `npm`. The first ingestion may download substantial Docling/OCR/model weights; later runs reuse cached models. Local parsing/search work without Gemini, while visual interpretation and answers require the API key. Relevant document images and excerpts are sent to Gemini.

For a local production-bundle check, stop the frontend development server, then run `npm.cmd run build` and `npm.cmd run preview` from `frontend/`. Both local modes proxy `/api` and `/health` to port 8000. Preview is for local verification, not production hosting.

## Configuration

All settings are in `.env.example`; restart the backend after changes.

| Setting | Default / behavior |
| --- | --- |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Secret key; `gemini-3.5-flash-lite` |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` |
| `MAX_FILE_SIZE_MB`, `MAX_PAGES` | 50 MB; 100 pages |
| `TOP_K`, `CHUNK_TOKENS`, `CHUNK_OVERLAP` | 8 results; 180 tokens; 24-token overlap |
| `SEMANTIC_MIN_SCORE` | 0.2; lexical matches can still retrieve exact terms |
| `INGESTION_QUEUE_SIZE`, `PARSE_TIMEOUT_SECONDS` | 3 waiting jobs; 300-second Docling timeout |
| `RENDER_DPI`, `MAX_VISUAL_REGIONS`, `VISUAL_WORKERS` | 120 DPI; 80 regions; 2 concurrent visual calls |
| `GEMINI_TIMEOUT_SECONDS`, `GEMINI_ATTEMPTS`, `GEMINI_THINKING_LEVEL` | 90 seconds; 3 attempts; `LOW` |
| `ANSWER_CONCURRENCY`, `ANSWER_MAX_IMAGES`, `ANSWER_CONTEXT_CHARS` | 2 requests; 4 images; 32,000 characters |
| `DATA_DIR`, `FRONTEND_ORIGIN` | `data`; `http://localhost:5173` |
| `GEMINI_INPUT_USD_PER_MILLION`, `GEMINI_OUTPUT_USD_PER_MILLION` | Unset. Configure verified prices for the selected model. |

Latency and stage timings are measured. Token usage comes from model responses. Cost is calculated only when usage and configured prices are available; otherwise it is `null`. Requests requiring no model call have zero inference cost. JSON backend logs record document/stage/status/timing/model/token/cost metrics without document bodies, keys or exception content.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | API liveness |
| POST / GET | `/api/documents` | Multipart PDF upload / list documents |
| GET / DELETE | `/api/documents/{doc_id}` | Status and metadata / remove document |
| GET | `/api/documents/{doc_id}/file` | Original PDF |
| GET | `/api/documents/{doc_id}/pages/{page}/image` | Page preview |
| GET | `/api/documents/{doc_id}/content` | Extracted content and structured cells |
| GET / POST | `/api/documents/{doc_id}/visuals` | Visual results / enqueue or retry interpretation |
| GET | `/api/documents/{doc_id}/regions/{region_id}/image` | Visual evidence crop |
| POST | `/api/documents/{doc_id}/index` | Build, validate or retry index |
| POST | `/api/documents/{doc_id}/search` | Hybrid retrieval |
| POST | `/api/documents/{doc_id}/ask` | Grounded answer |

```powershell
curl.exe -F "file=@C:/path/report.pdf;type=application/pdf" http://127.0.0.1:8000/api/documents
$docId = 'ID_FROM_UPLOAD'
Invoke-RestMethod "http://127.0.0.1:8000/api/documents/$docId"
$body = @{question = 'What was profit in 2025, calculated as revenue minus operating expenses?'} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/documents/$docId/ask" -ContentType 'application/json' -Body $body
```

New uploads return HTTP 202; duplicates return 200 and `duplicate: true`. Poll metadata: `status: ready` means parsing finished; `index_status: ready` is required for questions. Also inspect `visual_status`, warnings and stage errors. Retry visual/index stages through their POST routes. Failed parsing requires deletion and re-upload. Interrupted stages are marked failed on restart with retry guidance. Processing documents cannot be deleted.

Search body: `{"query":"invoice INV-2042","top_k":3,"expand_context":true}`. Ask body: `{"question":"Which quarter had the highest revenue?"}`. Answer responses include `answer`, `source_pages`, `evidence`, `evidence_status`, `latency_ms`, `estimated_cost_usd`, `model`, `usage`, `timings`, `warnings` and an optional `calculation`. Evidence contains source IDs, passages/cells, page bounds and image URLs. Status is `sufficient`, `insufficient` or `ambiguous`. Model failures are HTTP errors, never disguised as evidence abstention.

Invalid uploads/questions, missing documents, damaged or stale indexes, queue saturation and provider failures return actionable errors. Bounds use PDF points from the top-left corner; pages are one-based; rendered images have a maximum edge of 2400 pixels. Swagger exposes request schemas and responses.

## Tests and evaluation

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -m integration
.\.venv\Scripts\python.exe -m pytest -q -m "integration or not integration"
.\.venv\Scripts\python.exe -m pip check
```

The default suite excludes integration tests. Integration tests run real local extraction/embedding models; tests marked `gemini` send generated samples to Gemini and incur API usage. They explicitly skip if the key is missing. Use `-m "integration and not gemini"` for local integrations only.

With both services running, from `frontend/` run `npm.cmd run test:e2e`. It generates and uploads its own finance fixture, waits for indexing, asks a real model-backed question, follows/highlights evidence, checks duplicate upload and mobile layout, and exercises empty/network-error states. Windows uses installed Edge. Elsewhere run `npx playwright install chromium` first, or set `BROWSER_CHANNEL` for an installed browser. `PYTHON` can override the fixture generator's default `.venv` executable.

Actual final verification: **83 backend tests passed**, including real Gemini visual/answer pipelines; 8 upstream Docling deprecation warnings. The production frontend build and real Edge browser test passed. Python dependency checks passed; the frontend production dependency audit reported no vulnerabilities.

Run evaluation against the running backend:

```powershell
.\.venv\Scripts\python.exe evaluation/evaluate.py
# Retry selected failures; prior attempts remain recorded:
.\.venv\Scripts\python.exe evaluation/evaluate.py --only-failed
# Or: evaluation/evaluate.py --ids 7
```

`evaluation/generate.py` creates six PDFs under ignored `data/evaluation/`: two-column text, a raster invoice, merged and continued tables, four chart types, three diagram types and a multipage financial report. The 25 expected answers/pages/evidence checks in `evaluation/questions.json` were defined before execution. The runner compares text/numbers/status, exact source-page sets and source provenance, and saves actual responses incrementally to `evaluation/results.json`. Visual keyword failures require inspection of the cited image rather than silently relaxing expected evidence.

Recorded synthetic evaluation on December 20, 2026, using Gemini 3.5 Flash-Lite:

| Capability | Passed |
| --- | --- |
| Text and multi-column layout | 3/3 |
| Scanned invoice | 3/3 |
| Tables, including merged headers and continuation | 4/4 |
| Bar, line, pie and grouped charts | 4/4 |
| Architecture, process and labelled diagrams | 3/3 |
| Numerical reasoning | 3/3 |
| Cross-page reasoning | 2/2 |
| Insufficient evidence | 2/2 |
| Ambiguous question | 1/1 |

Final results: **25/25 passed; answer accuracy 100%; source-page accuracy 100%; evidence correctness 100%; abstention 2/2**. Average question latency was **7.15 seconds**, P95 **17.18 seconds**. Estimated total cost is **null** because pricing was unset. These metrics use final recorded attempts and exclude ingestion time and total retry overhead.

The first run passed 23/25: one table question hit HTTP 429, then passed on retry; the failed attempt remains recorded. One diagram's text quote omitted Client, but the actual cited image showed `Client -> Gateway -> Database`. Explicit visual review accepted that evidence; the original failed automatic check remains recorded separately. These are six simple generated PDFs, not a general accuracy benchmark or proof of reliability on arbitrary reports.

## Design choices and limits

PyMuPDF provides fast validation, rendering and coordinates; Docling provides reading order, OCR and table structure. Text-only retrieval loses chart/diagram relationships, so cached visual descriptions make images searchable and the original crops are also supplied during reasoning. Hybrid retrieval combines semantic paraphrases with exact identifiers/numbers. FAISS and JSON keep this bounded local assignment self-contained. Atomic index generations record content/configuration/model checksums and preserve completed work across restarts. Deterministic arithmetic prevents model arithmetic errors; source validation and support checking reduce unsupported answers without proving correctness. Selective OCR, cached visual analysis, bounded image/context budgets and limited retries control cost.

- English OCR and compact English embeddings limit multilingual, handwritten and poor-resolution documents. Improve with language-specific OCR, targeted higher-resolution crops and representative multilingual testing.
- Region detection and table continuation are heuristics. Complex nested tables and dense diagrams can fail. Ambiguous cell-page provenance stays null rather than being invented; improve cell-level visual checks and continuation evaluation.
- Bar, line, pie and grouped charts were tested. Stacked charts use the same generic visual pipeline but have no dedicated evaluation case. Unreadable values must remain unavailable; broader stacked/dense-chart tests are needed before claiming dependable coverage.
- Retrieval and bounded context can miss evidence or omit rows needed for global aggregation. Long-document and adversarial coverage tests, plus explicit coverage checks, are practical next improvements.
- Gemini verification can share the original model's errors. Rate limits, service errors and timeouts were observed; retries are bounded and errors remain visible. External service availability affects latency.
- Calculations include sum, subtraction, multiplication, division, average, percentage, percentage change, min/max and comparison. Complex dimensional algebra and currency conversion are unsupported. Incompatible currencies and division by zero are rejected; displayed results use at most six decimal places.
- This is a single-process local application without authentication, tenant isolation or durable distributed jobs. JSON/FAISS are adequate for configured limits; larger use needs transactional storage, bounded index caching and durable workers. Interrupted index generations remain until document deletion. Docling's timeout is not a hard process-kill deadline.

Deployment, hosting configuration and public access are intentionally deferred.
