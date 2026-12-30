"""Application settings — loaded from environment / .env files.

Precedence: real environment variables > backend/.env > project root .env.
Secrets are NEVER committed; see .env.example for documentation.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]   # .../backend
ROOT_DIR = BACKEND_DIR.parent                        # project root


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR / ".env"), str(ROOT_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ----- Core -----
    app_name: str = "JARVIS X Enterprise"
    app_env: str = "development"
    app_base_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"
    trusted_hosts: str = "localhost,127.0.0.1"
    secret_key: str = "dev-only-insecure-secret-change-me"
    jwt_secret_key: str = "dev-only-jwt-secret-change-me"
    jwt_access_ttl_min: int = 15
    jwt_refresh_ttl_days: int = 14
    credentials_key: str = ""
    license_secret: str = ""

    # ----- Data -----
    database_url: str = f"sqlite+aiosqlite:///{BACKEND_DIR / 'data' / 'jarvis_dev.db'}"
    redis_url: str = "redis://localhost:6379/0"

    # ----- AI -----
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    default_ai_provider: str = "ollama"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    # Claude via the official Messages API (NOT OpenAI-shaped — the
    # provider translates). Empty key = honest not_configured + chain
    # falls back Ollama -> offline, same contract as Gemini.
    anthropic_base_url: str = "https://api.anthropic.com/v1"
    anthropic_model: str = "claude-sonnet-4-5"
    anthropic_version: str = "2023-06-01"
    # Google Gemini (AI Studio key) via the official OpenAI-compatible
    # endpoint — fast cloud brain. Empty key = provider honestly reports
    # not_configured and the chain falls back Ollama -> offline.
    gemini_api_key: str = ""
    gemini_base_url: str = (
        "https://generativelanguage.googleapis.com/v1beta/openai"
    )
    # Verified 2026-12 against this account: the "-latest"/non-lite flash
    # tiers answer 503 (high demand) and gemini-2.5-* is 404 for new
    # users — the lite line is the one that actually responds (~2s) with
    # working tool-calling.
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-flash-lite-latest"  # on 429/503
    # Embeddings for semantic memory recall (OpenAI-compatible
    # /embeddings endpoint, same Google AI Studio key as chat).
    # Verified live 2026-12-30: gemini-embedding-001 → 200 (3072-dim);
    # text-embedding-004 / embedding-001 / text-embedding-006 → 404.
    gemini_embedding_model: str = "gemini-embedding-001"
    # Semantic recall drops matches below this cosine similarity.
    # Verified live 2026-12-30: related queries score 0.76+, unrelated
    # and gibberish queries 0.45-0.55 — 0.6 sits cleanly in the gap.
    memory_recall_min_score: float = 0.6

    # ----- Voice -----
    whisper_model: str = ""

    # ----- Payments (real credentials only) -----
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_id_starter: str = ""
    stripe_price_id_pro: str = ""
    stripe_price_id_business: str = ""
    jazzcash_merchant_id: str = ""
    jazzcash_password: str = ""
    jazzcash_integrator_id: str = ""
    easypaisa_merchant_id: str = ""
    easypaisa_password: str = ""

    # ----- OAuth integrations -----
    google_client_id: str = ""
    google_client_secret: str = ""
    ms_client_id: str = ""
    ms_client_secret: str = ""
    slack_client_id: str = ""
    slack_client_secret: str = ""
    # YouTube upload (uses the same Google OAuth client as above)
    youtube_redirect_uri: str = "http://localhost:8000/api/v1/video/youtube/callback"

    # ----- Social media publishing (Meta Graph API / X API v2) -----
    # Empty = platform shows `not_configured` (never faked as published).
    facebook_page_id: str = ""
    facebook_page_token: str = ""          # Page access token (never expires)
    instagram_user_id: str = ""            # IG business user id
    instagram_access_token: str = ""       # long-lived Graph token
    x_bearer_token: str = ""               # X API v2 (OAuth2 user context)
    linkedin_access_token: str = ""        # OAuth2 token (w_member_social)
    linkedin_author_urn: str = ""          # urn:li:person:... (auto if empty)

    # ----- Client finder (outreach) -----
    hunter_api_key: str = ""               # hunter.io — 50 free searches/mo
    google_places_api_key: str = ""        # Google Places — free monthly credit

    # ----- Trading (paper default; live needs broker key + owner approval) -----
    broker_api_key: str = ""               # empty = live orders honestly blocked
    broker_api_secret: str = ""

    # ----- Shopify Admin API (never exposed to the frontend) -----
    shopify_store_domain: str = ""         # e.g. your-store.myshopify.com
    shopify_admin_token: str = ""          # Custom App Admin API token
    shopify_api_key: str = ""              # public key for webhook verify

    # ----- WhatsApp Business Cloud API (official Meta — never fake sends) -----
    whatsapp_access_token: str = ""        # Meta permanent/system user token
    whatsapp_phone_number_id: str = ""     # phone number id from WhatsApp > API setup
    whatsapp_api_version: str = "v21.0"    # graph.facebook.com API version

    # ----- Desktop agent -----
    desktop_agent_token: str = ""
    computer_use_enabled: bool = False

    # ----- Workflow scheduler (daily / interval auto-runs) -----
    scheduler_enabled: bool = True
    scheduler_interval_sec: int = 60      # how often due workflows are checked
    daily_summary_hour: int = 9           # proactive daily summary (spec §14, local hour)
    scheduler_max_runs_per_tick: int = 10  # safety cap per tick

    # ----- Ops -----
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "notifications@your-domain.com"
    backup_dir: str = str(ROOT_DIR / "data" / "backups")
    log_level: str = "INFO"
    rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 10

    @property
    def is_prod(self) -> bool:
        return self.app_env == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
