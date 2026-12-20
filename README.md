# Multimodal Document Intelligence Engine

A document question-answering project for text, tables, charts, diagrams and scanned PDFs, with source evidence and abstention when evidence is missing.

## Current implementation

Steps 1 through 5 provide the backend: PDF ingestion, multimodal extraction, hybrid retrieval, grounded question answering, numerical calculations and evidence validation. The React frontend, broader evaluation and final cleanup remain. Seven live answer cases have been checked; the full assignment evaluation has not run yet.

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
    Data --> Chunks[Layout-aware chunks with source evidence]
    Chunks --> Vectors[Sentence Transformers and FAISS]
    Chunks --> Lexical[BM25 lexical index]
    Query[Document-scoped search] --> Hybrid[Reciprocal-rank fusion]
    Vectors --> Hybrid
    Lexical --> Hybrid
    Hybrid --> Evidence[Ranked evidence and nearby context]
    Evidence --> Plan[Gemini answer or calculation plan with relevant images]
    Plan --> Ground[Validate source IDs, quotes, cells, values and units]
    Ground --> Arithmetic[Deterministic Decimal calculations when needed]
    Arithmetic --> Support[Gemini evidence support check]
    Support --> Answer[Answer with sources, abstention or clarification]
    API --> Data
    Env[Environment or .env] --> Config[Validated settings]
    Config --> API
```

## Setup

The React frontend is available at http://127.0.0.1:5173. From `frontend/`, run `npm.cmd install` and `npm.cmd run dev` in a second terminal while the backend runs. `npm.cmd run build` creates the production bundle, and `npm.cmd run test:e2e` runs real Edge browser checks against the local services and the generated finance sample in `tmp/validation/finance.pdf`.

The UI supports PDF upload and drag-and-drop, document selection/removal, processing status and retries, page preview/navigation, multiple questions, answer history, source links, highlighted bounds, visual crops, table cells and calculation traces. History is kept in the browser session's memory. The Vite development/preview proxy forwards `/api` to the local backend, keeping credentials on the backend. Desktop and mobile layouts passed a live browser check without JavaScript exceptions.

Use Python 3.13 (tested on Windows). Run commands from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Calling the virtual environment's Python directly avoids PowerShell activation policy restrictions. Dependencies include FastAPI, Pydantic, Uvicorn, PyMuPDF, Docling, ONNX Runtime, Sentence Transformers, FAISS and the official Google Gen AI SDK. Installing Docling and PyTorch requires a substantial initial download. The first upload also downloads local layout, table and OCR model weights. Later uploads reuse cached models. Local ingestion and search work without Gemini; visual understanding and question answering require `GEMINI_API_KEY`.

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

New uploads return HTTP 202 with a generated `doc_id` and `processing` status. Poll `GET /api/documents/{doc_id}` until status becomes `ready` or `failed`. `ready` means local ingestion completed; also check `visual_status` for multimodal extraction and `index_status` for retrieval. Indexes progress from `pending` through `processing` to `ready` or `failed`. Existing documents without an index show `missing`. Questions require completed ingestion and a ready index. Duplicate files return HTTP 200 and `duplicate: true`. Failed ingestion duplicates retain their error; delete and re-upload them to retry.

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
| POST | `/api/documents/{doc_id}/index` | Build, validate or retry the document index |
| POST | `/api/documents/{doc_id}/search` | Retrieve evidence for a query |
| POST | `/api/documents/{doc_id}/ask` | Answer a document question with validated source evidence |

Page numbers are one-based. Bounding boxes use PDF points with the origin at the top left. Images have a maximum edge of 2400 pixels. Tables preserve cell row/column offsets, spans, header flags, header text and source pages in JSON, alongside Markdown. Potential adjacent-page table continuations are linked as candidates; tables remain separate to avoid silently merging unrelated content. Page images and region bounds remain available for later multimodal fallback.

One worker processes documents sequentially, with a bounded waiting queue (HTTP 429 when full). Heavy validation and parsing run outside the API event loop. Interrupted jobs become `failed` on restart. Run a single server instance without `--workers`; multiple processes sharing this local store are unsupported.

## Visual extraction

With a key configured, ingestion automatically finds visual regions using Docling layout, PDF image locations and clustered vector graphics. Scan pages receive page-level interpretation; empty structured tables receive image fallback. Recognized table borders are excluded from vector candidates. Regions are deduplicated, cropped and processed with bounded Gemini concurrency. Text-only digital pages with no detected visual regions require no Gemini calls.

Responses preserve chart axes, legends, categories, values and units; diagram labels and directed relationships; readable image observations; and limitations. Exact chart values require a reported printed label whose number matches the value. Approximate axis readings remain approximate, and unreadable values remain null. Pydantic validates every response. Descriptions are stored as retrieval-ready text, with original pages, crop images, bounding boxes and structured visual data. Existence of a matching label is a consistency check, not proof that the model read the image correctly; question answering must still use the image evidence.

Successful regions are checkpointed and reused for retries with the same document, region and model. Interrupted visual jobs can be retried with `POST /api/documents/{doc_id}/visuals`; local ingestion is retained. Missing credentials or model failures appear in `visual_status` and `visual_error`, rather than as insufficient evidence. Restart the server after changing `.env`. Existing PDFs can use the visual retry endpoint without re-uploading.

Per-region latency, model name and available token usage are recorded. `visual_cost_usd` stays null unless pricing and token counts are available; configured output pricing includes reported thinking tokens. Cached-token pricing is not configured, so responses with cached-token usage have unknown cost. This field describes known recorded API responses, not a billing statement. Pricing is not hardcoded. HTTP retries are limited to transient failures, and permanent errors stop immediately. Document instructions are treated as untrusted data; model tool execution is disabled.

## Retrieval

New uploads are indexed automatically after visual processing. Existing documents can use `POST /api/documents/{doc_id}/index`; it does not rerun parsing or Gemini. If visual processing failed or is unavailable, the index uses the available extracted content and search reports a warning. Retrying visuals also rebuilds the index after content changes.

Native text chunks retain exact source substrings, character offsets and original block bounds. Nearby paragraphs can share a chunk when their page, heading and column geometry agree. Small tables stay whole. Large tables split by row groups with repeated headers; merged row spans stay together, and original cells, units, spans and source pages remain attached. Generated row text is marked `text_origin: table_cells` and does not claim character offsets into the original table Markdown. Meaningful, readable visual descriptions retain their source crop and structured observations.

The model tokenizer limits embedding inputs to its context window (256 tokens for the default MiniLM model), with configurable chunk size and capped overlap. Heading context is included without duplicating a heading at the start of the chunk. Original evidence is preserved separately from embedding text. The first index may download embedding weights; subsequent loads prefer the local model cache with remote code execution disabled.

Normalized embeddings use FAISS inner-product search for cosine similarity. BM25 supplies lexical matches for exact terms, numeric values and identifiers. Reciprocal-rank fusion combines both rankings, with stronger lexical matches breaking tied fusion scores. Duplicate results are removed, then a bounded number of nearby chunks and candidate table continuations can expand context. Search uses only the selected document and makes no Gemini calls.

```json
{
  "query": "Which quarter recorded the largest revenue?",
  "top_k": 3,
  "expand_context": true
}
```

Send that body to `/api/documents/{doc_id}/search` using Swagger. Results contain chunk IDs, page numbers, original evidence IDs, text or table cells, image references, ranking scores and measured retrieval latency. Entries marked `context` were added by expansion rather than ranking. These are retrieved sources, not a generated answer. Scores indicate ranking rather than answer confidence, and weak matches can still require abstention during reasoning. Queries beyond the model's token window are rejected rather than silently truncated.

Indexes use complete generation folders and an atomically replaced manifest. The manifest records the source content hash, chunk settings, embedding model, available cached model revision, dimension and file checksums. Unchanged content reuses existing vectors; model or source changes require reindexing. Missing, stale or damaged indexes return HTTP 409 with retry instructions. Completed indexes survive server restart without reparsing PDFs or regenerating document embeddings. Previous or interrupted generation folders remain until document deletion.

## Question answering

In Swagger, send a request to `/api/documents/{doc_id}/ask`:

```json
{"question": "What is the profit, calculated as revenue minus operating expenses?"}
```

The response includes `answer`, `source_pages`, `evidence`, `evidence_status`, measured `latency_ms`, nullable `estimated_cost_usd`, model name, token usage and stage timings. Numerical answers also include validated operands and a deterministic calculation trace. Evidence contains stored passages, relevant table rows and headers, or visual observations with source image URLs and page bounds. Source pages come from validated evidence, not model-generated page numbers.

The engine retrieves from the selected document, builds a bounded context and attaches relevant chart/diagram images. Gemini proposes cited claims or a calculation plan. The server validates source IDs, exact retrieved quotations, table coordinates and cells, visual data-point indices, numeric values, currencies, scales and page bounds. Chart extrema use min/max calculations. The server renders calculated answers itself and discards any accompanying model prose. A separate model check verifies factual support and whether the selected operands and operation answer the question, using the original relevant images.

Python Decimal arithmetic supports sums, differences, multiplication, division, averages, percentages, percentage change, minimum/maximum and comparisons. A bounded sequence of steps supports expressions such as profit margin. Only validated document operands and earlier step results are allowed; no generated code or `eval` is executed. Compatible lakh/million and similar scales normalize for arithmetic. Incompatible currencies, missing units/scales and division by zero fail validation. Results display at most six decimal places; visual approximation flags are preserved.

Missing evidence can trigger one extra retrieval round with up to two targeted queries. Invalid citations can trigger a correction round, within the same two-plan limit. Ambiguous questions request clarification; unsupported answers return empty evidence and `insufficient`. Citation existence alone never establishes answer correctness. Missing keys and model timeouts, rate limits or invalid responses return HTTP errors (503, 504, 429 or 502), not document abstention. Concurrent answer requests are bounded. No answer history is persisted yet.

Question answering uses at most four relevant images and 32,000 context characters by default. Table aggregation queries expand relevant stored rows when they fit the budget; partial table shape/coverage is exposed to the model. Explicit visual questions abstain when no relevant image is available. Unknown pricing or response token usage yields null cost; a response requiring no model call has zero inference cost. Change `.env` pricing only after verifying the chosen model's rates.

## Verification and limitations

The fast suite passed 29 checks, including upload limits, corrupt/encrypted PDFs, duplicates, persistence, interrupted jobs, queue saturation, API responsiveness, visual caching, exact-label consistency and retry handling. Three real local extraction tests passed for multi-column layout, merged headers, scanned invoice OCR and multi-page table provenance. One real Gemini 3.5 Flash integration test passed on generated chart and diagram pages: Q1-Q4 values were 10, 20, 15 and 30 USD million, and directed relationships were Client -> Gateway -> Database. That run took 207.48 seconds including retries. All 33 checks passed across those runs; `pip check` found no broken requirements. These checks do not establish question-answering accuracy across unseen documents.

A subsequent live multipart upload through Uvicorn completed local ingestion in 13.28 seconds and visual processing in 24.54 seconds. Both source crops returned HTTP 200, and the actual visual outputs matched the generated chart values and directed diagram relationships. Pricing was unset, so the estimated visual cost remained null.

Step 4 passed 42 tests covering real MiniLM embeddings and FAISS retrieval relevance, invoice identifiers, source IDs, document isolation, index reuse, stale and damaged index rejection, long-text coverage, table row groups, headers and continuation context. Live searches correctly ranked revenue paraphrases, an exact invoice ID, the chart evidence on page 1 and the diagram evidence on page 2. Warm searches on the small validation PDFs took 9.96-16.99 ms. A real server restart retained the same index generations and file checksums, and search still worked without regenerating document embeddings. The Gemini integration test was not rerun for this step; the live visual searches used the actual Gemini descriptions already persisted in Step 3.

The final Step 5 suite passed 78 tests, including real Gemini visual regression and a complete generated-PDF answer pipeline with cross-page profit, missing evidence and ambiguity. Seven live API cases passed: profit 40 INR million from pages 1 and 2; profit margin 33.333333%; Q4 revenue 30 USD million; Client -> Gateway -> Database relationships; a table total of 210 for 2025 North/South sales; CEO abstention; and vague-question clarification. Observed model-backed request times ranged from 2.94 to 25.70 seconds on these small samples; clarification without a model call took about 10 ms. These checks are not a broad accuracy benchmark.

OCR currently uses the English recognizer. Low-resolution scans, handwriting and complex tables may fail; pages with little readable text carry a warning for visual review. A table with provenance spanning several pages retains all source pages but leaves ambiguous cell page numbers null. More representative documents and cell-level visual validation are needed before claiming broad merged-cell support. Docling emits upstream deprecation warnings during integration tests. Processing timings include cold model initialization and downloads when applicable; the configured parsing timeout is managed by Docling, not a hard process-kill deadline.

Visual region detection is heuristic and can miss or over-group graphics. Page-level scan fallback costs more than a tight crop. Blurry labels and small crop text remain limitations; higher-resolution targeted rendering and broader visual evaluation are future improvements. Visual descriptions remain model-generated observations and can be wrong. Gemini schema requests omit large array bounds to fit the service's constraint budget; the bounds are still enforced locally.

The compact English embedding model has a short context window. Exact FAISS search and BM25 are sufficient for the configured local document limits, but index files and lexical counts are read on each query. Larger collections would benefit from bounded in-memory index caching. Context expansion and the semantic cutoff are heuristics, not evidence sufficiency checks. Retrieval can miss relevant facts, and bounded context can make global table/page aggregation incomplete. Broader relevance and answer evaluation remains necessary.

Gemini 3.8 Flash and, later, Gemini 3.5 Flash returned service errors or timeouts. Gemini 3.5 Flash-Lite passed the real visual and answer checks and is the current default. Latency and availability remain provider-dependent; failures surface explicitly. Model support checks can share errors with the original model and do not prove correctness. Complex unit algebra and currency conversion are unsupported; multiplication of multiple dimensioned quantities is rejected. Broader testing of line, pie, grouped and stacked charts remains part of the evaluation step.

## Configuration

Configuration loads from the root `.env` file, with environment variables taking precedence. Relative data paths resolve against the repository root. Keep credentials in `.env`, which Git ignores.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | Empty | Required for visual processing and answers; health and local search work without it |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Configurable multimodal model |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Local embedding model |
| `MAX_FILE_SIZE_MB` | `50` | Upload limit |
| `MAX_PAGES` | `100` | Document page limit |
| `TOP_K` | `8` | Retrieval limit |
| `CHUNK_TOKENS` | `180` | Target token count, capped by the embedding model's context window |
| `CHUNK_OVERLAP` | `24` | Token overlap, capped at one third of the effective window |
| `SEMANTIC_MIN_SCORE` | `0.2` | Minimum cosine score for semantic candidates; not an answer-confidence threshold |
| `INGESTION_QUEUE_SIZE` | `3` | Maximum waiting uploads, plus one active job |
| `PARSE_TIMEOUT_SECONDS` | `300` | Docling conversion timeout |
| `RENDER_DPI` | `120` | Page image resolution, from 72 to 200 DPI |
| `VISUAL_WORKERS` | `2` | Maximum simultaneous visual requests, from 1 to 4 |
| `MAX_VISUAL_REGIONS` | `80` | Region limit per document; exceeding it fails visual processing explicitly |
| `GEMINI_TIMEOUT_SECONDS` | `90` | Timeout per Gemini request |
| `GEMINI_ATTEMPTS` | `3` | Maximum attempts for transient failures or invalid output |
| `GEMINI_THINKING_LEVEL` | `LOW` | Visual extraction effort; use `default` for models without thinking-level support |
| `ANSWER_CONCURRENCY` | `2` | Maximum simultaneous answer requests |
| `ANSWER_MAX_IMAGES` | `4` | Relevant source images per answer request |
| `ANSWER_CONTEXT_CHARS` | `32000` | Maximum serialized evidence context |
| `DATA_DIR` | `data` | Local runtime storage |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed browser origin |
| `GEMINI_INPUT_USD_PER_MILLION` | Unset | Optional verified input token price |
| `GEMINI_OUTPUT_USD_PER_MILLION` | Unset | Optional verified output token price |

The default model is listed in [Google's model lifecycle documentation](https://docs.cloud.google.com/gemini/platform/models/model-versions) and was tested with the configured key. Pricing remains unset until verified; unknown costs are reported as null.

## Next steps

The frontend is implemented. Expanded evaluation/reliability work and final cleanup are in progress. Deployment remains deferred.
