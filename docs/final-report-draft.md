# SCD Project Report — Draft

> **Status: working draft, not a submission PDF.** Add the missing live
> evidence screenshots, complete the member contribution and historical AI-use
> records, and have both members verify this draft before exporting it to the
> required PDF.

## 1. Summary and architecture

The project implements an idea-generation and validation system with a web UI,
gateway and persistence, an orchestrator, research tools and scouts, a
knowledge base, analyst and idea agents, scoring and validation agents, a
deterministic verdict engine, a critic, and AgenticOps tracing and budget
controls. The verdict engine applies explicit evidence and feasibility gates
and combines six dimension scores. The scorer can call an OpenAI-compatible
local model and has a hosted Gemini backend configured through environment
secrets.

The system is organized as service containers, with PostgreSQL, Redis, and
Qdrant available for state and retrieval. The Kubernetes design restricts
internet egress to the tools service. See `docs/api-contracts.md`,
`docs/stack.md`, and `k8s/` for implementation details.

## 2. Modules and architecture figure

The request path is: UI → gateway/persistence → orchestrator → scouts/tools,
KB/analyst, idea agents, M9/M10 scoring, verdict engine, and critic → verdict
card and trace. The architecture figure shows the service boundaries, shared
storage, telemetry path, and M5-only public internet egress.

![Idea Generator system architecture](architecture.svg)

## 3. Verdict design and tuning

The verdict engine is deterministic. It checks evidence coverage, feasibility,
risk, and duplication before applying the configured dimension weights and
thresholds. It supports GO, PIVOT, NO-GO, and INSUFFICIENT_EVIDENCE and records
what-if and challenge behavior.

The final human-labelled set has 30 distinct ideas: 20 tuning cases and 10
held-out cases. Both project members labelled the cases independently, then
adjudicated them. On 2026-12-06 the official evaluator was rerun against both
`jobs/finetune/data/train.jsonl` and `jobs/finetune/data/eval_checked.jsonl`;
the fine-tuning overlap check passed. Baseline accuracy was 0.30 on train and
0.10 on holdout; tuned accuracy was 0.35 on train and 0.10 on holdout. Both
configurations had zero GO predictions where the human label was NO-GO. The
mechanical promotion flag is true, but holdout performance did not improve,
so the production configuration remains at `w1` / `t1` and the tuned weights
were not promoted. The evaluation also passed the listed behavior checks.

See `eval/results/verdict_tuning.json`, ADR-004, and the before/after matrices
in `screenshots/`.

The worked example from the project brief uses the portfolio profile and six
scores: demand/pain 3.5, competition 2.0, differentiation 3.0, feasibility
4.0, risk 3.5, and learning 4.5. With portfolio weights
`[15, 15, 15, 25, 10, 20]`, the engine returns 70.5 and GO. The sensitivity
check moves feasibility down 20%, producing approximately 69.9 and a
BORDERLINE result because the perturbed scenario would be PIVOT. The original
verdict remains GO and is marked borderline. Applying the suggested what-if
increase to Competition from 2.0 to 3.0 creates version 2 with score 73.5 and
a stable GO. The exact case is asserted in
`services/verdict/tests/test_verdict_engine.py`.

## 4. Knowledge base and retrieval

The checked-in snapshot now contains 1,649 cards: GitHub 550, Hacker News 549,
and YC 550, represented by 3,540 chunks. On 22 hand-written queries, the
full-snapshot evaluator measured Recall@5 of 1.00 for vector, keyword, and
hybrid retrieval. MRR@5 was 0.9545 for vector and 1.00 for both keyword and
hybrid retrieval. The measured results and snapshot checksum are recorded in
`eval/results/retrieval_full_snapshot.json`; the retrieval gate's stored
minimums are in `eval/retrieval/baseline.json`. Repeat ingestion was exercised
against a temporary copy of the store: a second load added 0 cards and retained
the same 1,649-card total and source counts (`eval/results/ingestion_repeatability.json`).

## 5. Fine-tuning

The training set has 312 rows across 52 ideas; the human-reviewed evaluation
set has 78 rows across 13 ideas. QLoRA training of
`Qwen/Qwen2.5-1.5B-Instruct` was run on a Colab Tesla T4 for three epochs
(LoRA rank 16, alpha 32, learning rate 0.0002, batch size 4, gradient
accumulation 4, 4-bit NF4). The recorded run completed 60 optimizer steps,
reported training loss 0.7275 and final evaluation loss 0.4992, and saved a
merged Qwen2.5 1.5B model. A Q4_K_M GGUF is imported locally into Ollama as
`scorer-lora`; model weights are excluded from Git.

The completed measured benchmark is in `eval/results/finetune_comparison.json`.
It ran all 78 human-reviewed scoring rows (13 ideas, six dimensions each)
through the base Qwen model, the fine-tuned Qwen model, and the hosted Gemini
backend. The fine-tuned model was trained on a Colab Tesla T4 and evaluated
locally on CPU. Results are:

| Model | Valid MAE | Within 1 point | Valid JSON | Evidence grounded | Avg. latency | Avg. cost/score |
|---|---:|---:|---:|---:|---:|---:|
| Base Qwen | 2.6591 | 0.0897 | 0.8462 | 0.7564 | 16,617 ms | $0 |
| Fine-tuned Qwen | 2.5192 | 0.1282 | 1.0000 | 1.0000 | 15,288 ms | $0 |
| Hosted Gemini | 1.0000* | 0.2179 | 0.3333 | 0.2308 | 4,357 ms | $0.00034044 |

The experiment completed and the fine-tuned model improved modestly over the
base model: valid MAE decreased from 2.6591 to 2.5192, within-one-point rate
rose from 8.97% to 12.82%, valid JSON rose from 84.62% to 100%, and grounded
evidence rose from 75.64% to 100%. This supports reporting fine-tuning as a
completed experiment, but the score accuracy remains weak: only 10 of 78
fine-tuned outputs were within one point of the human score. Both local models
ran on CPU during inference, with average latency of about 15–17 seconds per
score.

*The hosted model returned valid JSON for 26 of 78 requests and grounded
evidence for 18 of 78. The other 52 requests received HTTP 429 responses. Its
MAE of 1.0 is calculated only over valid outputs, so it is not directly
comparable to the local models' MAE. The hosted model's lower latency and
measured cost are included for reference, alongside its substantial
invalid-output rate.

The observed fine-tuning failure is `card_004d2fc2c680:feasibility`: the human
score was 4.5, the base prediction was 5.0 (absolute error 0.5), and the
fine-tuned prediction was 0.0 (absolute error 4.5). The benchmark contains
this case in its `failure_case` record for the report figure.

## 6. AgenticOps results

The repository contains run traces under `data/traces/` and
`eval/verdict/traces/`. The fresh 2026-12-06 verdict evaluation passed checks
for cited evidence when available (12 cases), budget-cap enforcement, direct
injection blocking, and fetched-text sanitization. That evaluation had no
recorded tool calls available (0), so it does not demonstrate tool-call
coverage; other recorded workflow traces should be shown separately.

Insert current screenshots for the trace viewer, dashboard, drift report, and
budget stop. Describe any measured cost and latency only from captured run
records.

## 7. Platform and delivery

GitHub PRs #2–#9 are merged to `main`. Recent PR and merge GitHub Actions runs
completed successfully; earlier failing runs were followed by successful
runs. The Jenkins pipeline defines lint/type/unit and UI checks, manifest
validation, Compose build/smoke, SHA/release image tags and registry push,
Kubernetes deployment and smoke tests, and scheduled retrieval/verdict
evaluation. The 2026-12-06 Kubernetes verification records 11 application
Deployments and PostgreSQL, Redis, and Qdrant healthy; readiness checks for
Gateway, Orchestrator, and KB; and KB data with 1,649 cards and 3,540 chunks.

The fresh resource sample measured the k3d server at 426m CPU and 1,279Mi
memory (5% and 33% of node capacity) and the agent at 150m CPU and 676Mi
memory (1% and 17%). These are point-in-time measurements, not a load test.
An earlier Docker Compose sample recorded about 488 MiB total container memory
at idle. The NetworkPolicy check blocked Gateway HTTPS egress while allowing M5 Tools to reach
`example.com`; a deliberately bad Gateway image failed rollout and
`kubectl rollout undo` restored the healthy release.

The Kubernetes evaluation Job completed on 2026-12-06 with 30 independently
reviewed verdict cases, and its result is saved in
`eval/results/verdict_tuning_kubernetes.json`. Gateway internet egress was
blocked while Tools could reach `example.com`; an intentional bad-image
rollout failed and rollback restored the healthy Gateway. The UI returned
HTTP 200 through a service port-forward. The configured ingress hostname was
not reachable directly from the host during this run. See
`docs/kubernetes-verification-2026-12-06.md` for measured resource readings
and details. Add screenshots of the real GitHub checks, Docker images and
scan, healthy Compose services, Kubernetes pods, policies, resource sample,
rollback, and green/failing Jenkins runs.

## 8. Limits and next steps

The verdict holdout contains only 10 ideas and accuracy is 0.10, so it does
not establish strong generalization. Verdict tuning used the feature-rubric
fallback in its score inputs, not deployed M9/M10 model outputs. Fine-tuning
and the three-model benchmark are complete as an experiment, but the scorer
still has high error and the hosted comparison had 52 invalid requests. The
local GGUF is served through Ollama; a shared release asset or stable download
URL has not been published. The final report PDF, screenshot pack, contribution
hours and signatures, and complete project-specific AI-use log remain to be
finished.
