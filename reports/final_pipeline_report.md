# Final Pipeline Report — 2026-04-17

## Result

**100.0% overall accuracy** across all 35 field evaluations (7 fields × 5 docs), reached in **1 iteration(s)**.

## Dataset

| Attribute | Value |
|---|---|
| Source documents | 5 |
| Schema fields | 7 |
| Field-level evaluations | 35 |
| Schema version | v14 |

## Per-field Accuracy

| Field | Accuracy |
|---|---|
| bulletin_month | 100.0% |
| final_action_date_eb1_india | 100.0% |
| final_action_date_eb2_india | 100.0% |
| final_action_date_eb3_india | 100.0% |
| filing_date_eb1_india | 100.0% |
| filing_date_eb2_india | 100.0% |
| filing_date_eb3_india | 100.0% |

## Artifacts

- Report JSON: `data/pipeline_outputs/reports/report_v14.json`
- Parsed markdowns: `data/pipeline_outputs/parsed/*_markdown.md`
- Extractions: `data/pipeline_outputs/extracted/*_extracted.json`
- Export CSV: `data/pipeline_outputs/{timestamp}_export.csv`

## Pipeline Status: COMPLETE