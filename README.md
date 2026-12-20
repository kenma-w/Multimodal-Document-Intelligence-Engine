# Multimodal Document Intelligence Engine

A document question-answering project for text, tables, charts, diagrams and scanned PDFs, with source evidence and abstention when evidence is missing.

## Current implementation

Step 1 provides the Python environment, validated configuration, a FastAPI health endpoint and restricted CORS. Document ingestion, retrieval, model calls and the React frontend will be added in subsequent validated steps. No document evaluation has run yet.

```mermaid
flowchart LR
    Client[Browser or API client] --> API[FastAPI]
    API --> Health[GET /health]
    Env[Environment or .env] --> Config[Validated settings]
    Config --> API
    API --> Data[Local data directory created at startup]
```

## Setup

Use Python 3.13 (tested on Windows). Run commands from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Calling the virtual environment's Python directly avoids PowerShell activation policy restrictions. Dependencies include FastAPI, Pydantic, Uvicorn, PyMuPDF, Docling, Sentence Transformers, FAISS and the official Google Gen AI SDK. Installing Docling and PyTorch requires a substantial initial download. Model weights are downloaded separately when document processing is implemented.

`requirements.txt` pins direct dependencies; `requirements.lock` constrains the complete resolved environment. Both files are needed for installation.

## Step 1 verification

Six automated checks passed: health without credentials, startup storage creation, allowed and rejected browser origins, and positive configuration limits. A live Uvicorn server returned HTTP 200 with `{"status":"ok"}`; OpenAPI advertised `/health`. All major library imports succeeded and `pip check` reported no broken requirements. These checks do not establish PDF processing or model answer accuracy.

Start the backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/health for `{"status":"ok"}` and http://127.0.0.1:8000/docs for Swagger. The health endpoint reports that the API is running; it does not test Gemini credentials or document processing.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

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
| `DATA_DIR` | `data` | Local runtime storage |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed browser origin |
| `GEMINI_INPUT_USD_PER_MILLION` | Unset | Optional verified input token price |
| `GEMINI_OUTPUT_USD_PER_MILLION` | Unset | Optional verified output token price |

The default model is listed in [Google's model lifecycle documentation](https://docs.cloud.google.com/gemini/platform/models/model-versions). Actual access will be checked when integrating Gemini. Pricing remains unset until verified; unknown costs must be reported as null.

## Next steps

Document ingestion, multimodal processing, hybrid retrieval, grounded reasoning, the React frontend, evaluation and final cleanup follow in that order. Each step requires user validation before implementation continues. This version does not yet answer questions or process PDFs.
