"""Sanity tests for the path helpers."""
from __future__ import annotations

from app.core.paths import (
    DATA,
    DOCUMENTS,
    GOLDEN,
    PARSED,
    REPORTS,
    ROOT,
    SAMPLES,
    SCHEMAS,
    doc_id_from_path,
)


def test_root_contains_app_and_data():
    assert (ROOT / "app").is_dir()
    assert (ROOT / "data").is_dir()


def test_storage_paths_are_under_app():
    for p in (DOCUMENTS, PARSED, SCHEMAS, REPORTS):
        assert ROOT in p.parents


def test_data_paths_are_under_data():
    assert DATA in SAMPLES.parents or SAMPLES == DATA / "samples"
    assert DATA in GOLDEN.parents


def test_doc_id_from_path_strips_extension():
    assert doc_id_from_path("/tmp/patient_001.pdf") == "patient_001"
    assert doc_id_from_path("patient_001.pdf") == "patient_001"
