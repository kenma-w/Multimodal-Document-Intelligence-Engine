# Multimodal Document Intelligence Engine

Upload a PDF and ask questions about its text, tables, charts, diagrams or scanned pages. Answers include source pages and passages, table cells or image regions. Unsupported questions return an explicit abstention; unclear questions request clarification.

The local application is complete. Deployment targets are Vercel for the frontend and a temporary Cloudflare tunnel to the local backend. Gemini credentials stay in the backend, and generated PDFs, images, indexes and secrets stay out of Git.

Temporary demo: [open the hosted frontend](https://multimodal-document-intelligence-en.vercel.app). An owner-provided access code is required. Availability depends on the PC and tunnel processes described below.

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
backend/
  main.py              Application factory
  lifespan.py          Background processing lifecycle
  api/                 Document, processing, question and file routes
  core/                Configuration, logging and Gemini response helpers
  schemas/             Document, answer and visual schemas
  processing/          PDF validation, layout handling and parsing
  vision/              Region detection, visual model calls and processing
  retrieval/           Embeddings, chunking, index persistence and hybrid search
  reasoning/           Context, citations, model calls, calculations and answers
  storage.py           Local metadata and document persistence
frontend/src/
  App.jsx              Application entry
  pages/               Workspace page composition
  components/
    layout/            Shared page shell and notifications
    documents/         Upload, selection, processing status and page preview
    questions/         Question form, answers, evidence and table cells
  hooks/               Document state/polling and question history
  services/            HTTP requests and API URL handling
  utils/               Document status helpers
  styles/              Shared application styles
data/                  Generated PDFs, images, models and indexes; ignored
deploy/start-demo.ps1  Isolated, access-code-protected demo server
frontend/vercel.json   Vercel frontend configuration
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
| `DEMO_ACCESS_TOKEN` | Optional access code; enabled by the isolated demo launcher |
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

## Verification

Check the installed Python dependencies from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip check
```

From `frontend/`, run `npm.cmd run build` to verify the production bundle and `npm.cmd audit --omit=dev` to check production dependencies.

Local validation covers 84 backend checks, including real Gemini visual/answer pipelines. The production build and real Edge browser checks also passed. A 25-question synthetic evaluation on six generated PDFs reached 25/25 after one rate-limit retry and one explicit visual evidence review. Those results describe that small validation run, not general accuracy on arbitrary PDFs. Test suites and evaluation assets are retained locally and excluded from GitHub.

## Design choices and limits

PyMuPDF provides fast validation, rendering and coordinates; Docling provides reading order, OCR and table structure. Text-only retrieval loses chart/diagram relationships, so cached visual descriptions make images searchable and the original crops are also supplied during reasoning. Hybrid retrieval combines semantic paraphrases with exact identifiers/numbers. FAISS and JSON keep this bounded local assignment self-contained. Atomic index generations record content/configuration/model checksums and preserve completed work across restarts. Deterministic arithmetic prevents model arithmetic errors; source validation and support checking reduce unsupported answers without proving correctness. Selective OCR, cached visual analysis, bounded image/context budgets and limited retries control cost.

- English OCR and compact English embeddings limit multilingual, handwritten and poor-resolution documents. Improve with language-specific OCR, targeted higher-resolution crops and representative multilingual testing.
- Region detection and table continuation are heuristics. Complex nested tables and dense diagrams can fail. Ambiguous cell-page provenance stays null rather than being invented; improve cell-level visual checks and continuation evaluation.
- Bar, line, pie and grouped charts were tested. Stacked charts use the same generic visual pipeline but have no dedicated evaluation case. Unreadable values must remain unavailable; broader stacked/dense-chart tests are needed before claiming dependable coverage.
- Retrieval and bounded context can miss evidence or omit rows needed for global aggregation. Long-document and adversarial coverage tests, plus explicit coverage checks, are practical next improvements.
- Gemini verification can share the original model's errors. Rate limits, service errors and timeouts were observed; retries are bounded and errors remain visible. External service availability affects latency.
- Calculations include sum, subtraction, multiplication, division, average, percentage, percentage change, min/max and comparison. Complex dimensional algebra and currency conversion are unsupported. Incompatible currencies and division by zero are rejected; displayed results use at most six decimal places.
- This is a single-process local application without authentication, tenant isolation or durable distributed jobs. JSON/FAISS are adequate for configured limits; larger use needs transactional storage, bounded index caching and durable workers. Interrupted index generations remain until document deletion. Docling's timeout is not a hard process-kill deadline.

## Temporary demo: Vercel and Cloudflare Tunnel

The frontend is hosted on Vercel. The backend runs on your Windows PC and is exposed through an account-free [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/). This is a temporary demo, not an always-on cloud backend: the PC must stay awake and online, and both the backend and tunnel processes must keep running. A new tunnel gets a new hostname.

### Start the protected demo backend

Use the existing Python environment and backend `.env` with `GEMINI_API_KEY` configured. From the repository root:

```powershell
.\deploy\start-demo.ps1 -FrontendOrigin 'https://YOUR_PROJECT.vercel.app'
```

The launcher starts port 8001, stores demo documents separately in ignored `tmp/demo/data`, and creates a random access code in ignored `tmp/demo/access-code.txt`. The regular local service on port 8000 and its existing library are separate. All demo endpoints except `/health` require the access code as a bearer credential. The key is never embedded in the frontend bundle or placed in image/PDF URLs.

Start the tunnel in a second terminal:

```powershell
cloudflared tunnel --url http://127.0.0.1:8001 --no-autoupdate --protocol http2
```

Copy the generated HTTPS `trycloudflare.com` origin. An unauthenticated request to `/api/documents` must return HTTP 401; `/health` returns API liveness only. Do not tunnel the regular unprotected port 8000.

### Publish the Vercel frontend

1. Use the Vite framework and Root Directory `frontend`. Build: `npm run build`; output: `dist`; install: `npm ci`.
2. Set Production `VITE_API_URL` to the tunnel origin and `VITE_DEMO_AUTH=true`. These settings are public configuration. The Gemini key stays only on the PC's backend, and the demo code is entered by each authorized browser user.
3. Deploy. Ensure the demo launcher's `FrontendOrigin` matches the final stable Vercel production origin. If necessary, stop the demo backend with Ctrl+C and restart it with that origin; keep the tunnel running against port 8001.
4. Open the Vercel page and enter the code from `tmp/demo/access-code.txt`. Verify login, PDF upload, processing, page previews, original PDF opening, questions, citations, visual evidence and deletion. Sign out clears the code from that browser tab. Browsers retain it in session storage until sign-out or the session ends.

The frontend sends authorization headers for API requests and loads protected images/PDFs through authenticated requests. CORS permits only the configured Vercel origin and the required headers. All holders of the shared demo code share this demo library; this is not per-user tenancy or a full account system. Use generated or nonsensitive demo PDFs.

Stop the tunnel and demo backend with Ctrl+C when finished. Stopping either disconnects the public demo. After restarting the tunnel, update Vercel's `VITE_API_URL` and redeploy the frontend. Demo files remain under `tmp/demo/data`; deleting that folder removes this demo library only. To rotate access, stop the demo backend, delete `tmp/demo/access-code.txt`, restart it and share the new code privately.

Hosting this way avoids creating paid cloud resources. Gemini usage is still subject to the account/model's quotas and pricing. Tests, evaluation assets, demo files, access codes and credentials remain excluded from GitHub. Backend and frontend source files remain under 200 lines.
