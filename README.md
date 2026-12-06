# Idea Generator with Go / No-Go (CS4032 SCD Semester Project)

An interactive multi-agent system that helps students **discover** project/startup ideas from public data and **validate** them with a deterministic Go / No-Go Verdict Engine backed by evidence citations, RAG, a pluggable scoring service, AgenticOps, CI/CD, and Kubernetes. The fine-tuned scorer is an optional model backend that must be trained and configured before use.

## Repository Layout

- `shared/schemas/` — Canonical Pydantic v2 models & exported JSON Schemas (`schemas/`)
- `config/` — Weights (`weights.yaml`), thresholds/gates (`thresholds.yaml`), and AgenticOps budgets (`budgets.yaml`)
- `services/` — Independent deployable FastAPI modules (`gateway`, `ui`, `orchestrator`, `scouts`, `tools`, `kb`, `analyst`, `ideation`, `validators`, `scorer`, `verdict`, `critic`, `agentops`)
- `jobs/` — Offline/Cron jobs (`ingestion`, `finetune`, `evaluation`)
- `jobs/finetune/README.md` — M10 hosted label drafting, human review gates, training, serving, and measured benchmarking
- `rubrics/` — Versioned scoring rubrics per dimension
- `eval/` — Retrieval quality gate (`eval/retrieval/`) and verdict tuning sets (`eval/verdict/`)
- `k8s/` — Kubernetes manifests for namespace `idea-validator`
- `docs/` — Stack, API contracts, design decision records (`docs/decisions/`), AI-usage log, and contribution table

## Quickstart (Local Development)

1. The project snapshot at `data/snapshot/cards.jsonl` contains the 1,649-card corpus
   used by the current retrieval and evidence workflows. For a small local
   fixture, copy `eval/retrieval/eval_cards.jsonl` to that path. The SQLite
   knowledge store remains runtime data and is not committed.
2. Copy environment variables and replace the local-only secrets if needed:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Build and start the full service stack, including the M3 orchestrator:
   ```powershell
   $env:IMAGE_TAG = "local"
   docker compose build
   docker compose up -d --wait
   docker compose ps
   ```
4. Open the UI at `http://localhost:3000`; its API proxy is at
   `http://localhost:8000`. The gateway calls M3, which coordinates the KB,
   analyst, idea agents, scorers, deterministic verdict engine, and critic.
5. Run checks and tests:
   ```bash
   ruff check .
   mypy shared services
   pytest
   ```

## Docker Compose (development)

Build and start the local service stack with:

```powershell
$env:IMAGE_TAG = (git rev-parse --short HEAD)
docker compose build
docker compose up -d --wait
docker compose ps
```

Open the UI at `http://localhost:3000`; it proxies API requests to the gateway.
The gateway API is proxied at `http://localhost:8000`. Compose provides
PostgreSQL and Redis, and runs the Python application containers as non-root
users. The gateway waits for PostgreSQL, Redis, and the orchestrator, then runs the Alembic
migration service before becoming healthy. All services use the private
`app` network; only `tools` joins the outbound `tools-egress` network. The UI
reverse-proxy container shares the tools network namespace solely to expose
the fixed UI and gateway proxy ports; it does not provide a general-purpose
forward proxy.
By default, the KB uses an in-memory dense index with BM25 and RRF. To persist
the dense vectors in Qdrant, start the optional profile and configure the KB
before recreating it:

```powershell
$env:VECTOR_STORE_URL = "http://qdrant:6333"
docker compose --profile vector-store up -d qdrant
docker compose up -d --force-recreate kb
```

The KB readiness endpoint reports `vector_store: qdrant` when that backend is
active and degrades if the configured collection becomes unavailable. Leave
`VECTOR_STORE_URL` blank to use the in-memory dense index. Set credentials and
optional source tokens in an ignored `.env` file; never use the local
development defaults in a deployed environment.

The knowledge-base service requires `data/snapshot/cards.jsonl`, which is
runtime data and is not included in the repository. Add the approved snapshot
before starting the stack; KB now fails fast if it is missing. Compose
configuration can be checked without starting containers using
`docker compose config -q`. Use `docker compose logs db-migrate` to inspect
startup schema migrations and `docker compose down` to stop the stack (this
keeps named database volumes).

Check the egress boundary from a service that is not `tools` with:

```powershell
docker compose exec -T gateway python -c "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)"
```

That request should fail because the gateway only has access to the internal
network. The UI edge container shares the tools service network namespace for
fixed reverse-proxy listeners; it has no general proxy route to external hosts.

## Kubernetes (local k3d)

The Kustomize resources are in `k8s/`. The gateway runs Alembic migrations in
an init container before starting. Postgres, Redis, Qdrant, AgenticOps traces,
the KB snapshot, and evaluation inputs use PVCs. The KB currently builds an
in-memory hybrid index; Qdrant is optional and is not included in the default
Kustomize stack because the current retriever does not use it.

The snapshot and labels are intentionally not committed. Create a one-agent
k3d cluster with the bundled Traefik ingress and forward host port 8080:

```powershell
k3d cluster create idea-validator --agents 1 -p "8080:80@loadbalancer"
docker pull busybox:1.36
docker pull postgres:16.16-alpine3.24
docker pull redis:7.4.12-alpine
k3d image import busybox:1.36 postgres:16.16-alpine3.24 redis:7.4.12-alpine -c idea-validator
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/storage.yaml -n idea-validator
kubectl apply -f k8s/snapshot-loader.yaml
kubectl wait --for=condition=Ready pod/kb-snapshot-loader -n idea-validator --timeout=120s
kubectl cp data/snapshot/cards.jsonl idea-validator/kb-snapshot-loader:/data/snapshot/cards.jsonl
kubectl delete pod kb-snapshot-loader -n idea-validator
```

Create the required credentials in your local shell (use URL-safe values for
the database password; never commit these values):

```powershell
$env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString("N")
$env:JWT_SECRET = [guid]::NewGuid().ToString("N")
$env:KB_RELOAD_TOKEN = [guid]::NewGuid().ToString("N")
kubectl create secret generic idea-validator-secrets -n idea-validator `
  --from-literal=POSTGRES_PASSWORD="$env:POSTGRES_PASSWORD" `
  --from-literal=DATABASE_URL="postgresql+psycopg://idea_user:$($env:POSTGRES_PASSWORD)@postgres:5432/idea_validator" `
  --from-literal=JWT_SECRET="$env:JWT_SECRET" `
  --from-literal=KB_RELOAD_TOKEN="$env:KB_RELOAD_TOKEN"
```

Build and import the SHA-tagged images before applying the application resources.
For local development, `local` can be used as the tag:

```powershell
$env:IMAGE_TAG = "local"
docker compose build
k3d image import idea-validator/agentops:local idea-validator/verdict:local `
  idea-validator/scorer:local idea-validator/validators:local idea-validator/critic:local `
  idea-validator/tools:local idea-validator/kb:local idea-validator/analyst:local `
  idea-validator/orchestrator:local `
  idea-validator/gateway:local idea-validator/ui:local -c idea-validator
kubectl apply -k k8s
kubectl get pods -n idea-validator -w
```

If you want Qdrant in Kubernetes, apply `k8s/qdrant.yaml`, then configure the
KB and restart it:

```powershell
kubectl apply -f k8s/qdrant.yaml
kubectl patch configmap idea-validator-config -n idea-validator --type=merge `
  -p '{"data":{"VECTOR_STORE_URL":"http://qdrant:6333"}}'
kubectl rollout restart deployment/kb -n idea-validator
kubectl rollout status deployment/kb -n idea-validator
```

Add a local hosts entry mapping `127.0.0.1 idea-validator.local`, then open
`http://idea-validator.local:8080`. NetworkPolicies deny cross-namespace ingress
and external egress except for the `tools` pods. Validate policy enforcement
from a normal pod and from `tools`; NetworkPolicy requires an enforcing CNI:

```powershell
kubectl exec deployment/gateway -n idea-validator -- python -c "import urllib.request; urllib.request.urlopen('https://example.com',timeout=5)"
kubectl exec deployment/tools -n idea-validator -- python -c "import urllib.request; print(urllib.request.urlopen('https://example.com',timeout=10).status)"
```

The gateway request must fail and the tools request should return HTTP 200.

The evaluation Job is suspended until human labels exist. After copying the
completed, valid `labeled_ideas.jsonl` into the `evaluation-data` PVC, resume it:

```powershell
kubectl apply -f k8s/evaluation-loader.yaml
kubectl wait --for=condition=Ready pod/evaluation-data-loader -n idea-validator --timeout=120s
kubectl cp eval/verdict/labeled_ideas.jsonl idea-validator/evaluation-data-loader:/data/labeled_ideas.jsonl
kubectl delete pod evaluation-data-loader -n idea-validator
kubectl patch job verdict-evaluation -n idea-validator --type=merge -p '{"spec":{"suspend":false}}'
kubectl logs -n idea-validator job/verdict-evaluation
```

For rollout/rollback evidence, update the gateway image and observe the rollout.
Then set a deliberately unavailable tag, confirm the prior pod remains available,
and roll back:

```powershell
kubectl set image deployment/gateway gateway=idea-validator/gateway:new-tag -n idea-validator
kubectl rollout status deployment/gateway -n idea-validator
kubectl set image deployment/gateway gateway=idea-validator/gateway:missing-test-tag -n idea-validator
kubectl rollout status deployment/gateway -n idea-validator --timeout=90s
kubectl rollout undo deployment/gateway -n idea-validator
kubectl rollout status deployment/gateway -n idea-validator
```

Capture actual resource usage under representative validate and discover traffic
before revising the initial requests/limits:

```powershell
kubectl top pods -n idea-validator --containers
kubectl describe pods -n idea-validator
```

The initial requests were sized from a local idle Docker baseline, not a
Kubernetes load test. The selected cluster is currently unavailable in this
environment, so its NetworkPolicy enforcement, Ingress, `kubectl top`, and
rollout/rollback behavior still need to be exercised on a running k3d cluster.
See `docs/container-resource-baseline.md` for the observed Compose idle memory
sample and its limitations.

## AgenticOps and Verdict Evaluation

- Run the local AgenticOps API with
  `uvicorn services.agentops.src.main:app --host 0.0.0.0 --port 8013`.
- Replay a persisted run with
  `python -m services.agentops.src.cli replay <run_id>`. The replay reuses recorded
  tool outputs and reruns the deterministic M11 verdict from its captured request
  and config; it makes no external calls.
- Generate a knowledge-base drift report after ingestion automatically, or run
  `python -m services.agentops.src.drift_cli --previous <old-cards.jsonl> --current <cards.jsonl>`.
  To include verdict-distribution drift, also pass `--previous-verdicts` and
  `--current-verdicts` with JSONL `Verdict` exports.
- Review `eval/verdict/README.md` and add independently labelled, adjudicated
  cases before running `python -m eval.verdict.cli`. The harness refuses to
  fabricate labels and checks the held-out split before it can update verdict
  configuration.

## Jenkins

The Jenkins controller is isolated in `jenkins/docker-compose.yml`. It includes
Python, Node.js, Docker, Docker Compose, and kubectl. Build and start it with:

```powershell
docker compose -f jenkins/docker-compose.yml up -d --build
```

Open `http://localhost:8082` and create a **Multibranch Pipeline** job that uses
the repository root as the Jenkinsfile location. Configure `REGISTRY_HOST` and
`REGISTRY_NAMESPACE` as Jenkins global environment variables, and add a
username/password credential named `container-registry`. Add a Jenkins secret
file credential named `idea-validator-kubeconfig` containing the kubeconfig for
the deployment cluster. The cluster must be reachable from the Jenkins agent,
have its `idea-validator-secrets` and storage prerequisites configured as
described in the Kubernetes section above, and accept images from that registry.

Every branch runs Python lint/type/tests, UI tests, manifest validation, image
builds, and the Compose smoke gate. On `main`, Jenkins also pushes each service
image tagged with both `<build-number>-<12-char-commit>` and the commit SHA,
applies Kubernetes manifests with those release images, waits for all
Deployments, and runs in-cluster readiness smoke checks. Registry and cluster
credentials are used only in those main-branch stages.

The pipeline also runs nightly at `02:00`. The retrieval evaluation always
runs and archives a JUnit report. Verdict evaluation runs only when
`eval/verdict/labeled_ideas.jsonl` exists; missing human labels are reported as
a skip and are never fabricated.

To demonstrate Jenkins failure handling, enable `RUN_INTENTIONAL_FAILURE` on a
one-off build. The pipeline deliberately returns exit code 73 in the final
stage. Save the build number and archived console log for both the successful
run and this intentional failure run; then disable the parameter and run a
normal build.
