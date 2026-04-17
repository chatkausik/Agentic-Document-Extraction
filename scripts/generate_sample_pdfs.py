"""Generate synthetic CBC lab-report PDFs + matching golden.csv.

Run: ``python scripts/generate_sample_pdfs.py``

Each PDF follows the same layout (patient info block + CBC metrics table)
so the schema builder / extractor can generalise. Values are deterministic,
so the golden CSV never drifts.
"""
from __future__ import annotations

import csv
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "data" / "samples"
GOLDEN_DIR = ROOT / "data" / "golden_eval"
GOLDEN_CSV = GOLDEN_DIR / "golden.csv"

# (doc_id, patient_name, collection_date, cbc_values)
REPORTS = [
    (
        "patient_001",
        "Aanya Sharma",
        "2025-09-12",
        {
            "wbc": (6.8, "x10^9/L"),
            "rbc": (4.72, "x10^12/L"),
            "hemoglobin": (13.9, "g/dL"),
            "hematocrit": (41.5, "%"),
            "platelets": (244, "x10^9/L"),
            "mcv": (87.9, "fL"),
            "mch": (29.4, "pg"),
            "mchc": (33.5, "g/dL"),
        },
    ),
    (
        "patient_002",
        "Benjamin Okafor",
        "2025-11-03",
        {
            "wbc": (11.3, "x10^9/L"),
            "rbc": (5.11, "x10^12/L"),
            "hemoglobin": (15.6, "g/dL"),
            "hematocrit": (45.2, "%"),
            "platelets": (298, "x10^9/L"),
            "mcv": (88.4, "fL"),
            "mch": (30.5, "pg"),
            "mchc": (34.5, "g/dL"),
        },
    ),
    (
        "patient_003",
        "Chiara Moretti",
        "2026-01-21",
        {
            "wbc": (4.1, "x10^9/L"),
            "rbc": (4.05, "x10^12/L"),
            "hemoglobin": (11.8, "g/dL"),
            "hematocrit": (36.0, "%"),
            "platelets": (165, "x10^9/L"),
            "mcv": (88.9, "fL"),
            "mch": (29.1, "pg"),
            "mchc": (32.8, "g/dL"),
        },
    ),
]

CBC_LABELS = {
    "wbc": "White Blood Cells (WBC)",
    "rbc": "Red Blood Cells (RBC)",
    "hemoglobin": "Hemoglobin",
    "hematocrit": "Hematocrit",
    "platelets": "Platelets",
    "mcv": "MCV",
    "mch": "MCH",
    "mchc": "MCHC",
}

REFERENCE = {
    "wbc": "4.0 – 11.0",
    "rbc": "4.2 – 5.9",
    "hemoglobin": "12.0 – 17.5",
    "hematocrit": "36 – 52",
    "platelets": "150 – 400",
    "mcv": "80 – 100",
    "mch": "27 – 33",
    "mchc": "32 – 36",
}


def build_pdf(doc_id: str, patient: str, date: str, cbc: dict) -> Path:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    out = SAMPLES / f"{doc_id}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=LETTER, title=f"CBC Report — {patient}")
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("<b>Riverside Clinical Laboratory</b>", styles["Title"]))
    story.append(Paragraph("Complete Blood Count (CBC) Report", styles["Heading2"]))
    story.append(Spacer(1, 12))

    info = [
        ["Patient Name:", patient, "Patient ID:", doc_id.upper()],
        ["Collection Date:", date, "Report Date:", date],
        ["Ordering Provider:", "Dr. R. Nguyen", "Accession #:", f"A-{doc_id[-3:]}-2026"],
    ]
    t = Table(info, colWidths=[110, 160, 100, 120])
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Helvetica", 10),
        ("FONT", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONT", (2, 0), (2, -1), "Helvetica-Bold"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t)
    story.append(Spacer(1, 18))

    story.append(Paragraph("<b>Test Results</b>", styles["Heading3"]))
    rows = [["Test", "Value", "Unit", "Reference Range"]]
    for key, label in CBC_LABELS.items():
        val, unit = cbc[key]
        rows.append([label, f"{val}", unit, REFERENCE[key]])
    tbl = Table(rows, colWidths=[200, 80, 80, 130])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 10),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 10),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 24))
    story.append(Paragraph(
        "<i>Results reviewed and verified by automated analyzer. "
        "Out-of-range values flagged for clinician review.</i>",
        styles["Italic"],
    ))

    doc.build(story)
    return out


def build_golden() -> None:
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    with GOLDEN_CSV.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["doc_id", "field_path", "expected_value", "field_type"])
        for doc_id, patient, date, cbc in REPORTS:
            w.writerow([doc_id, "patient_name", patient, "string"])
            w.writerow([doc_id, "collection_date", date, "date"])
            for key, (val, _unit) in cbc.items():
                w.writerow([doc_id, key, val, "number"])


def main() -> None:
    for doc_id, patient, date, cbc in REPORTS:
        out = build_pdf(doc_id, patient, date, cbc)
        print(f"wrote {out.relative_to(ROOT)}")
    build_golden()
    print(f"wrote {GOLDEN_CSV.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
