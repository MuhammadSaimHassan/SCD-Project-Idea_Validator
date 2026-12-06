# Jenkins run evidence — 6 December 2026

Jenkins job: `Idea-Validator` at `http://localhost:8082/job/Idea-Validator/`.
The controller ran a single `WorkflowJob` with an inline pipeline definition matching the repository Jenkinsfile stages and used the local project working copy. The pipeline evidence is saved in this directory alongside the archived JUnit, manifest, and Compose logs.

## Runs

| Build | Trigger / parameter | Result | Relevant stages |
|---:|---|---|---|
| [#27](http://localhost:8082/job/Idea-Validator/27/) | Timer trigger; `RUN_INTENTIONAL_FAILURE=false` | **SUCCESS** | Toolchain, Python lint/type/tests, UI, manifest, Compose smoke, and nightly retrieval/verdict evaluation passed. This is the scheduled evaluation record. |
| [#28](http://localhost:8082/job/Idea-Validator/28/) | Manual; false | **FAILURE** | Ruff scanned the temporary report-builder helper under `tmp/`. The helper was moved out of the repository's `.py` scan path. See `build-28-failure-lint-helper/console.log`. |
| [#29](http://localhost:8082/job/Idea-Validator/29/) | Manual; false | **FAILURE** | Ruff found a missing comma after `fp16=True` in `jobs/finetune/src/train_qlora.py`. The comma was added before the passing run. See `build-29-failure-trainer-syntax/console.log`. |
| [#30](http://localhost:8082/job/Idea-Validator/30/) | Manual; false | **SUCCESS** | Python lint/type/66 tests, UI typecheck/tests/build, manifest validation, and Compose health/smoke checks passed. JUnit: 66 tests, 0 failures, 0 errors. |
| [#31](http://localhost:8082/job/Idea-Validator/31/) | Manual; `RUN_INTENTIONAL_FAILURE=true` | **EXPECTED FAILURE** | Python, UI, manifest, and Compose stages passed; `Intentional failure demonstration` exited with code 73 as designed. The console contains the explicit intentional-failure message. |

The unintentional failures (#28 and #29) were fixed, and the later passing build (#30) confirms the corrected working copy passes the ordinary pipeline. Build #31 is the required controlled failure demonstration.

## Artifacts

- `build-27-nightly/`: timer-triggered console, test report, Compose log, rendered Kubernetes manifests, and scheduled retrieval/verdict evaluation results.
- `build-30-success/`: passing console, 66-test JUnit report, Compose log, and rendered Kubernetes manifests.
- `build-31-intentional-failure/`: controlled-failure console and the artifacts archived before the final demonstration stage.
- `build-28-failure-lint-helper/console.log` and `build-29-failure-trainer-syntax/console.log`: the two diagnosed failure runs.

## Delivery-stage limit

The local Jenkins job is a single `WorkflowJob`, and these builds had no `BRANCH_NAME=main` context. Consequently, the `Prepare release tags`, registry push, Kubernetes deploy, and Kubernetes smoke stages were skipped. The standalone `Jenkinsfile` is also still untracked in the local working tree. The scheduled evaluation is evidenced by timer build #27, and Compose smoke is evidenced by builds #27, #30, and #31. To demonstrate registry publication and deployment inside Jenkins, commit the Jenkinsfile, configure a `main` multibranch build with the required registry and kubeconfig credentials, then retain its run and logs. The separate local-cluster verification is recorded in `docs/kubernetes-verification-2026-12-06.md`.
