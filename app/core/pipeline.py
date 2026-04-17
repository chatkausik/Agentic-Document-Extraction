"""Orchestrator: parse → build_schema → extract → evaluate → refine loop.

Yields status events so FastAPI SSE and Streamlit progress bars can subscribe.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Generator, Iterable

from .evaluate import EvalReport, _write_final_report, evaluate, fields_below_threshold, PASS_THRESHOLD
from .extract import extract_many
from .parse import parse_many
from .paths import GOLDEN, SAMPLES, ensure_dirs
from .refine import refine_schema
from .schema_builder import build_schema

logger = logging.getLogger(__name__)

MAX_REFINE_ITERS = 5
NO_GAIN_TOLERANCE = 3  # stop after this many consecutive non-improving iterations


@dataclass
class PipelineEvent:
    stage: str  # parse | build_schema | extract | evaluate | refine | done | error
    message: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PipelineResult:
    final_schema_version: int
    final_accuracy: float
    iterations: int
    history: list[dict[str, Any]]  # [{version, accuracy, change_notes}]
    stopped_reason: str


def run_pipeline(
    pdf_paths: Iterable[str | Path],
    nl_goal: str,
    golden_csv: str | Path = GOLDEN,
    *,
    max_iters: int = MAX_REFINE_ITERS,
    threshold: float = PASS_THRESHOLD,
) -> Generator[PipelineEvent, None, PipelineResult]:
    """Generator that yields ``PipelineEvent``s and returns ``PipelineResult``.

    Usage::
        gen = run_pipeline(paths, goal)
        for evt in gen:
            print(evt)
        # result = gen.value  (in Py>=3.13: via StopIteration.value)
    """
    ensure_dirs()
    pdf_paths = list(pdf_paths)

    # --- Parse ---
    yield PipelineEvent("parse", f"Parsing {len(pdf_paths)} PDFs")
    parsed = parse_many(pdf_paths)
    yield PipelineEvent("parse", "Parsed", {"doc_ids": list(parsed.keys())})

    # --- Build schema from first parsed doc ---
    yield PipelineEvent("build_schema", "Drafting schema from NL goal")
    sample_md = next(iter(parsed.values()))
    schema, version = build_schema(sample_md, nl_goal)
    yield PipelineEvent(
        "build_schema",
        f"schema_v{version} ready",
        {"version": version, "schema": schema},
    )

    history: list[dict[str, Any]] = []
    best_acc = -1.0
    no_gain_streak = 0
    stopped_reason = "max_iters"

    for it in range(1, max_iters + 1):
        # --- Extract ---
        yield PipelineEvent("extract", f"Iter {it}: extracting (schema_v{version})")
        extractions = extract_many(parsed, schema, version)
        yield PipelineEvent("extract", "Extracted", {"doc_ids": list(extractions.keys())})

        # --- Evaluate ---
        yield PipelineEvent("evaluate", f"Iter {it}: evaluating vs golden")
        report = evaluate(extractions, version, golden_csv)
        history.append({
            "version": version,
            "accuracy": report.overall_accuracy,
            "per_field_accuracy": report.per_field_accuracy,
        })
        yield PipelineEvent(
            "evaluate",
            f"accuracy={report.overall_accuracy:.3f}",
            {
                "version": version,
                "accuracy": report.overall_accuracy,
                "per_field_accuracy": report.per_field_accuracy,
                "failures": [f.__dict__ for f in report.failures],
            },
        )

        # --- Check stop conditions ---
        failing = fields_below_threshold(report, threshold)
        if not failing:
            stopped_reason = "all_fields_pass_threshold"
            break

        if report.overall_accuracy > best_acc + 1e-6:
            best_acc = report.overall_accuracy
            no_gain_streak = 0
        else:
            no_gain_streak += 1
            if no_gain_streak >= NO_GAIN_TOLERANCE:
                stopped_reason = "no_gain_escalate"
                break

        if it == max_iters:
            stopped_reason = "max_iters"
            break

        # --- Refine ---
        yield PipelineEvent(
            "refine",
            f"Iter {it}: refining schema (failing={failing})",
            {"failing_fields": failing},
        )
        schema, version, notes = refine_schema(schema, report, parsed)
        history[-1]["change_notes_next"] = notes
        yield PipelineEvent(
            "refine",
            f"schema_v{version} drafted",
            {"version": version, "change_notes": notes},
        )

    result = PipelineResult(
        final_schema_version=version,
        final_accuracy=history[-1]["accuracy"] if history else 0.0,
        iterations=len(history),
        history=history,
        stopped_reason=stopped_reason,
    )
    _write_final_report(report, extractions, history=history)
    yield PipelineEvent("done", f"stopped: {stopped_reason}", asdict(result))
    return result


def main() -> None:
    import json as _json
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    pdfs = sorted(SAMPLES.glob("*.pdf"))
    if not pdfs:
        raise SystemExit(f"No PDFs in {SAMPLES}. Run `make samples` first.")
    goal = (
        "Extract patient name, collection date (ISO), and every complete blood "
        "count metric as a number with its unit (WBC, RBC, hemoglobin, hematocrit, "
        "platelets, MCV, MCH, MCHC)."
    )
    gen = run_pipeline(pdfs, goal)
    result: PipelineResult | None = None
    try:
        while True:
            evt = next(gen)
            print(f"[{evt.stage}] {evt.message}")
    except StopIteration as stop:
        result = stop.value
    print("\n=== RESULT ===")
    print(_json.dumps(asdict(result), indent=2, default=str))


if __name__ == "__main__":
    main()
