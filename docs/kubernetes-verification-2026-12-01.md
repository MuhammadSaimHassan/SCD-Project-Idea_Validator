# Kubernetes deployment verification

**Date:** 2026-12-01 (Asia/Karachi)  
**Cluster:** `k3d-idea-validator` (one server, one agent; Kubernetes `v1.35.5+k3s1`)  
**Scope:** local k3d deployment from the current workspace; images use the local `:local` tag.

## Deployment and health

Built the 11 application images with `docker compose build`, imported them into
both k3d nodes, applied `kubectl apply -k k8s`, and restarted the Deployments.
All 11 Deployments reported `successfully rolled out`; final status was 1/1
Ready for agentops, analyst, critic, gateway, kb, orchestrator, scorer, tools,
ui, validators, and verdict. PostgreSQL and Redis StatefulSets were also 1/1
Ready.

In-cluster smoke checks returned:

- Gateway `/ready`: `ready`, database and cache both ready.
- Orchestrator `/ready`: `ready`.
- KB `/ready`: **1,649 cards and 3,540 chunks**.

## Optional Qdrant-backed retrieval update (2026-12-02)

The KB now accepts `VECTOR_STORE_URL`, synchronizes stable chunk vectors into
Qdrant, and uses Qdrant for the dense ranking component of hybrid retrieval.
Memory-backed retrieval remains the default when the setting is blank. The
optional Kubernetes Qdrant StatefulSet was started with persistent collection
data and an ephemeral writable snapshots directory. In-cluster verification
reported the KB ready with `vector_store: qdrant`, 1,649 cards, and 3,540
chunks; the Qdrant collection held 3,540 points. A live `/search` request
returned evidence IDs. On the 22-query retrieval evaluation, vector recall@5
was 1.00 with MRR@5 0.955, while hybrid recall@5 and MRR@5 were both 1.00.
- UI `/health`: `ok`.

The cluster's knowledge PVC initially held the old 182-card snapshot. The
current 1,649-card snapshot was copied through the snapshot-loader pod, and KB
was restarted before the final health check.

The orchestrator readiness probe now has a 10-second timeout because its
readiness endpoint checks five downstream services sequentially. The old
one-second Kubernetes default timed out during rollout even though the endpoint
eventually returned `ready`.

## Network policy checks

The `namespace-default-deny`, `allow-internal-and-dns`, and
`tools-internet-egress` policies were present. Runtime checks confirmed:

- Gateway could resolve `example.com`, while its HTTPS request was blocked.
- Tools reached `https://example.com` and received HTTP 200.

## Resource sample

`kubectl top` captured this idle sample after rollout and KB snapshot refresh;
it is a point-in-time observation, not a load test.

| Node | CPU | CPU use | Memory | Memory use |
| --- | ---: | ---: | ---: | ---: |
| k3d-idea-validator-agent-0 | 420m | 5% | 644Mi | 16% |
| k3d-idea-validator-server-0 | 791m | 9% | 1,229Mi | 32% |

Selected application pod memory at the same sample: KB 115Mi, orchestrator
68Mi, gateway 86Mi, validators 46Mi, tools 43Mi, scorer 40Mi, analyst 38Mi,
critic 38Mi, verdict 37Mi, and agentops 35Mi. `kubectl top pods -n
idea-validator --containers` also reported postgres 37Mi, redis 6Mi, and UI
10Mi.

## Rollout and rollback

Gateway was healthy at the start. Set its image to the deliberately unavailable
`idea-validator/gateway:missing-test-tag`; the rollout timed out as expected
with an `ErrImagePull` pod, while the previous revision kept two replicas
available. `kubectl rollout undo deployment/gateway -n idea-validator`
restored the known-good local image. The rollout completed successfully, and
the final gateway status settled at 1/1 Ready on revision 7.

## Remaining cluster state

At the time of this verification, the `verdict-evaluation` Job was suspended
pending human-labelled data. The labelled verdict dataset is now present at
`eval/verdict/labeled_ideas.jsonl`, and its overlap check against both the
restored fine-tuning training file and the checked evaluation file passed on
2026-12-06. The cluster was not available for a fresh Job run at that check.

## Workspace recheck (2026-12-06)

The Kubernetes API configured in the local kubeconfig did not respond, so this
recheck does not claim the earlier pods, PVCs, Qdrant collection, or evaluation
Job are currently running. The previous runtime observations above remain a
dated record of the 2026-12-01/02 cluster session.

The checked-in snapshot was restored from `data/kb/knowledge.db` using the
project's `IngestionStore.export_snapshot` method. The resulting
`data/snapshot/cards.jsonl` was schema-validated and contains 1,649 cards:
GitHub 550, Hacker News 549, and YC 550. It has 3,540 chunks. All evidence
card IDs cited in `jobs/finetune/data/train.jsonl`,
`jobs/finetune/data/eval_checked.jsonl`, and
`eval/verdict/labeled_ideas.jsonl` were present in the database before export.

The full snapshot was evaluated on all 22 hand-written retrieval queries. The
measured results are in `eval/results/retrieval_full_snapshot.json`: vector
Recall@5/MRR@5 1.0000/0.9545, keyword 1.0000/1.0000, and hybrid 1.0000/1.0000.
This restores the data artifact and makes the retrieval result reproducible
from the checkout, but it does not verify a currently running Kubernetes
deployment.

Repeatability was checked on a temporary copy of the SQLite store by loading
the restored snapshot through `jobs.ingestion.src.run --from-snapshot`. The
second run added 0 cards, dropped 1,649 duplicates, and retained 1,649 cards
with the same source counts. The record is in
`eval/results/ingestion_repeatability.json`.

The evaluation Job, PVC placement, dataset integrity, and generated result were
subsequently rechecked on 2026-12-06. See
[`kubernetes-verification-2026-12-06.md`](kubernetes-verification-2026-12-06.md)
for the fresh runtime record.
