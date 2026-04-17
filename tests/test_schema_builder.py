"""Tests for schema_builder helpers that don't need Claude."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from app.core import schema_builder as sb


def test_strip_x_keys_removes_custom_annotations():
    node = {
        "type": "object",
        "properties": {
            "wbc": {"type": "number", "x-unit": "x10^9/L", "x-extraction-hint": "hint"},
        },
    }
    cleaned = sb._strip_x_keys(node)
    assert cleaned["properties"]["wbc"] == {"type": "number"}


def test_versioning_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sb, "SCHEMAS", tmp_path)
    assert sb.latest_version() is None
    assert sb._next_version() == 1

    v1 = sb.save_schema({"type": "object", "properties": {"a": {"type": "string"}}})
    v2 = sb.save_schema({"type": "object", "properties": {"a": {"type": "string"}}})
    assert v1 == 1 and v2 == 2
    assert sb.latest_version() == 2
    assert sb.load_schema(1) == json.loads((tmp_path / "schema_v1.json").read_text())


def test_return_schema_tool_input_is_valid_meta():
    # Our meta-schema itself should be a valid draft-07 schema
    jsonschema.Draft7Validator.check_schema(sb.RETURN_SCHEMA_TOOL_INPUT)
