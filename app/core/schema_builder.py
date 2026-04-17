"""Build Schema API equivalent: NL goal + sample markdown → JSON Schema (draft-07)."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import jsonschema

from .claude_client import OPUS, extract_json, text_block
from .paths import SCHEMAS, ensure_dirs

logger = logging.getLogger(__name__)

# Meta-schema: what "a valid draft-07 extraction schema" must look like *for our use case*.
# Not the full JSON Schema meta-schema — this is deliberately narrow so Claude stays on rails.
RETURN_SCHEMA_TOOL_INPUT: dict[str, Any] = {
    "type": "object",
    "required": ["title", "type", "properties"],
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "type": {"type": "string", "enum": ["object"]},
        "properties": {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "required": ["type", "description"],
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": ["string", "number", "integer", "boolean", "array", "object"],
                    },
                    "description": {"type": "string"},
                    "format": {"type": "string"},
                    "enum": {"type": "array"},
                    "items": {"type": "object"},
                    "properties": {"type": "object"},
                    "x-unit": {"type": "string"},
                    "x-extraction-hint": {"type": "string"},
                },
            },
        },
        "required": {"type": "array", "items": {"type": "string"}},
    },
}

SCHEMA_BUILDER_SYSTEM = """You are a schema-design agent. Given a sample of a \
parsed document and a user's natural-language extraction goal, design a JSON \
Schema (draft-07) that describes the target output.

Guidelines:
- Pick a concise `title` (snake_case nouns).
- Every property MUST have a `description` that an extractor LLM can follow.
- Prefer primitive types. Use `number` for measurements, `string` for names / IDs.
- Use `format: "date"` for ISO dates, `format: "date-time"` for timestamps.
- For measurements, add `x-unit` with the expected unit (e.g. "g/dL", "%").
- For ambiguous labels, add `x-extraction-hint` explaining which row/label to read.
- Put genuinely required fields in `required`. Do not over-require.
- Return a flat object unless the source clearly has nested structures.
- Only include fields the user asked for (explicitly or implicitly via "all metrics").
"""


def _next_version() -> int:
    ensure_dirs()
    existing = [p.stem for p in SCHEMAS.glob("schema_v*.json")]
    nums = [int(m.group(1)) for p in existing if (m := re.match(r"schema_v(\d+)$", p))]
    return (max(nums) + 1) if nums else 1


def build_schema(
    sample_markdown: str,
    nl_goal: str,
    *,
    model: str = OPUS,
    save: bool = True,
) -> tuple[dict[str, Any], int]:
    """Draft a JSON Schema from one sample document + a natural-language goal.

    Returns ``(schema_dict, version)``. Persists to ``schemas/schema_v{n}.json`` if ``save``.
    """
    user_prompt = (
        f"User extraction goal:\n{nl_goal}\n\n"
        f"Sample parsed document (markdown):\n---\n{sample_markdown}\n---\n\n"
        "Design the JSON Schema now. Call the `return_schema` tool with your result."
    )
    schema = extract_json(
        system=SCHEMA_BUILDER_SYSTEM,
        messages=[{"role": "user", "content": [text_block(user_prompt)]}],
        tool_name="return_schema",
        tool_description="Return the final JSON Schema describing fields to extract.",
        input_schema=RETURN_SCHEMA_TOOL_INPUT,
        model=model,
    )
    # Ensure draft-07 marker for downstream validators
    schema.setdefault("$schema", "http://json-schema.org/draft-07/schema#")
    # Sanity check with jsonschema's own validator
    jsonschema.Draft7Validator.check_schema(_strip_x_keys(schema))

    version = _next_version() if save else 0
    if save:
        out = SCHEMAS / f"schema_v{version}.json"
        out.write_text(json.dumps(schema, indent=2))
        logger.info("schema: wrote %s", out)
    return schema, version


def _strip_x_keys(node: Any) -> Any:
    """jsonschema's meta-validator rejects unknown keys at some positions; strip `x-*`."""
    if isinstance(node, dict):
        return {k: _strip_x_keys(v) for k, v in node.items() if not k.startswith("x-")}
    if isinstance(node, list):
        return [_strip_x_keys(v) for v in node]
    return node


def load_schema(version: int) -> dict[str, Any]:
    path = SCHEMAS / f"schema_v{version}.json"
    return json.loads(path.read_text())


def save_schema(schema: dict[str, Any]) -> int:
    """Persist an already-built (e.g. refined) schema as the next version."""
    ensure_dirs()
    version = _next_version()
    (SCHEMAS / f"schema_v{version}.json").write_text(json.dumps(schema, indent=2))
    return version


def latest_version() -> int | None:
    versions = []
    for p in SCHEMAS.glob("schema_v*.json"):
        m = re.match(r"schema_v(\d+)$", p.stem)
        if m:
            versions.append(int(m.group(1)))
    return max(versions) if versions else None
