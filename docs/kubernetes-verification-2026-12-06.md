# Fresh Kubernetes Verification — 2026-12-06

This record supersedes the “Workspace recheck” availability note in
`kubernetes-verification-2026-12-01.md` for the runtime state checked on
2026-12-06. The cluster is local k3d on the project laptop; results are a
point-in-time demonstration, not a production-cluster or load-test claim.

## Cluster and workload health

- Started the existing `idea-validator` k3d cluster; both nodes reported
  `Ready` (Kubernetes v1.35.5+k3s1): server and agent.
- Applied the current `k8s/` manifests. All 11 application Deployments settled
  at 1/1 Ready: agentops, analyst, critic, gateway, KB, orchestrator, scorer,
  tools, UI, validators, and verdict. Postgres, Redis, and Qdrant StatefulSet
  pods also ran Ready.
- Readiness endpoints returned `ready` for gateway (database/cache ready),
  orchestrator (40 max steps, 3 debate rounds), and KB (Qdrant vector store).
- KB runtime reported 1,649 cards and 3,540 chunks, with source counts:
  GitHub 550, Hacker News 549, YC 550.
- UI service returned HTTP 200 via `kubectl port-forward` to local port 18080.
  The configured ingress hostname was not reachable directly from the host in
  this run; the UI itself was reachable through the service port-forward.

## NetworkPolicy behavior

- The gateway pod's outbound HTTPS request to `example.com` failed with
  `Connection refused` while the policy set included namespace default deny
  and no gateway internet exception. This is consistent with the intended
  egress restriction; it is not a DNS-resolution test.
- The tools pod reached `https://example.com` and received HTTP 200 under the
  tools internet-egress exception.

## Resources

`kubectl top` captured this idle sample after the evaluation Job completed.
It is a single sample, not a saturation or load test.

| Node | CPU | CPU use | Memory | Memory use |
| --- | ---: | ---: | ---: | ---: |
| k3d-idea-validator-agent-0 | 150m | 1% | 676Mi | 17% |
| k3d-idea-validator-server-0 | 426m | 5% | 1,279Mi | 33% |

Selected container memory from the same sample: KB 136Mi, orchestrator 63Mi,
gateway 84Mi, validators 44Mi, tools 50Mi, scorer 39Mi, analyst 39Mi, critic
38Mi, verdict 38Mi, AgenticOps 35Mi, Postgres 39Mi, Redis 9Mi, Qdrant 56Mi,
and UI 7Mi. The temporary evaluation-data-loader used 5Mi.

## Rollout and rollback

The gateway rollout was deliberately given a nonexistent image tag,
`idea-validator/gateway:missing-test-tag`. The rollout timed out as expected
with an `ErrImagePull` pod while its previous replica remained Ready. A rollout
undo restored `idea-validator/gateway:local`; Kubernetes reported the rollback
successful and gateway returned to 1/1 Ready. The deliberate failing image was
not left deployed.

## Verdict evaluation Job

The evaluation Job initially could not schedule because its local-path PVCs
were pinned to different k3d nodes. The evaluation data PVC was recreated on
the agent node, where the AgenticOps traces PVC resides. The first execution
then revealed the image lacked the two fine-tuning files needed by the overlap
check. Those inputs were added to the same evaluation PVC and mounted at
`/app/jobs/finetune/data` using `subPath: finetune` in `k8s/jobs.yaml`.

The rerun completed successfully (1/1). Input validation in the generated
report confirms 30 independent-review cases, 20 train / 10 holdout, and a
successful fine-tuning overlap check against both training and checked eval
sets. The source dataset has 30 rows and SHA-256
`6772eeb97b7fd309a6b1a178c4e6d1c89805acb8c0514c12478884f7d9daffa9`; the PVC
copy matched that hash. The result is preserved at
`eval/results/verdict_tuning_kubernetes.json`.

| Split | Baseline accuracy | Tuned accuracy | GO on human NO-GO (baseline / tuned) |
| --- | ---: | ---: | ---: |
| Train (20) | 0.30 | 0.35 | 0 / 0 |
| Fresh holdout (10) | 0.10 | 0.10 | 0 / 0 |

The evaluator marks `promotion_eligible: true` because its implemented gate
requires no increase in unsafe GO-on-NO-GO outcomes and no reduction in holdout
accuracy; both are tied here. Holdout accuracy is still only 0.10, so this flag
is not evidence of good generalization or production readiness. Behavior checks
passed for cited evidence when available (12 cases), budget cap enforcement,
blocking direct injection input, and sanitizing fetched-text injection. The
report had no recorded tool calls available (0); this run does not claim
recorded tool-call coverage.

## Contribution attribution check

`docs/contribution-table.md` records the requested GitHub-based attribution:
branches and merged PRs authored from `MuhammadSaimHassan` are assigned to Saim
Hassan, and branches/PRs authored from `Muhammad-Hassan-786` are assigned to
Muhammad Hassan. Each account authored four merged feature PRs and approved the
other member's four. This is a branch/PR authorship split; it does not establish
equal time or effort. Hours and signatures remain for the team to fill from
actual records.

## Reproducibility details and limits

Commands used included `kubectl get nodes`, `kubectl get deployments,pods -n
idea-validator`, `kubectl top nodes`, `kubectl top pods -n idea-validator
--containers`, service readiness requests, the egress requests above,
`kubectl rollout status` / `kubectl rollout undo`, and the
`verdict-evaluation` Job. Docker Compose's idle check stack and Jenkins were
stopped to free laptop memory; their volumes were preserved. The local cluster
remains running. The evaluation loader pod and completed Job are left in place
so the result remains available on the PVC; no branch was committed or pushed
as part of this verification.
