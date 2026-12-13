"""Runtime configuration. Every secret comes from the environment (or .env); nothing is hardcoded."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Core
    app_api_token: str = ""  # shared secret the iPhone app sends as a Bearer token
    public_base_url: str = "http://localhost:8000"  # public HTTPS origin of this server
    data_dir: Path = Path("./data")
    encryption_key: str = ""  # Fernet key for marketplace tokens at rest
    app_url_scheme: str = "maxcrosslist"
    sync_interval_seconds: int = 180
    run_background_sync: bool = True

    # AI. ChatGPT (OpenAI) is the default; Claude models can be selected if ANTHROPIC_API_KEY is also set.
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    ai_model: str = "gpt-6.2-sol"

    # eBay
    ebay_env: str = "production"  # or "sandbox"
    ebay_client_id: str = ""
    ebay_client_secret: str = ""
    ebay_runame: str = ""
    ebay_marketplace_id: str = "EBAY_US"
    ebay_verification_token: str = ""  # for marketplace-account-deletion notifications
    ebay_insights_enabled: bool = False  # Marketplace Insights (sold comps) needs eBay approval

    # Depop
    depop_env: str = "production"  # or "staging"
    depop_api_key: str = ""  # partner API key (single-shop integration)
    depop_client_id: str = ""  # OAuth alternative
    depop_client_secret: str = ""
    depop_developer_api_key: str = ""  # webhook config (mandatory from 2027-01-11)

    # Apple Push Notifications
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_bundle_id: str = "com.maxcrosslist.app"
    apns_private_key: str = ""  # contents of the .p8 file
    apns_sandbox: bool = True

    @property
    def ebay_api(self) -> str:
        return "https://api.sandbox.ebay.com" if self.ebay_env == "sandbox" else "https://api.ebay.com"

    @property
    def ebay_auth(self) -> str:
        return "https://auth.sandbox.ebay.com" if self.ebay_env == "sandbox" else "https://auth.ebay.com"

    @property
    def ebay_web(self) -> str:
        return "https://www.sandbox.ebay.com" if self.ebay_env == "sandbox" else "https://www.ebay.com"

    @property
    def depop_api(self) -> str:
        return "https://partnerapi-staging.depop.com" if self.depop_env == "staging" else "https://partnerapi.depop.com"


@lru_cache
def get_config() -> Config:
    cfg = Config()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    (cfg.data_dir / "photos").mkdir(exist_ok=True)
    return cfg


def reset_config() -> None:
    get_config.cache_clear()
