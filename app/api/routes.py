"""FastAPI routes exposing the extractor pipeline."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse

from ..core.chat import chat
from ..core.extract import extract_many, load_extraction
from ..core.evaluate import evaluate
from ..core.parse import parse_pdf
from ..core.paths import (
    DOCUMENTS,
    EXTRACTIONS,
    GOLDEN,
    PARSED,
    REPORTS,
    SCHEMAS,
    doc_id_from_path,
    ensure_dirs,
)
from ..core.pipeline import run_pipeline
from ..core.schema_builder import build_schema, latest_version, load_schema
from ..models.schemas import (
    BuildSchemaRequest,
    BuildSchemaResponse,
    ChatRequest,
    ChatResponse,
    EvaluateRequest,
    EvaluateResponse,
    ExtractRequest,
    ExtractResponse,
    ParseResponse,
    RunPipelineRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Simple in-memory registry of active pipeline runs (for SSE streaming).
_pipelines: dict[str, asyncio.Queue] = {}


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/parse", response_model=ParseResponse)
async def parse_endpoint(file: UploadFile = File(...)) -> ParseResponse:
    ensure_dirs()
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only .pdf uploads are supported")
    dest = DOCUMENTS / file.filename
    with dest.open("wb") as fh:
        shutil.copyfileobj(file.file, fh)
    doc_id = doc_id_from_path(dest)
    # Offload blocking Claude call to a thread
    md = await asyncio.to_thread(parse_pdf, dest)
    return ParseResponse(doc_id=doc_id, markdown=md)


@router.get("/documents")
def list_documents() -> dict[str, list[str]]:
    ensure_dirs()
    return {
        "documents": sorted(p.stem for p in DOCUMENTS.glob("*.pdf")),
        "parsed": sorted(p.stem for p in PARSED.glob("*.md")),
    }


@router.get("/parsed/{doc_id}")
def get_parsed(doc_id: str) -> dict[str, str]:
    path = PARSED / f"{doc_id}.md"
    if not path.exists():
        raise HTTPException(404, f"{doc_id} not parsed")
    return {"doc_id": doc_id, "markdown": path.read_text()}


@router.post("/build-schema", response_model=BuildSchemaResponse)
async def build_schema_endpoint(req: BuildSchemaRequest) -> BuildSchemaResponse:
    path = PARSED / f"{req.sample_doc_id}.md"
    if not path.exists():
        raise HTTPException(404, f"{req.sample_doc_id} not parsed")
    sample = path.read_text()
    schema, version = await asyncio.to_thread(build_schema, sample, req.nl_goal)
    return BuildSchemaResponse.model_validate({"version": version, "schema": schema})


@router.get("/schemas")
def list_schemas() -> dict[str, Any]:
    ensure_dirs()
    versions = sorted(
        int(p.stem.split("_v")[1]) for p in SCHEMAS.glob("schema_v*.json")
    )
    return {"versions": versions, "latest": latest_version()}


@router.get("/schemas/{version}")
def get_schema(version: int) -> dict[str, Any]:
    try:
        return load_schema(version)
    except FileNotFoundError:
        raise HTTPException(404, f"schema_v{version} not found")


@router.post("/extract", response_model=ExtractResponse)
async def extract_endpoint(req: ExtractRequest) -> ExtractResponse:
    schema = load_schema(req.schema_version)
    parsed: dict[str, str] = {}
    for did in req.doc_ids:
        p = PARSED / f"{did}.md"
        if not p.exists():
            raise HTTPException(404, f"{did} not parsed")
        parsed[did] = p.read_text()
    results = await asyncio.to_thread(extract_many, parsed, schema, req.schema_version)
    return ExtractResponse(schema_version=req.schema_version, extractions=results)


@router.get("/extractions/{doc_id}/{version}")
def get_extraction(doc_id: str, version: int) -> dict[str, Any]:
    try:
        return load_extraction(doc_id, version)
    except FileNotFoundError:
        raise HTTPException(404, "extraction not found")


@router.post("/evaluate", response_model=EvaluateResponse)
async def evaluate_endpoint(req: EvaluateRequest) -> EvaluateResponse:
    schema_version = req.schema_version
    # Collect every extraction for this schema version
    extractions: dict[str, dict[str, Any]] = {}
    for p in EXTRACTIONS.glob(f"*__schema_v{schema_version}.json"):
        doc_id = p.stem.replace(f"__schema_v{schema_version}", "")
        extractions[doc_id] = json.loads(p.read_text())
    if not extractions:
        raise HTTPException(404, f"No extractions for schema_v{schema_version}")
    csv_path = Path(req.golden_csv_path) if req.golden_csv_path else GOLDEN
    if not csv_path.exists():
        raise HTTPException(404, f"golden CSV not found: {csv_path}")
    report = await asyncio.to_thread(evaluate, extractions, schema_version, csv_path)
    return EvaluateResponse(
        schema_version=schema_version,
        overall_accuracy=report.overall_accuracy,
        per_field_accuracy=report.per_field_accuracy,
        failures=[asdict(f) for f in report.failures],
    )


@router.get("/reports/{version}")
def get_report(version: int) -> dict[str, Any]:
    path = REPORTS / f"report_v{version}.json"
    if not path.exists():
        raise HTTPException(404, f"report_v{version} not found")
    return json.loads(path.read_text())


@router.post("/run-pipeline")
async def start_pipeline(req: RunPipelineRequest) -> dict[str, str]:
    pdf_paths = []
    for did in req.doc_ids:
        pdf = DOCUMENTS / f"{did}.pdf"
        if not pdf.exists():
            raise HTTPException(404, f"{did}.pdf not uploaded")
        pdf_paths.append(pdf)

    pipeline_id = uuid.uuid4().hex
    queue: asyncio.Queue = asyncio.Queue()
    _pipelines[pipeline_id] = queue

    async def runner() -> None:
        loop = asyncio.get_running_loop()
        try:
            def drive() -> None:
                gen = run_pipeline(
                    pdf_paths,
                    req.nl_goal,
                    Path(req.golden_csv_path) if req.golden_csv_path else GOLDEN,
                    max_iters=req.max_iters,
                )
                while True:
                    try:
                        evt = next(gen)
                    except StopIteration as stop:
                        loop.call_soon_threadsafe(
                            queue.put_nowait,
                            {"stage": "result", "message": "result", "data": asdict(stop.value)},
                        )
                        return
                    loop.call_soon_threadsafe(queue.put_nowait, evt.to_dict())

            await asyncio.to_thread(drive)
        except Exception as exc:  # noqa: BLE001
            logger.exception("pipeline failed")
            await queue.put({"stage": "error", "message": str(exc), "data": {}})
        finally:
            await queue.put(None)  # sentinel

    asyncio.create_task(runner())
    return {"pipeline_id": pipeline_id}


@router.get("/events/{pipeline_id}")
async def pipeline_events(pipeline_id: str) -> EventSourceResponse:
    queue = _pipelines.get(pipeline_id)
    if queue is None:
        raise HTTPException(404, f"unknown pipeline {pipeline_id}")

    async def stream() -> AsyncGenerator[dict[str, Any], None]:
        try:
            while True:
                evt = await queue.get()
                if evt is None:
                    break
                yield {"event": evt["stage"], "data": json.dumps(evt, default=str)}
        finally:
            _pipelines.pop(pipeline_id, None)

    return EventSourceResponse(stream())


@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(req: ChatRequest) -> ChatResponse:
    doc_ids = req.doc_ids or sorted(p.stem for p in PARSED.glob("*.md"))
    parsed: dict[str, str] = {}
    for did in doc_ids:
        p = PARSED / f"{did}.md"
        if p.exists():
            parsed[did] = p.read_text()

    extractions: dict[str, Any] = {}
    if req.schema_version is not None:
        for did in doc_ids:
            p = EXTRACTIONS / f"{did}__schema_v{req.schema_version}.json"
            if p.exists():
                import json as _json
                extractions[did] = _json.loads(p.read_text())

    history = [{"role": m.role, "content": m.content} for m in req.history]
    reply = await asyncio.to_thread(chat, req.message, history, parsed, extractions)
    return ChatResponse(reply=reply)
