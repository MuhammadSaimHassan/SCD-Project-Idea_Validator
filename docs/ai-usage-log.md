# AI use log

This is a new project-specific log. It records assistance verified in this
workspace on 2026-12-06; it does not copy the unrelated log previously removed
from the project. The team should append any earlier AI-assisted work from
their own records before submission. Human reviewers remain responsible for
the labels and adjudications.

| Date | Tool | Task requested | AI assistance used | Human action / verification |
|---|---|---|---|---|
| 2026-12-06 | Codex | Reconcile the knowledge-base snapshot and retrieval evidence | Inspected the local SQLite knowledge store, exported its existing 1,649 cards into the canonical JSONL snapshot using the project schema/export method, and recorded the full-corpus retrieval metrics. | Verified all exported rows against `IdeaCard`, confirmed per-source counts, ran the 22-query retrieval evaluator, and reloaded the snapshot into a temporary copy of the database to confirm zero cards were added on repeat ingestion. |
| 2026-12-06 | Codex | Verify verdict tuning overlap against the fine-tuning data | Ran the verdict evaluator using its default dataset, trace, and both fine-tuning input paths; updated the evaluation decision record with the result. | Reviewed the report: 30 labelled cases, 20 train / 10 holdout, overlap check passed, holdout accuracy stayed at 0.10, and production configuration was not written. |
| 2026-12-06 | Codex | Update deployment and model-serving documentation | Corrected the Kubernetes verification note to distinguish historical cluster observations from the currently unavailable cluster; documented the local Ollama import and benchmark commands. | Reviewed the commands and confirmed the local GGUF and Modelfile are present. |
| 2026-12-06 | Codex | Review the completed base/fine-tuned/hosted model benchmark | Verified the saved 78-example measured-inference report against the terminal results, summarized model quality and runtime, and recorded the observed fine-tuning failure case and hosted API rate-limit issue. | Confirmed all three model entries cover 78 attempts; the fine-tuned model has 78 valid and grounded responses, while 52 hosted requests failed with HTTP 429. |
