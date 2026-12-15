from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path.cwd() / ".env",
        env_file_encoding="utf-8-sig", extra="ignore", hide_input_in_errors=True,
    )
    jwt_secret: SecretStr = Field(min_length=24)
    app_db_password: SecretStr = Field(min_length=1)
    pipeline_token: SecretStr = Field(min_length=1)
    pipeline_url: str = "http://pipeline:8080"
    pg_host: str = "postgres"
