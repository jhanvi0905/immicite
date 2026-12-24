from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://immicite:immicite@localhost:5432/immicite"
    sources_manifest: Path = Path("sources.yaml")
    voyage_api_key: str | None = None
    embedding_model: str = "voyage-3.5"
    embedding_dimensions: int = 1024
    answer_model: str = "claude-sonnet-5-5"
    judge_model: str = "claude-haiku-5-5"
    # Unset, the Anthropic SDK finds credentials itself (ANTHROPIC_API_KEY or `ant auth login`).
    anthropic_api_key: str | None = None
    # US dollars per million (input, output) tokens.
    model_prices: dict[str, tuple[float, float]] = {
        "claude-sonnet-5-5": (2.0, 10.0),
        "claude-opus-5-5": (4.0, 20.0),
        "claude-haiku-5-5": (0.10, 0.50),
    }
