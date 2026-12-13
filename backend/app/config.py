from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(REPO_ROOT / "backend" / ".env"), extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/resolveiq"

    # --- auth ---
    auth_mode: Literal["supabase", "dev"] = "dev"
    supabase_url: str = ""                 # https://<ref>.supabase.co  (JWKS lives under it)
    supabase_jwt_secret: str = ""          # legacy HS256 secret; if empty, JWKS is used
    supabase_jwt_audience: str = "authenticated"
    dev_jwt_secret: str = "dev-only-secret-change-me-0123456789abcdef"

    cors_origins: list[str] = ["http://localhost:5173"]

    # --- LLM ---
    # Which provider runs the agent (D37, D38). Groq is the default; Gemini and Claude stay available.
    # There is no automatic fallback between providers: a failing provider fails the run visibly.
    ai_provider: Literal["groq", "gemini", "anthropic"] = "groq"

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_model_hard: str = ""              # empty: same as groq_model
    # Same-provider model used only when the primary's daily quota is used up or it is unavailable. Empty: none.
    groq_fallback_model: str = ""
    groq_reasoning_effort: Literal["low", "medium", "high"] = "medium"
    groq_timeout_s: float = 60.0           # per HTTP attempt
    groq_max_retries: int = 3
    groq_retry_max_wait_s: float = 90.0    # total wait per call (backoff + rate-limit waits), inside the job lease
    # Client-side limits applied before sending. The server's x-ratelimit headers replace TPM and the daily
    # request count once a response has been seen; RPM is not reported in headers, so it is configured.
    groq_rpm: int = 30
    groq_tpm: int = 8000
    groq_max_output_tokens: int = 4096     # caps max_tokens per call (output counts toward TPM)
    groq_old_tool_result_chars: int = 1500 # tool results before the latest turn are clipped to this (full text is evidence)
    groq_free_tier: bool = True
    groq_price_in_per_mtok: float = 0.0
    groq_price_out_per_mtok: float = 0.0
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_model_hard: str = ""            # empty: same as gemini_model
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "low"
    gemini_timeout_s: float = 120.0
    gemini_max_retries: int = 4            # bounded retries on rate limits (429), 5xx and timeouts
    gemini_retry_max_wait_s: float = 120.0  # total backoff budget per call (stays inside the 300 s job lease)
    # Free tier: Google does not bill these calls, so they are recorded at $0. If billing is enabled on the
    # key's project, set this to false and the per-million prices below are used instead.
    gemini_free_tier: bool = True
    gemini_price_in_per_mtok: float = 0.0
    gemini_price_out_per_mtok: float = 0.0

    anthropic_api_key: str = ""
    # Routine work (agent steps, PRD drafting) runs on anthropic_model. An issue becomes "hard" once a fix
    # has failed its tests or the issue was reopened; its agent runs then use anthropic_model_hard (D31).
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_model_hard: str = "claude-opus-5-5"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    anthropic_timeout_s: float = 180.0
    anthropic_max_retries: int = 2
    anthropic_refusal_fallback: bool = True

    # --- agent budgets ---
    agent_max_model_steps: int = 10
    agent_max_tool_calls: int = 14
    agent_max_patch_attempts: int = 2
    agent_recent_messages: int = 12
    org_daily_llm_budget_usd: float = 5.0

    # --- sandbox ---
    sandbox_mode: Literal["local", "remote", "disabled"] = "local"
    sandbox_runner_url: str = ""
    sandbox_runner_token: str = ""
    sandbox_allow_no_netns: bool = False
    sandbox_test_timeout_s: int = 60

    # --- github ---
    github_token: str = Field(default="", validation_alias="RESOLVEIQ_GITHUB_TOKEN")
    github_repo: str = ""                  # owner/name
    github_base_branch: str = "main"
    github_sandbox_path: str = "sandbox/collectionops"

    # --- worker ---
    worker_enabled: bool = True
    worker_poll_interval_s: float = 1.0
    job_lease_s: int = 300
    cron_secret: str = ""

    rate_limit_per_minute: int = 60

    @model_validator(mode="after")
    def _blank_model_means_default(self) -> "Settings":
        if not self.gemini_model.strip():
            self.gemini_model = "gemini-3.8-flash"
        if not self.groq_model.strip():
            self.groq_model = "openai/gpt-oss-120b"
        return self

    # Provider-neutral views used by the agent, health checks and the UI.
    @property
    def llm_api_key(self) -> str:
        return {"groq": self.groq_api_key, "gemini": self.gemini_api_key}.get(self.ai_provider,
                                                                            self.anthropic_api_key)

    @property
    def llm_key_name(self) -> str:
        return {"groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY"}.get(self.ai_provider, "ANTHROPIC_API_KEY")

    @property
    def routine_model(self) -> str:
        return {"groq": self.groq_model, "gemini": self.gemini_model}.get(self.ai_provider, self.anthropic_model)

    @property
    def hard_model(self) -> str:
        if self.ai_provider == "groq":
            return self.groq_model_hard.strip() or self.groq_model
        if self.ai_provider == "gemini":
            return self.gemini_model_hard.strip() or self.gemini_model
        return self.anthropic_model_hard

    @model_validator(mode="after")
    def _refuse_unsafe_production(self) -> "Settings":
        if self.environment == "production":
            if self.auth_mode == "dev":
                raise ValueError("AUTH_MODE=dev is not allowed in production")
            if self.sandbox_mode == "local":
                raise ValueError("SANDBOX_MODE=local is not allowed in production; use remote or disabled")
            if self.auth_mode == "supabase" and not (self.supabase_url or self.supabase_jwt_secret):
                raise ValueError("SUPABASE_URL or SUPABASE_JWT_SECRET is required for supabase auth")
            if any(o == "*" for o in self.cors_origins):
                raise ValueError("Wildcard CORS origin is not allowed in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
