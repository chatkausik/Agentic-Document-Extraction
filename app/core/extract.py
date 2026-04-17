"""Extract API equivalent: parsed markdown + schema → schema-valid JSON instance."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .claude_client import OPUS, extract_json, text_block
from .paths import EXTRACTIONS, PO_EXTRACTED, ensure_dirs

logger = logging.getLogger(__name__)

EXTRACT_SYSTEM = """You are a precise data-extraction agent. Extract fields \
from the supplied parsed document so they match the provided JSON Schema exactly.

Rules:
- Follow each property's `description` and `x-extraction-hint` literally.
- For numbers: return the bare numeric value (no units inside the number). \
  If the schema has `x-unit`, make sure the document's unit matches; if units \
  differ, still return the numeric value as-read and trust the downstream evaluator.
- For dates with `format: date`, return ISO `YYYY-MM-DD`.
- If a value is genuinely absent, return `null` (or omit if not required).
- Never fabricate values. If uncertain between two candidates, pick the one \
  closest to the field's label in the markdown.
"""


def _build_extract_tool_schema(user_schema: dict[str, Any]) -> dict[str, Any]:
    """Claude tool-use `input_schema` must be a plain JSON Schema object.
    We pass the user schema through, stripping our custom `x-*` hints since
    Anthropic's validator may reject unknown keys.
    """
    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if not k.startswith("x-") and k != "$schema"}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node

    cleaned = strip(user_schema)
    # Tool input_schema must be an object schema at the top level
    if cleaned.get("type") != "object":
        cleaned["type"] = "object"
    return cleaned


def extract_one(
    parsed_markdown: str,
    schema: dict[str, Any],
    *,
    doc_id: str,
    model: str = OPUS,
) -> dict[str, Any]:
    """Run a single extraction. Returns the JSON instance."""
    tool_schema = _build_extract_tool_schema(schema)

    # Include the raw schema (with x-hints) in the prompt so Claude sees the hints
    user_prompt = (
        f"Parsed document (markdown):\n---\n{parsed_markdown}\n---\n\n"
        f"Target schema (with any `x-extraction-hint` / `x-unit` annotations):\n"
        f"{json.dumps(schema, indent=2)}\n\n"
        "Call the `return_extraction` tool with the extracted values."
    )
    return extract_json(
        system=EXTRACT_SYSTEM,
        messages=[{"role": "user", "content": [text_block(user_prompt)]}],
        tool_name="return_extraction",
        tool_description="Return the extracted fields as JSON matching the schema.",
        input_schema=tool_schema,
        model=model,
    )


def extract_many(
    parsed: dict[str, str],
    schema: dict[str, Any],
    schema_version: int,
    *,
    model: str = OPUS,
    max_workers: int = 4,
) -> dict[str, dict[str, Any]]:
    """Parallel extraction across docs. Returns ``{doc_id: extraction_dict}``.

    Also persists each to ``storage/extractions/<doc_id>__schema_v{n}.json``.
    """
    ensure_dirs()
    results: dict[str, dict[str, Any]] = {}

    def _job(doc_id: str, md: str) -> tuple[str, dict[str, Any]]:
        logger.info("extract: start %s (schema_v%s)", doc_id, schema_version)
        data = extract_one(md, schema, doc_id=doc_id, model=model)
        out = EXTRACTIONS / f"{doc_id}__schema_v{schema_version}.json"
        out.write_text(json.dumps(data, indent=2))
        payload = json.dumps(data, indent=2)
        (PO_EXTRACTED / f"{doc_id}_extracted.json").write_text(payload)
        md_lines = [f"# Extraction: {doc_id}\n"]
        for k, v in data.items():
            md_lines.append(f"**{k}:** {v}")
        (PO_EXTRACTED / f"{doc_id}_extracted.md").write_text("\n".join(md_lines))
        return doc_id, data

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_job, did, md) for did, md in parsed.items()]
        for f in as_completed(futures):
            doc_id, data = f.result()
            results[doc_id] = data
    return results


def load_extraction(doc_id: str, schema_version: int) -> dict[str, Any]:
    return json.loads((EXTRACTIONS / f"{doc_id}__schema_v{schema_version}.json").read_text())
