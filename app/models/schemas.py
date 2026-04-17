"""Pydantic request/response models for the FastAPI endpoints."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ParseResponse(BaseModel):
    doc_id: str
    markdown: str


class BuildSchemaRequest(BaseModel):
    sample_doc_id: str = Field(..., description="doc_id of a previously-parsed document")
    nl_goal: str


class BuildSchemaResponse(BaseModel):
    version: int
    schema_: dict[str, Any] = Field(..., alias="schema")

    class Config:
        populate_by_name = True


class ExtractRequest(BaseModel):
    doc_ids: list[str]
    schema_version: int


class ExtractResponse(BaseModel):
    schema_version: int
    extractions: dict[str, dict[str, Any]]  # doc_id -> JSON


class EvaluateRequest(BaseModel):
    schema_version: int
    golden_csv_path: str | None = None  # default: data/golden_eval/golden.csv


class EvaluateResponse(BaseModel):
    schema_version: int
    overall_accuracy: float
    per_field_accuracy: dict[str, float]
    failures: list[dict[str, Any]]


class RunPipelineRequest(BaseModel):
    doc_ids: list[str]
    nl_goal: str
    golden_csv_path: str | None = None
    max_iters: int = 5


class ChatMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = []
    doc_ids: list[str] = []       # empty = use all parsed docs
    schema_version: int | None = None


class ChatResponse(BaseModel):
    reply: str
