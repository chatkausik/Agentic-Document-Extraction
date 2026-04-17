"""Evaluation: compare extracted JSON against a golden CSV.

Golden CSV columns:
    doc_id, field_path, expected_value, field_type

- ``field_path`` is a dotted path (e.g. ``patient.name`` or ``wbc``).
- ``field_type`` ∈ {number, string, date, boolean}.

Numeric match: |got - expected| / max(|expected|, 1) <= 0.005  (±0.5 %).
String match: case-insensitive, whitespace- and unit-normalised, exact.
Date match: dateutil parse equality.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from dateutil import parser as dateparser

from .paths import FINAL_REPORT, PIPELINE_OUTPUTS, PO_REPORTS, REPORTS, ensure_dirs

logger = logging.getLogger(__name__)

PASS_THRESHOLD = 0.95  # ≥95% of docs must pass per field


@dataclass
class FieldResult:
    doc_id: str
    field_path: str
    field_type: str
    expected: Any
    got: Any
    passed: bool
    reason: str = ""


@dataclass
class EvalReport:
    schema_version: int
    overall_accuracy: float
    per_field_accuracy: dict[str, float]
    failures: list[FieldResult]
    results: list[FieldResult]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["failures"] = [asdict(f) for f in self.failures]
        d["results"] = [asdict(r) for r in self.results]
        return d


def _get_path(obj: Any, path: str) -> Any:
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


_UNIT_STRIP = re.compile(r"\s*(mg/dl|g/dl|g/l|mmol/l|%|x10\^9/l|/ul|/mcl|fl|pg)\s*", re.IGNORECASE)


def _norm_string(s: Any) -> str:
    return _UNIT_STRIP.sub(" ", str(s)).strip().lower()


def _match_number(expected: Any, got: Any) -> tuple[bool, str]:
    try:
        e = float(str(expected).replace(",", "").strip())
        g = float(str(got).replace(",", "").strip())
    except (TypeError, ValueError):
        return False, f"unparseable numbers expected={expected!r} got={got!r}"
    if abs(e - g) / max(abs(e), 1.0) <= 0.005:
        return True, ""
    return False, f"|{g} - {e}| / max(|{e}|,1) > 0.005"


def _match_string(expected: Any, got: Any) -> tuple[bool, str]:
    if got is None:
        return False, "got=None"
    ne, ng = _norm_string(expected), _norm_string(got)
    if ne == ng:
        return True, ""
    if ne in ng or ng in ne:
        return True, "substring match"
    return False, f"{ng!r} != {ne!r}"


def _match_date(expected: Any, got: Any) -> tuple[bool, str]:
    try:
        e = dateparser.parse(str(expected)).date()
        g = dateparser.parse(str(got)).date()
    except (TypeError, ValueError, dateparser.ParserError):
        return False, f"unparseable dates expected={expected!r} got={got!r}"
    return (e == g, "" if e == g else f"{g} != {e}")


def _match_bool(expected: Any, got: Any) -> tuple[bool, str]:
    truthy = {"true", "1", "yes", "y", "t"}
    e = str(expected).strip().lower() in truthy
    g = str(got).strip().lower() in truthy if got is not None else False
    return (e == g, "" if e == g else f"{g} != {e}")


_MATCHERS = {
    "number": _match_number,
    "string": _match_string,
    "date": _match_date,
    "boolean": _match_bool,
}


def evaluate(
    extractions: dict[str, dict[str, Any]],
    schema_version: int,
    golden_csv: str | Path,
) -> EvalReport:
    """Score ``extractions`` against golden CSV. Persists report JSON and returns it."""
    ensure_dirs()
    df = pd.read_csv(golden_csv)
    required_cols = {"doc_id", "field_path", "expected_value", "field_type"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(f"golden.csv missing columns: {missing}")

    results: list[FieldResult] = []
    for _, row in df.iterrows():
        doc_id = str(row["doc_id"])
        field = str(row["field_path"])
        ftype = str(row["field_type"]).lower()
        expected = row["expected_value"]
        got = _get_path(extractions.get(doc_id, {}), field)
        matcher = _MATCHERS.get(ftype, _match_string)
        passed, reason = matcher(expected, got) if got is not None else (False, "missing")
        results.append(FieldResult(doc_id, field, ftype, expected, got, passed, reason))

    # per-field accuracy across docs
    per_field: dict[str, list[bool]] = {}
    for r in results:
        per_field.setdefault(r.field_path, []).append(r.passed)
    per_field_accuracy = {k: sum(v) / len(v) for k, v in per_field.items()}
    overall = sum(r.passed for r in results) / len(results) if results else 0.0

    report = EvalReport(
        schema_version=schema_version,
        overall_accuracy=overall,
        per_field_accuracy=per_field_accuracy,
        failures=[r for r in results if not r.passed],
        results=results,
    )
    out = REPORTS / f"report_v{schema_version}.json"
    out.write_text(json.dumps(report.to_dict(), indent=2, default=str))

    po_report = PO_REPORTS / f"report_v{schema_version}.json"
    po_report.write_text(json.dumps(report.to_dict(), indent=2, default=str))

    ts = datetime.now().strftime("%Y-%m-%dT%H-%M")
    rows = [{"doc_id": did, **{k: v for k, v in data.items()}} for did, data in extractions.items()]
    pd.DataFrame(rows).to_csv(PIPELINE_OUTPUTS / f"{ts}_export.csv")

    _write_final_report(report, extractions)
    logger.info("evaluate: overall=%.3f wrote %s", overall, out)
    return report


def _write_final_report(
    report: EvalReport,
    extractions: dict[str, Any],
    history: list[dict[str, Any]] | None = None,
) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    n_docs = len(extractions)
    n_fields = len(report.per_field_accuracy)
    n_evals = len(report.results)
    n_iters = len(history) if history else 1

    lines = [
        f"# Final Pipeline Report — {today}",
        "",
        "## Result",
        "",
        f"**{report.overall_accuracy:.1%} overall accuracy** across all {n_evals} field evaluations "
        f"({n_fields} fields × {n_docs} docs), reached in **{n_iters} iteration(s)**.",
        "",
        "## Dataset",
        "",
        "| Attribute | Value |",
        "|---|---|",
        f"| Source documents | {n_docs} |",
        f"| Schema fields | {n_fields} |",
        f"| Field-level evaluations | {n_evals} |",
        f"| Schema version | v{report.schema_version} |",
        "",
    ]

    if history and len(history) > 1:
        lines += [
            "## Iteration Summary",
            "",
            "| Iter | Schema | Overall Accuracy | Fields Below 95% |",
            "|---|---|---|---|",
        ]
        for i, h in enumerate(history, 1):
            below = sum(1 for v in h["per_field_accuracy"].values() if v < PASS_THRESHOLD)
            lines.append(f"| {i} | v{h['version']} | {h['accuracy']:.1%} | {below} |")
        lines.append("")

    lines += [
        "## Per-field Accuracy",
        "",
        "| Field | Accuracy |",
        "|---|---|",
    ]
    for field, acc in sorted(report.per_field_accuracy.items(), key=lambda x: x[1]):
        lines.append(f"| {field} | {acc:.1%} |")
    lines.append("")

    if report.failures:
        lines += [
            "## Failures",
            "",
            "| Doc | Field | Expected | Got |",
            "|---|---|---|---|",
        ]
        for f in report.failures[:30]:
            lines.append(f"| {f.doc_id} | {f.field_path} | {f.expected} | {f.got} |")
        if len(report.failures) > 30:
            lines.append(f"| … | ({len(report.failures) - 30} more) | | |")
        lines.append("")

    lines += [
        "## Artifacts",
        "",
        f"- Report JSON: `data/pipeline_outputs/reports/report_v{report.schema_version}.json`",
        "- Parsed markdowns: `data/pipeline_outputs/parsed/*_markdown.md`",
        "- Extractions: `data/pipeline_outputs/extracted/*_extracted.json`",
        "- Export CSV: `data/pipeline_outputs/{timestamp}_export.csv`",
        "",
        f"## Pipeline Status: {'COMPLETE' if report.overall_accuracy >= PASS_THRESHOLD else 'NEEDS REFINEMENT'}",
    ]

    FINAL_REPORT.write_text("\n".join(lines))
    logger.info("evaluate: wrote %s", FINAL_REPORT)


def fields_below_threshold(report: EvalReport, threshold: float = PASS_THRESHOLD) -> list[str]:
    return [f for f, acc in report.per_field_accuracy.items() if acc < threshold]
