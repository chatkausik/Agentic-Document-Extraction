"""Tests for extract helpers that don't need Claude."""
from __future__ import annotations

from app.core.extract import _build_extract_tool_schema


def test_build_extract_tool_schema_strips_x_keys_and_dollar_schema():
    user_schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "CBC",
        "type": "object",
        "properties": {
            "wbc": {"type": "number", "x-unit": "x10^9/L", "description": "white blood cells"},
        },
    }
    cleaned = _build_extract_tool_schema(user_schema)
    assert "$schema" not in cleaned
    assert "x-unit" not in cleaned["properties"]["wbc"]
    assert cleaned["properties"]["wbc"]["description"] == "white blood cells"
    assert cleaned["type"] == "object"


def test_build_extract_tool_schema_forces_object_type():
    cleaned = _build_extract_tool_schema({"properties": {"a": {"type": "string"}}})
    assert cleaned["type"] == "object"
