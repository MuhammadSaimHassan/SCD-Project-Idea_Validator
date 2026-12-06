"""Run measured base, fine-tuned, and hosted scorer benchmarks on human labels."""

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from jobs.finetune.src.annotations import validate_reviewed_labels
from services.scorer.src.config import ScorerSettings
from services.scorer.src.model import GeminiHostedBackend, HttpModelBackend
from shared.schemas import ScoreRequest


def _run_model(
    rows: list[dict[str, Any]], backend: Any, name: str, *, cost_per_score: float = 0.0
) -> dict[str, Any]:
    errors: list[float] = []
    within_one = 0
    valid = 0
    grounded = 0
    latencies: list[float] = []
    costs: list[float] = []
    per_case: list[dict[str, Any]] = []
    for row in rows:
        request = ScoreRequest.model_validate(row["score_request"])
        gold = row["gold"]
        started = time.perf_counter()
        raw: str | None = None
        error_message: str | None = None
        try:
            raw = backend.generate_score_json(request)
            prediction = json.loads(raw)
            if not isinstance(prediction, dict):
                raise ValueError("output was not a JSON object")
            score = float(prediction["score"])
            confidence = float(prediction["confidence"])
            ids_value = prediction["evidence_ids"]
            if not isinstance(ids_value, list) or not all(
                isinstance(value, str) for value in ids_value
            ):
                raise ValueError("evidence_ids must be an array of strings")
            ids = list(ids_value)
            if not 0 <= score <= 5 or not 0 <= confidence <= 1:
                raise ValueError("score or confidence outside the schema range")
            if not isinstance(prediction.get("reason"), str) or not prediction["reason"].strip():
                raise ValueError("reason must be a non-empty string")
            valid += 1
            error = abs(score - float(gold["score"]))
            errors.append(error)
            within_one += int(error <= 1)
            available = {item.evidence_id for item in request.evidence}
            is_grounded = bool(ids) and set(ids).issubset(available)
            grounded += int(is_grounded)
            per_case.append(
                {
                    "label_id": row["label_id"],
                    "human_score": float(gold["score"]),
                    "predicted_score": score,
                    "absolute_error": error,
                    "valid_json": True,
                    "grounded_evidence": is_grounded,
                }
            )
        except Exception as exc:  # preserve failed inference as invalid output
            error_message = f"{type(exc).__name__}: {exc}"
            per_case.append(
                {
                    "label_id": row["label_id"],
                    "human_score": float(gold["score"]),
                    "predicted_score": None,
                    "absolute_error": None,
                    "valid_json": False,
                    "grounded_evidence": False,
                    "error": error_message,
                    "raw_output": raw,
                }
            )
        latencies.append((time.perf_counter() - started) * 1000)
        costs.append(float(getattr(backend, "last_cost_usd", cost_per_score)))

    count = len(rows)
    return {
        "model_name": name,
        "examples": count,
        "mae_valid": round(sum(errors) / max(1, len(errors)), 4),
        "within_1_point": round(within_one / count, 4),
        "valid_json_rate": round(valid / count, 4),
        "real_evidence_rate": round(grounded / count, 4),
        "avg_latency_ms": round(sum(latencies) / max(1, count), 2),
        "avg_cost_per_score_usd": round(sum(costs) / max(1, count), 8),
        "cases": per_case,
    }


def run_benchmark(
    eval_path: Path,
    *,
    base_url: str,
    base_model: str,
    finetuned_url: str,
    finetuned_model: str,
    hosted_api_key: str,
    hosted_model: str,
    output_path: Path,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Infer each model on every checked example; no simulated predictions are used."""
    rows = validate_reviewed_labels(eval_path, minimum=60)
    backends = [
        ("base", HttpModelBackend(base_url, base_model, timeout)),
        ("finetuned", HttpModelBackend(finetuned_url, finetuned_model, timeout)),
        ("hosted", GeminiHostedBackend(hosted_api_key, hosted_model, timeout)),
    ]
    results = [_run_model(rows, backend, label) for label, backend in backends]
    case_maps = [{case["label_id"]: case for case in item["cases"]} for item in results]
    failure = None
    for row in rows:
        label_id = row["label_id"]
        base_case, ft_case = case_maps[0][label_id], case_maps[1][label_id]
        if not ft_case["valid_json"] or (
            base_case["valid_json"] and ft_case["absolute_error"] > base_case["absolute_error"]
        ):
            failure = {
                "label_id": label_id,
                "human_score": row["gold"]["score"],
                "base": base_case,
                "finetuned": ft_case,
                "finding": (
                    "Observed fine-tuned output was invalid or had greater absolute score error "
                    "than the base model on this reviewed example."
                ),
            }
            break
    report = {
        "benchmark_kind": "measured_inference",
        "eval_examples": len(rows),
        "human_checked": True,
        "comparison": [
            {key: value for key, value in item.items() if key != "cases"} for item in results
        ],
        "failure_case": failure,
        "per_model_cases": {item["model_name"]: item["cases"] for item in results},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark real scoring model endpoints")
    parser.add_argument("--eval", default="jobs/finetune/data/eval_checked.jsonl")
    parser.add_argument("--base-url", default=os.getenv("BASE_MODEL_URL", ""))
    parser.add_argument("--base-model", default=os.getenv("BASE_MODEL_NAME", "qwen-base"))
    parser.add_argument("--finetuned-url", default=os.getenv("MODEL_BACKEND_URL", ""))
    parser.add_argument(
        "--finetuned-model", default=os.getenv("FINETUNED_MODEL_NAME", "scorer-lora@v1")
    )
    parser.add_argument("--hosted-api-key", default="")
    parser.add_argument("--hosted-model", default="")
    parser.add_argument("--out", default="eval/results/finetune_comparison.json")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()
    settings = ScorerSettings()
    hosted_api_key = args.hosted_api_key or settings.hosted_llm_api_key
    hosted_model = args.hosted_model or settings.hosted_llm_model
    finetuned_url = args.finetuned_url or settings.model_backend_url
    if not args.base_url or not finetuned_url or not hosted_api_key:
        parser.error("set --base-url, --finetuned-url, and --hosted-api-key for a real benchmark")
    report = run_benchmark(
        Path(args.eval),
        base_url=args.base_url,
        base_model=args.base_model,
        finetuned_url=finetuned_url,
        finetuned_model=args.finetuned_model,
        hosted_api_key=hosted_api_key,
        hosted_model=hosted_model,
        output_path=Path(args.out),
        timeout=args.timeout,
    )
    print(json.dumps(report["comparison"], indent=2))


if __name__ == "__main__":
    main()
