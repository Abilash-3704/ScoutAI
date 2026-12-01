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
    # Labelled eval suite (snapshotted pages + labels). Defaults to the repo's `evals/fixtures`.
    evals_dir: Path = next(
        (
            p
            for p in (Path(__file__).resolve().parents[3] / "evals" / "fixtures", Path("/app/evals/fixtures"))
            if p.is_dir()
        ),
        Path("evals/fixtures"),
    )
    # Anthropic API key (plain ANTHROPIC_API_KEY, no SCOUT_ prefix). Unset = ICP creation
    # returns a 503 telling the user to configure it.
    anthropic_api_key: str | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    # LLM model per pipeline stage (SCOUT_LLM_MODEL_<STAGE>).
    llm_model_icp_parse: str = "claude-haiku-5-5"
    llm_model_company_extract: str = "claude-sonnet-5-5"
    llm_model_query_plan: str = "claude-haiku-5-5"
    llm_model_draft: str = "claude-sonnet-5-5"
    # Discovery. Tavily is the default SearchProvider (plain TAVILY_API_KEY). Exa is the
    # fallback on rate-limit/quota errors but is OFF unless SCOUT_EXA_ENABLED=true: confirm
    # Exa's terms allow storing results before turning it on (EXA_API_KEY).
    tavily_api_key: str | None = Field(default=None, validation_alias="TAVILY_API_KEY")
    exa_api_key: str | None = Field(default=None, validation_alias="EXA_API_KEY")
    exa_enabled: bool = False
    # Searches: Companies researched at once, results asked of the provider per query, and
    # the Match count a Search may ask for (default and ceiling).
    research_concurrency: int = 5
    search_results_per_query: int = 10
    search_default_count: int = 20
    search_max_count: int = 100
    # Funding-news RSS/Atom feeds read at the start of every Search as an extra source of
    # candidate Companies (SCOUT_FUNDING_FEEDS='["https://example.com/funding.xml"]'). Empty = off.
    # Only the first `funding_feed_max_entries` entries of each feed are considered.
    funding_feeds: list[str] = []
    funding_feed_max_entries: int = 40
    # SSE: seconds between database checks while streaming a Search's progress.
    search_events_poll_seconds: float = 0.5
    # Evidence matching: similarity >= verified -> verified; >= unverified -> unverified; else rejected.
    evidence_verified_threshold: float = 0.90
    evidence_unverified_threshold: float = 0.75
    # Research: pages fetched per Company, how long a fetched page is reused, and how few
    # verified Facts make a Company "low data".
    max_pages_per_company: int = 8
    page_cache_days: int = 7
    # Research younger than this is reused as is (no fetching, no extraction); older research is
    # re-fetched. "Dig deeper" ignores it and looks at this many extra pages.
    research_reuse_days: int = 7
    dig_deeper_extra_pages: int = 4
    low_data_min_facts: int = 3
    # Polite crawling: identifiable User-Agent and minimum seconds between requests to one domain.
    fetch_user_agent: str = "ScoutBot/1.0 (+https://github.com/Abilash-3704/ScoutAI)"
    fetch_delay_seconds: float = 2.0
    # Signals: days a Signal of each type stays "recent" (overrides merge over the defaults in
    # scout.signals, e.g. SCOUT_SIGNAL_FRESHNESS_DAYS='{"funding": 120}'), Signal confidence
    # (a single source is discounted; each corroborating source closes this share of the
    # remaining gap), and how close two dated reports must be to describe the same event.
    signal_freshness_days: dict[str, int] = {}
    signal_single_source_factor: float = 0.9
    signal_corroboration_gap_factor: float = 0.5
    signal_corroboration_window_days: int = 7
    # Hiring: most open roles stored per Company (the rest are counted in the hiring Signal).
    max_open_roles: int = 50
    # Optional GitHub token (plain GITHUB_TOKEN) for a higher API rate limit; public data only.
    github_token: str | None = Field(default=None, validation_alias="GITHUB_TOKEN")
    # Watchlists: how often the scheduler re-researches watchlisted Companies (fresh fetches) and
    # emails each user a digest of their new Signals. The worker checks every few minutes
    # whether this much time has passed since the last run.
    watchlist_refresh_interval_hours: float = 24 * 7
    # Digest email over SMTP. Locally this is Mailpit (docker compose): mail on 1025, inbox at
    # http://localhost:8025. Set SCOUT_SMTP_STARTTLS=true and credentials for a real relay.
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = False
    smtp_from: str = "Scout <scout@localhost>"
    # Where the web app is served; digest emails link to Accounts here.
    public_url: str = "http://localhost:3000"
    # Encrypts stored integration tokens (a Fernet key; see scout.vault). Unset = integrations
    # cannot be connected.
    secret_key: str | None = None
    # HubSpot OAuth app (Settings -> Integrations). Unset = connecting says what to configure.
    # The app's redirect URL must be `<public_url>/api/v1/integrations/hubspot/callback`
    # unless SCOUT_HUBSPOT_REDIRECT_URI says otherwise.
    hubspot_client_id: str | None = None
    hubspot_client_secret: str | None = None
    hubspot_redirect_uri: str | None = None
