"""Unit tests for app/core/evaluate.py — the one piece with hermetic logic
(numeric tolerance, string normalisation, date parsing) that we can test
without hitting the Claude API."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.core.evaluate import (
    _match_date,
    _match_number,
    _match_string,
    evaluate,
    fields_below_threshold,
)


def test_number_within_tolerance():
    ok, _ = _match_number(13.9, 13.94)
    assert ok

def test_number_outside_tolerance():
    ok, _ = _match_number(13.9, 14.2)
    assert not ok

def test_number_rounded_zero_edge():
    # expected=0 → tolerance is absolute 0.005 * max(0,1) = 0.005
    ok, _ = _match_number(0, 0.004)
    assert ok

def test_string_case_and_unit_normalisation():
    ok, _ = _match_string("13.9 g/dL", "13.9 G/DL")
    assert ok

def test_string_substring_match():
    ok, _ = _match_string("Aanya Sharma", "aanya sharma (MRN 12345)")
    assert ok

def test_string_mismatch():
    ok, _ = _match_string("Aanya Sharma", "Ben Okafor")
    assert not ok

def test_date_equality_across_formats():
    ok, _ = _match_date("2025-09-12", "September 12, 2025")
    assert ok

def test_date_mismatch():
    ok, _ = _match_date("2025-09-12", "2025-10-12")
    assert not ok


def test_evaluate_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Point REPORTS at tmp_path to avoid polluting real storage
    from app.core import evaluate as ev_mod
    monkeypatch.setattr(ev_mod, "REPORTS", tmp_path)

    csv_path = tmp_path / "golden.csv"
    with csv_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["doc_id", "field_path", "expected_value", "field_type"])
        w.writerow(["doc1", "patient_name", "Aanya Sharma", "string"])
        w.writerow(["doc1", "wbc", "6.8", "number"])
        w.writerow(["doc1", "collection_date", "2025-09-12", "date"])

    extractions = {
        "doc1": {
            "patient_name": "Aanya Sharma",
            "wbc": 6.81,
            "collection_date": "2025-09-12",
        }
    }
    report = evaluate(extractions, schema_version=1, golden_csv=csv_path)
    assert report.overall_accuracy == 1.0
    assert not report.failures
    assert (tmp_path / "report_v1.json").exists()


def test_evaluate_detects_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.core import evaluate as ev_mod
    monkeypatch.setattr(ev_mod, "REPORTS", tmp_path)

    csv_path = tmp_path / "golden.csv"
    with csv_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["doc_id", "field_path", "expected_value", "field_type"])
        w.writerow(["doc1", "wbc", "6.8", "number"])
        w.writerow(["doc1", "rbc", "4.72", "number"])

    extractions = {"doc1": {"wbc": 6.8, "rbc": 5.20}}  # rbc badly wrong
    report = evaluate(extractions, 1, csv_path)
    assert report.overall_accuracy == 0.5
    assert "rbc" in fields_below_threshold(report)
    assert "wbc" not in fields_below_threshold(report)
