"""Draft training labels with the hosted model and reserve human-reviewed holdout ideas."""

import argparse
import json
import random
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

from jobs.finetune.src.annotations import review_rows_for_cards
from services.scorer.src.config import ScorerSettings
from services.scorer.src.model import GeminiHostedBackend, XAIHostedBackend
from shared.schemas import DimensionName, EvidenceItem, IdeaCard, ScoreRequest


def _load_cards(path: Path) -> list[IdeaCard]:
    return [
        IdeaCard.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_dataset(
    cards_path: Path,
    out_dir: Path,
    *,
    backend: Any,
    num_ideas: int = 65,
    eval_ratio: float = 0.2,
    seed: int = 42,
    retries: int = 3,
) -> dict[str, int]:
    """Write real hosted-model training labels and an unlabeled human-review holdout."""
    cards = _load_cards(cards_path)
    if len(cards) < num_ideas:
        raise ValueError(f"Need at least {num_ideas} cards, found {len(cards)}")
    if num_ideas < 15 or not 0 < eval_ratio < 1:
        raise ValueError("Use at least 15 ideas and an eval ratio between zero and one")

    sampled = list(cards)
    random.Random(seed).shuffle(sampled)
    selected = sampled[:num_ideas]
    eval_count = max(10, int(round(num_ideas * eval_ratio)))
    queue_path = out_dir / "annotation_queue.jsonl"
    cards_by_id = {card.id: card for card in cards}
    if queue_path.exists() and queue_path.stat().st_size:
        queue_rows = [
            json.loads(line)
            for line in queue_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        eval_ids = {str(row["idea_id"]).removeprefix("ft_") for row in queue_rows}
        if len(eval_ids) < 10 or not eval_ids.issubset(cards_by_id):
            raise ValueError("Existing annotation queue is invalid or has fewer than 10 ideas")
        eval_cards = [cards_by_id[card_id] for card_id in sorted(eval_ids)]
        train_eligible = [card for card in selected if card.id not in eval_ids]
        if len(train_eligible) < num_ideas - len(eval_cards):
            train_eligible = [card for card in sampled if card.id not in eval_ids]
        train_cards = train_eligible[: num_ideas - len(eval_cards)]
    else:
        eval_cards, train_cards = selected[:eval_count], selected[eval_count:]
        queue_rows = review_rows_for_cards(eval_cards)
    out_dir.mkdir(parents=True, exist_ok=True)

    checkpoint_path = out_dir / "train_drafts_checkpoint.jsonl"
    target_ids = {f"ft_{card.id}" for card in train_cards}
    checkpoint_rows: dict[tuple[str, str], dict[str, Any]] = {}
    if checkpoint_path.exists():
        for line_number, line in enumerate(
            checkpoint_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not line.strip():
                continue
            row = json.loads(line)
            key = (str(row.get("idea_id", "")), str(row.get("dimension", "")))
            if (
                key[0] not in target_ids
                or key in checkpoint_rows
                or row.get("label_model") != backend.model_name
                or row.get("label_source") != "hosted_model_draft"
            ):
                raise ValueError(
                    "Invalid or incompatible training checkpoint at "
                    f"{checkpoint_path}:{line_number}"
                )
            checkpoint_rows[key] = row

    train_rows: list[dict[str, Any]] = []
    total_rows = len(train_cards) * len(DimensionName)
    retryable_statuses = {408, 429, 500, 502, 503, 504}
    for card in train_cards:
        evidence = EvidenceItem(
            evidence_id=f"{card.id}#c0",
            card_id=card.id,
            quote=card.text[:700] or card.summary,
            source=card.source,
            url=card.url,
            retrieved_at=str(card.fetched_at),
        )
        for dimension in DimensionName:
            rubric_path = Path("rubrics") / f"{dimension.value}.yaml"
            rubric_text = json.dumps(
                yaml.safe_load(rubric_path.read_text(encoding="utf-8")), ensure_ascii=False
            )
            request = ScoreRequest(
                dimension=dimension,
                rubric_version=f"{dimension.value}@v1",
                rubric_text=rubric_text,
                idea_text=f"{card.name}: {card.summary}\nProblem: {card.problem}",
                evidence=[evidence],
                features={},
            )
            key = (f"ft_{card.id}", dimension.value)
            if key in checkpoint_rows:
                train_rows.append(checkpoint_rows[key])
                continue

            label: dict[str, Any] | None = None
            last_error: Exception | None = None
            for attempt in range(retries + 1):
                try:
                    parsed = json.loads(backend.generate_score_json(request))
                    if not isinstance(parsed, dict):
                        raise ValueError("Hosted model returned a non-object label")
                    score = float(parsed["score"])
                    confidence = float(parsed["confidence"])
                    ids = set(parsed.get("evidence_ids", []))
                    if (
                        not 0 <= score <= 5
                        or not 0 <= confidence <= 1
                        or not ids
                        or not ids.issubset({evidence.evidence_id})
                        or not str(parsed.get("reason", "")).strip()
                    ):
                        raise ValueError("Hosted label is invalid or not grounded in its evidence")
                    label = parsed
                    break
                except httpx.HTTPStatusError as exc:
                    last_error = exc
                    if exc.response.status_code not in retryable_statuses:
                        raise
                except (
                    httpx.TimeoutException,
                    httpx.TransportError,
                    json.JSONDecodeError,
                    KeyError,
                    TypeError,
                    ValueError,
                ) as exc:
                    last_error = exc
                if attempt < retries:
                    rate_limited = (
                        isinstance(last_error, httpx.HTTPStatusError)
                        and last_error.response.status_code == 429
                    )
                    delay = min((15 if rate_limited else 2) * (2**attempt), 120)
                    print(
                        f"Retrying {card.id}/{dimension.value} after "
                        f"{type(last_error).__name__}; attempt {attempt + 2}/{retries + 1} "
                        f"in {delay}s",
                        flush=True,
                    )
                    time.sleep(delay)
            if label is None:
                raise RuntimeError(
                    f"Unable to draft {card.id}/{dimension.value} after {retries + 1} attempts"
                ) from last_error
            messages = [
                {
                    "role": "system",
                    "content": (
                        f"Score {dimension.value} using {request.rubric_version}. "
                        "Reply with JSON only.\n"
                        f"RUBRIC: {rubric_text}"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"IDEA: {request.idea_text}\nFEATURES: {request.features}\n"
                        f"EVIDENCE: [{evidence.evidence_id}] ({evidence.source}) {evidence.quote}"
                    ),
                },
                {"role": "assistant", "content": json.dumps(label, ensure_ascii=False)},
            ]
            row = {
                    "idea_id": f"ft_{card.id}",
                    "dimension": dimension.value,
                    "label_source": "hosted_model_draft",
                    "label_model": backend.model_name,
                    "checked_by_human": False,
                    "score_request": request.model_dump(mode="json"),
                    "messages": messages,
                }
            train_rows.append(row)
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            with checkpoint_path.open("a", encoding="utf-8") as checkpoint:
                checkpoint.write(json.dumps(row, ensure_ascii=False) + "\n")
                checkpoint.flush()
            print(
                f"Drafted {len(train_rows)}/{total_rows}: {card.id}/{dimension.value}",
                flush=True,
            )

    (out_dir / "train.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in train_rows),
        encoding="utf-8",
    )
    (out_dir / "train_messages.jsonl").write_text(
        "".join(
            json.dumps({"messages": r["messages"]}, ensure_ascii=False) + "\n" for r in train_rows
        ),
        encoding="utf-8",
    )
    checkpoint_path.unlink(missing_ok=True)
    if not queue_path.exists() or queue_path.stat().st_size == 0:
        queue_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in queue_rows),
            encoding="utf-8",
        )
    return {
        "train_ideas": len(train_cards),
        "eval_ideas": len(eval_cards),
        "train_examples": len(train_rows),
        "annotation_rows": len(queue_rows),
        "total_drafted_examples": len(train_rows) + len(queue_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build M10 hosted-draft and review datasets")
    parser.add_argument("--cards", default="data/snapshot/cards.jsonl")
    parser.add_argument("--out-dir", default="jobs/finetune/data")
    parser.add_argument("--num-ideas", type=int, default=65)
    parser.add_argument("--model", default="")
    parser.add_argument("--provider", choices=("gemini", "xai"), default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args()
    settings = ScorerSettings()
    provider = args.provider or settings.hosted_llm_provider
    if provider == "xai":
        api_key = args.api_key or settings.xai_api_key
        model_name = args.model or settings.xai_model
        backend_type = XAIHostedBackend
    else:
        api_key = args.api_key or settings.hosted_llm_api_key
        model_name = args.model or settings.hosted_llm_model
        backend_type = GeminiHostedBackend
    if not api_key:
        required_env = "XAI_API_KEY" if provider == "xai" else "HOSTED_LLM_API_KEY"
        parser.error(f"set --api-key or {required_env} to create real training drafts")
    backend = backend_type(api_key, model_name, args.timeout)
    result = build_dataset(
        Path(args.cards),
        Path(args.out_dir),
        backend=backend,
        num_ideas=args.num_ideas,
        retries=args.retries,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
