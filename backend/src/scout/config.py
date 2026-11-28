from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables (SCOUT_ prefix)."""

    model_config = SettingsConfigDict(env_prefix="SCOUT_")

    database_url: str = "postgresql+psycopg://scout:scout@localhost:5432/scout"
    redis_url: str = "redis://localhost:6379/0"
    run_migrations: bool = True
    # Cookie `Secure` flag. Enable when serving over HTTPS.
    cookie_secure: bool = False
    # "Remember me" session lifetime.
    remember_me_days: int = 30
    # Server-side lifetime of a non-remembered session (its cookie ends with the browser).
    session_hours: int = 12
    # Versioned prompt files. Defaults to the repo's `prompts/` (or /app/prompts in the image).
    prompts_dir: Path = next(
        (p for p in (Path(__file__).resolve().parents[3] / "prompts", Path("/app/prompts")) if p.is_dir()),
        Path("prompts"),
    )
    # Anthropic API key (plain ANTHROPIC_API_KEY, no SCOUT_ prefix). Unset = ICP creation
    # returns a 503 telling the user to configure it.
    anthropic_api_key: str | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    # LLM model per pipeline stage (SCOUT_LLM_MODEL_<STAGE>).
    llm_model_icp_parse: str = "claude-haiku-5-5"
