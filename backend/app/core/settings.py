"""Configuration. Every value comes from an environment variable or a secret file, never from code.

In Docker Compose the generated secrets are files in a volume (``QAZLAW_SECRETS_DIR``). An environment
variable of the same name wins over the file.
"""

import base64
import binascii
import os
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AliasChoices, Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

PREFIX = "QAZLAW_"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=PREFIX,
        env_file=("../.env", ".env"),
        secrets_dir=os.environ.get(f"{PREFIX}SECRETS_DIR"),
        frozen=True,
        extra="ignore",
        hide_input_in_errors=True,  # an error message must not print a secret
    )

    environment: Literal["development", "test", "production"] = "development"

    database_host: str = "127.0.0.1"  # "localhost" costs Windows two seconds: it tries IPv6 first
    database_port: Annotated[int, Field(ge=1, le=65535)] = 5433
    database_name: str = "qazlaw"
    database_user: str = "qazlaw"
    database_password: SecretStr

    redis_url: str = "redis://127.0.0.1:6379/0"

    # Encrypts uploaded documents and their text. Losing it makes them unreadable.
    encryption_key: SecretStr

    # Without a key the platform still finds and shows articles, but it cannot analyse anything.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices(f"{PREFIX}ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    )
    model_name: str = "claude-opus-5-6"

    # How we introduce ourselves to the source of the legislation. Add an address for questions if you like.
    user_agent: str = "legal-research-importer/0.1"
    law_refresh_hours: Annotated[int, Field(ge=0, le=168)] = 24  # 0 switches the regular check off

    storage_dir: Path = Path("../data/documents")
    web_dir: Path = Path("../web/out")  # the page as Next.js has built it; without it there is only the API
    embedding_dir: Path = Path("../models/bge-m3")
    reader_socket: Path | None = None  # of the container that reads uploads; without it the worker does

    cookie_secure: bool = True
    session_hours: Annotated[int, Field(ge=1, le=168)] = 12
    max_upload_mb: Annotated[int, Field(ge=1, le=50)] = 10
    document_days: Annotated[int, Field(ge=1, le=365)] = 30
    # Input tokens count once, output tokens five times, as in the price list.
    daily_token_units: Annotated[int, Field(ge=1)] = 3_000_000  # by one user in 24 hours

    @field_validator("anthropic_api_key", mode="before")
    @classmethod
    def _empty_means_absent(cls, value: object) -> object:
        """Compose passes an unset variable on as an empty string."""
        return None if value == "" else value

    @field_validator("encryption_key")
    @classmethod
    def _is_a_key(cls, value: SecretStr) -> SecretStr:
        try:
            raw = base64.urlsafe_b64decode(value.get_secret_value())
        except (binascii.Error, ValueError):
            raw = b""
        if len(raw) != 32:
            raise ValueError("must be 32 random bytes in URL-safe base64")
        return value

    @model_validator(mode="after")
    def _production_is_strict(self) -> Self:
        if self.environment == "production" and not self.cookie_secure:
            raise ValueError("cookies must be secure in production")
        return self

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.database_user,
            password=self.database_password.get_secret_value(),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )


def load_settings() -> Settings:
    """Read the configuration or stop with a message that names every wrong setting."""
    try:
        return Settings()
    except ValidationError as error:
        problems = [
            f"  {PREFIX}{'_'.join(map(str, item['loc'])).upper().removeprefix(PREFIX)}: {item['msg']}"
            if item["loc"]
            else f"  {item['msg']}"
            for item in error.errors(include_input=False, include_url=False)
        ]
        raise SystemExit("Configuration error. Fix these settings:\n" + "\n".join(problems)) from None
