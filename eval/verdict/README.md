# Verdict tuning dataset and evaluation

The evaluation set must contain 25–30 or more ideas not used for fine-tuning.
Both project members label every case independently. Record both reviewers and
the adjudicated human verdict. Use `train` for tuning and keep a preselected
`holdout` split untouched until the tuned configuration is evaluated.

For spreadsheet-based collection, use the prefilled `annotation_cases.csv`
case sheet, or copy `annotation_cases_template.csv` to prepare a different set.
The prefilled sheet contains 25 public project descriptions from the local
snapshot (8 GitHub, 9 Hacker News Show HN, and 8 YC) and uses the existing
course-project profile. These are descriptions of existing public projects,
not blinded, pre-launch ideas; reviewers should judge them against the stated
profile and the supplied evidence, not infer labels from subsequent outcomes.
Give each reviewer a separate blank copy of `review_labels_template.csv` so
they cannot see each other's choices before both are finished. Use the same
case IDs in both copies, then record the agreed outcomes in
`adjudication_template.csv`. These CSVs are collection worksheets; they are not
the final evaluation input.

The populated case sheet is not a labelled dataset. Do not fill reviewer or
adjudication verdicts with generated labels; both members must label
independently, then adjudicate disagreements.

Each non-empty line in `labeled_ideas.jsonl` is one JSON object:

```json
{
  "case_id": "idea-001",
  "split": "train",
  "idea_text": "The student idea being evaluated",
  "request": {
    "idea_id": "human-eval-001",
    "version": 1,
    "run_id": "label-run-001",
    "profile": {},
    "scores": [],
    "gate_inputs": {}
  },
  "labels": [
    {"reviewer": "Member A", "verdict": "GO"},
    {"reviewer": "Member B", "verdict": "PIVOT"}
  ],
  "adjudicated_verdict": "PIVOT",
  "adjudicator": "Member A and Member B"
}
```

`profile`, `scores`, and `gate_inputs` must be complete valid shared-schema
objects. Include all verdict classes: GO, PIVOT (borderline), NO-GO, and
INSUFFICIENT_EVIDENCE (thin evidence). Do not add generated or assumed human
labels. The runner rejects one-reviewer cases, duplicate IDs, missing classes,
overlap with fine-tuning data, or fewer than 25 cases.

Use real, evidence-backed M9/M10 score inputs in each `request`. In a deployed
workflow M3 calls the configured validators and scorer services; a standalone
M3 run uses its deterministic feature-rubric fallback. For a production-quality
tuning benchmark, collect the requests from the deployed M9/M10 workflow and
verify that their six dimension scores cite the supplied evidence. Do not reuse
examples from the fine-tuning files.

Run the evaluation without modifying production configuration:

```powershell
python -m eval.verdict.cli
```

The output includes before and after confusion matrices for both train and
holdout splits, accuracy, and the dangerous “GO when human said NO-GO” count.
The tuner only optimizes on `train`; use `--write-config` only after reviewing
the holdout report with both labelers.
