# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Generate synthetic sample PDFs for testing
make samples          # python scripts/generate_sample_pdfs.py

# Run the FastAPI backend (port 8000)
make api              # uvicorn app.api.main:app --reload --host 127.0.0.1 --port 8000

# Run the Streamlit UI (port 8501)
make ui               # streamlit run ui/streamlit_app.py

# Run the CLI pipeline end-to-end (no server needed)
make pipeline         # python -m app.core.pipeline

# Run tests
make test             # pytest -q tests/

# Clean generated artifacts
make clean            # removes storage/{documents,parsed,schemas,extractions,reports}
```

## Environment

Copy `.env.example` to `.env` and set:
- `ANTHROPIC_API_KEY` — required
- `CLAUDE_MODEL` — defaults to `claude-opus-4-6` (used for schema building, refinement — heavy ops)
- `CLAUDE_FAST_MODEL` — defaults to `claude-sonnet-4-6` (used for lighter ops)

## Architecture

The system is an agentic document extraction pipeline. Data flows through five sequential stages:

```
PDF → Parse → Markdown → Build Schema → Extract → Evaluate → Refine (loop)
```

1. **Parse** (`app/core/parse.py`) — Sends PDF bytes directly to Claude (native PDF input) if the PDF has embedded text; falls back to Tesseract OCR (`app/core/ocr.py`) for scanned docs. Outputs markdown cached to `storage/parsed/{doc_id}.md`.

2. **Schema Builder** (`app/core/schema_builder.py`) — Takes a natural-language extraction goal + sample parsed doc, asks Claude to produce a JSON Schema (draft-07). Schema versions stored in `storage/schemas/schema_v{n}.json`.

3. **Extract** (`app/core/extract.py`) — Uses Anthropic tool-use with `tool_choice={"type": "tool", "name": tool_name}` to force Claude to emit JSON that validates against the schema. Runs in parallel via `ThreadPoolExecutor`. Results saved to `storage/extractions/{doc_id}__schema_v{n}.json`.

4. **Evaluate** (`app/core/evaluate.py`) — Compares extractions against `data/golden_eval/golden.csv`. Numeric tolerance: ±0.5% relative error. Strings: case-insensitive, unit-stripped, substring match. Dates: parsed via `dateutil`. Reports saved to `storage/reports/report_v{n}.json`.

5. **Refine** (`app/core/refine.py`) — On accuracy < 95%, Claude receives failure snippets (±200 chars around failing field in the source markdown) and proposes schema edits. The pipeline loops up to `MAX_REFINE_ITERS=5` times, stopping early after `NO_GAIN_TOLERANCE=3` consecutive non-improving iterations.

**Orchestrator** (`app/core/pipeline.py`) — Runs the full parse→schema→extract→evaluate→refine loop, yielding `PipelineEvent` objects for both streaming API and CLI consumption.

### Deployment Modes

| Mode | Entry point | Notes |
|------|-------------|-------|
| FastAPI + Streamlit | `app/api/main.py` + `ui/streamlit_app.py` | Interactive; pipeline progress via SSE (`GET /events/{pipeline_id}`) |
| CLI | `app/core/pipeline.py` as `__main__` | Batch; same pipeline, no server needed |

### API Routes (app/api/routes.py)

- `POST /parse`, `/build-schema`, `/extract`, `/evaluate`, `/run-pipeline`
- `GET /documents`, `/schemas`, `/extractions/{doc_id}/{version}`, `/reports/{version}`, `/events/{pipeline_id}`

### Storage Layout

```
storage/
├── documents/     uploaded PDFs
├── parsed/        {doc_id}.md
├── schemas/       schema_v{n}.json
├── extractions/   {doc_id}__schema_v{n}.json
└── reports/       report_v{n}.json
```

`doc_id` is a hash of the original filename, computed in `app/core/paths.py`.

### Non-PDF Input

`app/core/convert.py` converts DOCX, PPTX, HTML, MD, and TXT to PDF before the parse stage.
