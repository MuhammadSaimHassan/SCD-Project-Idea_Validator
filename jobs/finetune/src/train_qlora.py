"""Colab / Kaggle QLoRA fine-tuning script for M10 1.5B scorer model (PEFT + TRL).

Run on a free GPU (Colab T4 or Kaggle P100) after installing:
  pip install torch transformers datasets peft trl bitsandbytes accelerate pyyaml
"""

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

from jobs.finetune.src.annotations import validate_reviewed_labels


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _chat_text(tokenizer: Any, messages: list[dict[str, str]]) -> str:
    return str(tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False))


def load_finetune_config(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid config: {path}")
    return data


def train_qlora(
    config_path: Path,
    train_jsonl: Path,
    eval_jsonl: Path,
    output_dir: Path,
) -> None:
    """Train LoRA adapter on 4-bit quantized base model and merge adapter."""
    train_rows = _read_jsonl(train_jsonl)
    if len(train_rows) < 240 or any(
        row.get("label_source") != "hosted_model_draft" for row in train_rows
    ):
        raise ValueError(
            "Training requires at least 240 hosted-model draft labels; "
            "heuristic seed labels are blocked"
        )
    reviewed_rows = validate_reviewed_labels(eval_jsonl, minimum=60)
    train_ideas = {row["idea_id"] for row in train_rows}
    eval_ideas = {row["idea_id"] for row in reviewed_rows}
    if train_ideas.intersection(eval_ideas):
        raise ValueError("Training and human-reviewed evaluation ideas must be disjoint")

    import torch  # type: ignore[import-not-found]
    from datasets import Dataset  # type: ignore[import-not-found]
    from peft import LoraConfig, PeftModel  # type: ignore[import-not-found]
    from transformers import (  # type: ignore[import-not-found]
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
    )
    from trl import SFTConfig, SFTTrainer  # type: ignore[import-not-found]

    cfg = load_finetune_config(config_path)
    base_model = str(cfg["base_model"])
    lora_cfg = cfg["lora"]
    train_cfg = cfg["training"]

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
    )

    peft_config = LoraConfig(
        r=int(lora_cfg["r"]),
        lora_alpha=int(lora_cfg["lora_alpha"]),
        lora_dropout=float(lora_cfg["lora_dropout"]),
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=list(lora_cfg["target_modules"]),
    )

    eval_records = []
    for row in reviewed_rows:
        req = row["score_request"]
        gold = row["gold"]
        messages = [
            {
                "role": "system",
                "content": f"Score {row['dimension']} using {req['rubric_version']}. "
                f"Rubric: {req['rubric_text']}",
            },
            {
                "role": "user",
                "content": f"IDEA: {req['idea_text']}\nEVIDENCE: "
                + "\n".join(
                    f"[{item['evidence_id']}] ({item['source']}) {item['quote']}"
                    for item in req["evidence"]
                ),
            },
            {"role": "assistant", "content": json.dumps(gold)},
        ]
        eval_records.append({"text": _chat_text(tokenizer, messages)})
    train_records = [{"text": _chat_text(tokenizer, row["messages"])} for row in train_rows]
    ds = {
        "train": Dataset.from_list(train_records),
        "validation": Dataset.from_list(eval_records),
    }

    sft_args = SFTConfig(
        output_dir=str(output_dir / "checkpoints"),
        num_train_epochs=int(train_cfg["num_train_epochs"]),
        per_device_train_batch_size=int(train_cfg["per_device_train_batch_size"]),
        gradient_accumulation_steps=int(train_cfg["gradient_accumulation_steps"]),
        learning_rate=float(train_cfg["learning_rate"]),
        warmup_ratio=float(train_cfg["warmup_ratio"]),
        eval_strategy=str(train_cfg["eval_strategy"]),
        dataset_text_field="text",
        max_length=int(train_cfg.get("max_seq_length", 1024)),
        logging_steps=10,
        save_strategy="epoch",
        fp16=True,
        report_to="none",
    )

    trainer = SFTTrainer(
        model=model,
        args=sft_args,
        train_dataset=ds["train"],
        eval_dataset=ds["validation"],
        peft_config=peft_config,
        processing_class=tokenizer,
    )
    trainer.train()

    adapter_dir = output_dir / "adapter"
    trainer.model.save_pretrained(str(adapter_dir))
    tokenizer.save_pretrained(str(adapter_dir))

    # Merge adapter into FP16 base model for GGUF conversion
    base_fp16 = AutoModelForCausalLM.from_pretrained(
        base_model, torch_dtype=torch.float16, device_map="cpu"
    )
    merged = PeftModel.from_pretrained(base_fp16, str(adapter_dir)).merge_and_unload()
    merged_dir = output_dir / "merged"
    merged.save_pretrained(str(merged_dir))
    tokenizer.save_pretrained(str(merged_dir))
    print(f"Saved merged model to {merged_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train M10 QLoRA scorer on Colab/Kaggle")
    parser.add_argument("--config", default="jobs/finetune/config.yaml")
    parser.add_argument("--train", default="jobs/finetune/data/train.jsonl")
    parser.add_argument("--eval", default="jobs/finetune/data/eval_checked.jsonl")
    parser.add_argument("--out", default="artifacts")
    args = parser.parse_args()
    train_qlora(Path(args.config), Path(args.train), Path(args.eval), Path(args.out))


if __name__ == "__main__":
    main()
