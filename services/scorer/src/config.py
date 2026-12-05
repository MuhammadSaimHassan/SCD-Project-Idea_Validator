"""Environment-backed configuration for M10 Scoring Model server."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class ScorerSettings(BaseSettings):
    """Settings read exclusively from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "scorer"
    environment: str = "development"
    log_level: str = "INFO"

    primary_model_name: str = "scorer-lora@v1"
    model_backend_url: str = ""  # Optional llama.cpp / Ollama URL
    hosted_llm_provider: str = "gemini"
    hosted_llm_api_key: str = ""
    hosted_llm_model: str = "gemini-3.5-flash"
    xai_api_key: str = ""
    xai_model: str = "grok-4.7"
    hosted_llm_as_primary: bool = False
    hosted_llm_min_interval_seconds: float = 0.0
    hosted_input_cost_per_million: float = 0.75
    hosted_output_cost_per_million: float = 4.5
    xai_input_cost_per_million: float = 2.0
    xai_output_cost_per_million: float = 6.0
    request_timeout_seconds: float = 15.0


settings = ScorerSettings()
