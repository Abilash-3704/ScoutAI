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
