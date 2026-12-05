"""Environment-backed settings for M3 workflow orchestration."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class OrchestratorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "orchestrator"
    config_dir: Path = Path("./config")
    snapshot_path: Path = Path("data/snapshot/cards.jsonl")
    rubrics_dir: Path = Path("./rubrics")
    kb_url: str = ""
    analyst_url: str = ""
    validators_url: str = ""
    verdict_url: str = ""
    critic_url: str = ""
    agentops_url: str = ""
    agentops_trace_dir: Path = Path("data/traces")
    max_steps: int = 40
    max_cost_usd: float = 0.25
    max_debate_rounds: int = 3
    request_timeout_seconds: float = 20.0


settings = OrchestratorSettings()
