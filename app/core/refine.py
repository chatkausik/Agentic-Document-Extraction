"""Schema refinement: analyse failures → propose schema diff → bump version."""
from __future__ import annotations

import json
import logging
from typing import Any

from .claude_client import OPUS, extract_json, text_block
from .evaluate import EvalReport, FieldResult
from .schema_builder import save_schema

logger = logging.getLogger(__name__)

REFINE_SYSTEM = """You are a schema-repair agent. Given a current JSON Schema, \
a list of failing (field, expected, got) triples, and short slices of the raw \
parsed document where each failure occurred, propose a minimal revision of the \
schema that would help the extractor succeed next time.

You can:
- Rewrite a property's `description` or `x-extraction-hint` to be more specific.
- Tighten `type` / `format` / `enum` / `x-unit`.
- Add missing properties that the goal requires but are absent.
- Remove properties that are not present in any source document.

Do NOT change field names arbitrarily — downstream consumers key on them.
Return the FULL revised schema (not a diff).
"""

REFINE_TOOL_INPUT: dict[str, Any] = {
    "type": "object",
    "required": ["revised_schema", "change_notes"],
    "properties": {
        "revised_schema": {"type": "object"},
        "change_notes": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Human-readable bullet list of what changed and why.",
        },
    },
}


def _failure_slices(
    failures: list[FieldResult],
    parsed: dict[str, str],
    window: int = 200,
) -> list[dict[str, Any]]:
    """For each failure, attach a ±window-char slice of the source markdown
    around the first occurrence of the field_path leaf name. Best-effort only."""
    slices = []
    for f in failures:
        leaf = f.field_path.split(".")[-1]
        md = parsed.get(f.doc_id, "")
        idx = md.lower().find(leaf.lower())
        snippet = md[max(0, idx - window) : idx + window] if idx >= 0 else md[:window]
        slices.append({
            "doc_id": f.doc_id,
            "field_path": f.field_path,
            "expected": f.expected,
            "got": f.got,
            "reason": f.reason,
            "source_snippet": snippet,
        })
    return slices


def refine_schema(
    current_schema: dict[str, Any],
    report: EvalReport,
    parsed: dict[str, str],
    *,
    model: str = OPUS,
) -> tuple[dict[str, Any], int, list[str]]:
    """Returns ``(new_schema, new_version, change_notes)``."""
    failures = _failure_slices(report.failures, parsed)
    user = (
        f"Current schema:\n{json.dumps(current_schema, indent=2)}\n\n"
        f"Per-field accuracy (v{report.schema_version}):\n"
        f"{json.dumps(report.per_field_accuracy, indent=2)}\n\n"
        f"Failures with source snippets:\n{json.dumps(failures, indent=2, default=str)}\n\n"
        "Propose a revised schema. Call the `return_revision` tool."
    )
    result = extract_json(
        system=REFINE_SYSTEM,
        messages=[{"role": "user", "content": [text_block(user)]}],
        tool_name="return_revision",
        tool_description="Return the revised schema and a list of change notes.",
        input_schema=REFINE_TOOL_INPUT,
        model=model,
    )
    new_schema = result["revised_schema"]
    new_schema.setdefault("$schema", "http://json-schema.org/draft-07/schema#")
    version = save_schema(new_schema)
    notes = result.get("change_notes", [])
    logger.info("refine: saved schema_v%d with %d change notes", version, len(notes))
    return new_schema, version, list(notes)
