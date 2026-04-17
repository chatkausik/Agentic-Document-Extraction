"""Thin wrapper around the Anthropic SDK used by the whole pipeline.

All network calls to Claude funnel through here so we can apply retries,
centralise model selection, and guarantee structured JSON via tool-use.
"""
from __future__ import annotations

import base64
import logging
import os
from pathlib import Path
from typing import Any

from anthropic import Anthropic, APIError, APIStatusError
from dotenv import load_dotenv
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

load_dotenv(override=True)

logger = logging.getLogger(__name__)

OPUS = os.getenv("CLAUDE_MODEL", "claude-opus-4-6")
SONNET = os.getenv("CLAUDE_FAST_MODEL", "claude-sonnet-4-6")

_client: Anthropic | None = None


def client() -> Anthropic:
    """Lazy singleton Anthropic client (keeps import-time cheap for tests)."""
    global _client
    if _client is None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set — copy .env.example to .env")
        _client = Anthropic(api_key=api_key)
    return _client


def pdf_block(path: str | Path) -> dict[str, Any]:
    """Build a Claude `document` content block from a local PDF file."""
    data = Path(path).read_bytes()
    return {
        "type": "document",
        "source": {
            "type": "base64",
            "media_type": "application/pdf",
            "data": base64.standard_b64encode(data).decode("ascii"),
        },
    }


def text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


_RETRY = dict(
    retry=retry_if_exception_type((APIError, APIStatusError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=20),
    reraise=True,
)


@retry(**_RETRY)
def call(
    system: str,
    messages: list[dict[str, Any]],
    model: str = OPUS,
    max_tokens: int = 8000,
) -> str:
    """Plain text completion. Returns the assistant's first text block."""
    resp = client().messages.create(
        model=model,
        system=system,
        messages=messages,
        max_tokens=max_tokens,
    )
    parts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
    return "".join(parts).strip()


@retry(**_RETRY)
def extract_json(
    system: str,
    messages: list[dict[str, Any]],
    tool_name: str,
    tool_description: str,
    input_schema: dict[str, Any],
    model: str = OPUS,
    max_tokens: int = 8000,
) -> dict[str, Any]:
    """Force Claude to emit JSON that validates against ``input_schema``.

    Uses single-tool ``tool_choice`` so the model *must* respond with a
    ``tool_use`` block whose ``input`` satisfies the schema.
    """
    tool = {
        "name": tool_name,
        "description": tool_description,
        "input_schema": input_schema,
    }
    resp = client().messages.create(
        model=model,
        system=system,
        messages=messages,
        max_tokens=max_tokens,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool_name},
    )
    for block in resp.content:
        if getattr(block, "type", None) == "tool_use" and block.name == tool_name:
            return dict(block.input)
    raise RuntimeError(f"Claude did not return a tool_use for {tool_name!r}")
