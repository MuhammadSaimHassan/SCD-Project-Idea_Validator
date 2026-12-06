# Fine-tuned scorer artifact and local serving

## Artifact status

The project trained and merged a QLoRA fine-tune of Qwen2.5 1.5B Instruct,
then converted the merged model to a Q4_K_M GGUF for CPU serving. The GGUF is
kept outside Git at `artifacts/scorer-1.5b/scorer-1.5b-Q4_K_M.gguf` (986,048,160
bytes on the workstation used for the recorded local import). Do not commit the
weight file. The current copy is a local demo artifact; no public release or
download URL has been configured yet.

## Import into Ollama on Windows

The following paths are the tested workstation setup. Choose another
non-system drive if `F:` is unavailable:

```powershell
$env:OLLAMA_INSTALL_DIR = 'F:\Ollama'
$env:OLLAMA_MODELS = 'F:\OllamaModels'
```

Ensure the GGUF is beside `Modelfile`, then import it from that directory:

```powershell
Set-Location 'E:\course\SEM-5-Course\SCD\project\artifacts\scorer-1.5b'
& 'F:\Ollama\ollama.exe' create scorer-lora -f .\Modelfile
& 'F:\Ollama\ollama.exe' list
& 'F:\Ollama\ollama.exe' run scorer-lora 'Reply with only OK.'
```

The base comparison model is `qwen2.5:1.5b`; download it once with:

```powershell
& 'F:\Ollama\ollama.exe' pull qwen2.5:1.5b
```

Ollama's OpenAI-compatible routes are under `/v1`. The project's
`HttpModelBackend` appends `/v1/chat/completions` to `MODEL_BACKEND_URL`, so set
`MODEL_BACKEND_URL` to the server base `http://localhost:11434` (without `/v1`)
and `PRIMARY_MODEL_NAME` to `scorer-lora`. If the scorer runs in a container,
use a host address reachable from that container (for Docker Desktop this is
commonly `http://host.docker.internal:11434`).
Keep `HOSTED_LLM_API_KEY` only in the local `.env` or secret store; never add
the key to this document.

## Benchmark command

After Ollama is running with both models and the hosted key is configured in
`.env`, run from the repository root:

```powershell
python -m jobs.finetune.src.evaluate_models `
  --eval jobs/finetune/data/eval_checked.jsonl `
  --base-url http://localhost:11434 `
  --base-model qwen2.5:1.5b `
  --finetuned-url http://localhost:11434 `
  --finetuned-model scorer-lora `
  --out eval/results/finetune_comparison.json `
  --timeout 120
```

The evaluator uses the hosted Gemini settings from `.env`, scores all 78
human-reviewed rows, and writes its report only after all three models finish.
Do not use an older report as the result of a run that is still in progress.

## Sharing the artifact

To serve this model on another machine, first transfer the GGUF through an
approved artifact store or publish it as a GitHub Release asset, then place the
download beside `Modelfile` and run the import commands above. A release asset
or stable download URL is not present yet; the local ignored file alone is not
available to other team members or CI.
