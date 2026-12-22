from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        hide_input_in_errors=True, extra="ignore",
    )
    database_url: SecretStr = SecretStr("")
    app_env: str = "development"
    app_name: str = "Hotel Voice Agent"
    debug: bool = False

    def postgres_url(self) -> URL:
        try:
            url = make_url(self.database_url.get_secret_value())
            if url.drivername not in ("postgres", "postgresql", "postgresql+asyncpg"):
                raise ValueError
            query = dict(url.query)
            if "sslmode" in query:
                query["ssl"] = query.pop("sslmode")
            if "channel_binding" in query:
                raise ValueError
            return url.set(drivername="postgresql+asyncpg", query=query)
        except Exception:
            raise ValueError(
                "Check DATABASE_URL in backend/.env. Use a PostgreSQL URL "
                "with asyncpg options (channel_binding is unsupported)."
            ) from None


settings = Settings()
