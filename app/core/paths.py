"""Central path helpers so every module writes to the same storage tree."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STORAGE = ROOT / "app" / "storage"
DOCUMENTS = STORAGE / "documents"
PARSED = STORAGE / "parsed"
SCHEMAS = STORAGE / "schemas"
EXTRACTIONS = STORAGE / "extractions"
REPORTS = STORAGE / "reports"

DATA = ROOT / "data"
SAMPLES = DATA / "samples"
GOLDEN = DATA / "golden_eval" / "golden.csv"

PIPELINE_OUTPUTS = DATA / "pipeline_outputs"
PO_PARSED = PIPELINE_OUTPUTS / "parsed"
PO_EXTRACTED = PIPELINE_OUTPUTS / "extracted"
PO_REPORTS = PIPELINE_OUTPUTS / "reports"

ROOT_REPORTS = ROOT / "reports"
FINAL_REPORT = ROOT_REPORTS / "final_pipeline_report.md"


def ensure_dirs() -> None:
    for p in (DOCUMENTS, PARSED, SCHEMAS, EXTRACTIONS, REPORTS,
              PO_PARSED, PO_EXTRACTED, PO_REPORTS, ROOT_REPORTS):
        p.mkdir(parents=True, exist_ok=True)


def doc_id_from_path(path: str | Path) -> str:
    return Path(path).stem
