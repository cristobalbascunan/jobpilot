from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Filled by the desktop app from its settings file and Windows Credential Manager, not by the user."""

    database_url: str = "sqlite://"
    data_dir: str = ""

    # LLM extraction is optional. Without both values the rule-based extractor is used alone.
    openai_api_key: str = ""
    openai_model: str = ""

    infojobs_client_id: str = ""
    infojobs_client_secret: str = ""

    user_agent: str = "JobPilot/1.0 (personal job search)"


@lru_cache
def get_settings() -> Settings:
    return Settings()
