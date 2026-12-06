# ADR-004: Fresh holdout evaluation; tuned weights not promoted

- **Status:** Accepted
- **Date:** 2026-12-05
- **Context:** ADR-002 keeps the verdict engine deterministic and requires tuning to be checked on a held-out set before production changes. The final dataset contains 30 cases: 20 train and 10 fresh holdout. The two project members independently labeled each case and adjudicated disagreements. The local report is `eval/results/verdict_tuning.json`.
- **Results:**

  | Split | Configuration | Accuracy | GO when human said NO-GO |
  |---|---|---:|---:|
  | Train (20) | Baseline | 0.30 | 0 |
  | Train (20) | Tuned | 0.35 | 0 |
  | Fresh holdout (10) | Baseline | 0.10 | 0 |
  | Fresh holdout (10) | Tuned | 0.10 | 0 |

  The tuner moved 5 weight points from differentiation to demand/pain in the `course_project` preset (`w1` to `w2`); thresholds stayed at `t1`. Holdout accuracy did not improve: only 1 of 10 cases was correct before and after tuning. The evaluator's mechanical `promotion_eligible` flag is `true` because tuning did not regress and the false-GO count stayed at zero. This was not treated as sufficient evidence to promote the weights.
- **Decision:** Keep production weights at `w1` and thresholds at `t1`. `--write-config` was not run. Do not promote `w2` based on this result.
- **Evidence:** `eval/verdict/labeled_ideas.jsonl`, both member review CSVs, `eval/verdict/adjudication_holdout_v2.csv`, `eval/verdict/traces/final-v2/`, `eval/results/verdict_tuning.json`, and the before/after matrix screenshots in `screenshots/`.
- **Checks and limits:**
  - The dataset has 20 training cases and 10 fresh holdout cases; all 10 new holdout cases have independent member labels and adjudication. All 30 request run IDs match case-specific traces: 30 files and 60 tool-call records.
  - Evidence references resolve to the full snapshot. The additional hybrid retrieval corpus used by the builder is the 182-card `eval/retrieval/eval_cards.jsonl`; 51 of the 70 cited card IDs are in that subset, while supplied case citations also reference other snapshot cards. Scores use `feature-rubric-fallback`, not deployed M9/M10 output.
  - On 2026-12-06, `python -m eval.verdict.cli` was rerun with its default inputs. The report records `fine_tuning_overlap_checked: true`; the check included the restored `jobs/finetune/data/train.jsonl` and `jobs/finetune/data/eval_checked.jsonl`. It completed without an overlap error.
  - Most holdout predictions are `INSUFFICIENT_EVIDENCE`; the score inputs and small holdout size limit what this benchmark demonstrates.
  - These 10 holdout cases have now been used to assess tuning. Use a new untouched holdout for any later tuning attempt.
- **AI use:** AI assisted with the evaluation and documentation. The project members completed the verdict reviews and adjudication.
