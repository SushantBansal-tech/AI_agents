"""
Centralized configuration.

SECURITY NOTE:
- Every secret comes from the environment (.env locally, a real secrets
  manager like AWS Secrets Manager / GCP Secret Manager / Vault in prod).
- Nothing here is ever hardcoded, logged, or returned by an API endpoint.
- __repr__ is overridden so accidentally printing `settings` doesn't leak keys.
"""
from functools import lru_cache
from typing import Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Environment ---
    env: str = Field(default="dev", alias="APP_ENV")  # dev | staging | prod
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # --- LLM ---
    gemini_api_key: SecretStr = Field(alias="GEMINI_API_KEY")
    gemini_model_fast: str = Field(default="gemini-2.0-flash", alias="GEMINI_MODEL_FAST")
    gemini_model_quality: str = Field(default="gemini-2.0-pro", alias="GEMINI_MODEL_QUALITY")
    llm_timeout_seconds: int = Field(default=12, alias="LLM_TIMEOUT_SECONDS")
    llm_max_retries: int = Field(default=3, alias="LLM_MAX_RETRIES")

    # --- Persistence ---
    database_url: str = Field(default="sqlite:///./dev.db", alias="DATABASE_URL")
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    use_postgres_memory_store: bool = Field(default=False, alias="USE_POSTGRES_MEMORY_STORE")

    # --- Webhook security ---
    whatsapp_app_secret: Optional[SecretStr] = Field(default=None, alias="WHATSAPP_APP_SECRET")
    whatsapp_verify_token: Optional[SecretStr] = Field(default=None, alias="WHATSAPP_VERIFY_TOKEN")
    webhook_hmac_secret: Optional[SecretStr] = Field(default=None, alias="WEBHOOK_HMAC_SECRET")

    # --- CRM ---
    crm_provider: str = Field(default="mock", alias="CRM_PROVIDER")  # mock | hubspot | zoho
    crm_api_key: Optional[SecretStr] = Field(default=None, alias="CRM_API_KEY")
    crm_base_url: Optional[str] = Field(default=None, alias="CRM_BASE_URL")

    # --- Rate limiting / abuse control ---
    rate_limit_per_lead_per_minute: int = Field(default=6, alias="RATE_LIMIT_PER_LEAD_PER_MINUTE")
    max_raw_message_chars: int = Field(default=4000, alias="MAX_RAW_MESSAGE_CHARS")

    # --- Reporting ---
    founder_notification_channel: str = Field(default="email", alias="FOUNDER_NOTIFICATION_CHANNEL")

    def __repr__(self) -> str:  # never let a stray print() leak secrets
        return f"Settings(env={self.env!r}, crm_provider={self.crm_provider!r})"

    __str__ = __repr__


@lru_cache
def get_settings() -> Settings:
    """Cached singleton so we parse the environment exactly once per process."""
    return Settings()
