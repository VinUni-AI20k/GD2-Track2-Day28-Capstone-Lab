from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )
    jwt_secret: SecretStr = Field(min_length=24)
    analyst_password: SecretStr = Field(min_length=1)
    viewer_password: SecretStr = Field(min_length=1)
    agent_llm_key: SecretStr | None = None
    a2a_token: SecretStr | None = None
    agent_db_password: SecretStr | None = None
    agent_db_host: str | None = None
    sandbox_token: SecretStr | None = None
    sandbox_url: str = "http://sandbox-runner:8000"
    research_url: str = "http://127.0.0.1:28111/"
    litellm_url: str = "http://127.0.0.1:28108"


@lru_cache
def get_settings() -> Settings:
    return Settings()
