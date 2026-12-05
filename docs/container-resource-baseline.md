# Container resource baseline

Captured 2026-11-29 with Docker Engine 29.9.3 and Compose 5.7.1 after the
isolated Compose stack reached healthy status. The KB loaded the local
1,649-card snapshot (3,540 chunks). This is an idle Docker Desktop sample, not
a Kubernetes load test.

| Container | Memory at sample |
|---|---:|
| UI | 6.7 MiB |
| Gateway | 72.1 MiB |
| Tools | 40.8 MiB |
| AgentOps | 34.4 MiB |
| Postgres | 22.0 MiB |
| Redis | 4.3 MiB |
| Analyst | 37.3 MiB |
| KB | 115.5 MiB |
| Scorer | 39.8 MiB |
| Validators | 40.0 MiB |
| Critic | 37.9 MiB |
| Verdict | 37.5 MiB |
| **Total** | **about 488 MiB** |

Qdrant was not included in this sample: the current KB implementation uses an
in-memory index, and Qdrant is an optional Compose profile. The Kubernetes
requests in `k8s/` use the observed idle values with headroom; limits are
provisional ceilings. Ingestion, Qdrant, and evaluation job limits are not
measured. Collect `kubectl top pods -n idea-validator --containers` during
representative Validate and Discover runs before treating the Kubernetes
requests/limits as final.

The configured Kubernetes context did not connect during this run
(`host.docker.internal` failed DNS resolution), so no Kubernetes pod metrics,
NetworkPolicy enforcement, or rollout measurements are claimed.
