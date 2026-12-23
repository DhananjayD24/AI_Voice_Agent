from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        hide_input_in_errors=True, extra="ignore",
    )
    database_url: SecretStr = SecretStr("")
    docker_database_url: SecretStr = SecretStr("")
    use_docker_database: bool = False
    catalog_api_url: str = ""
    catalog_ttl_seconds: int = Field(default=300, ge=0, le=3600)
    app_env: str = "development"
    app_name: str = "Hotel Voice Agent"
    debug: bool = False
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.8-flash"
    llm_timeout_seconds: float = Field(default=8, gt=0, le=120)
    call_idle_seconds: float = Field(default=300, gt=0)

    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_stt_model: Literal["saaras:v3", "saaras:v4"] = "saaras:v4"
    sarvam_stt_language: Literal["unknown", "en-IN", "hi-IN"] = "unknown"
    sarvam_stt_mode: Literal["codemix", "transcribe", "verbatim", "translit"] = "codemix"
    stt_keyterms: str = ""
    stt_timeout_seconds: float = Field(default=5, gt=0, le=60)
    stt_fallback_seconds: float = Field(default=10, gt=0, le=60)
    vad_silence_seconds: float = Field(default=0.85, ge=0.2, le=5)
    vad_min_speech_seconds: float = Field(default=0.14, ge=0.05, le=1)
    livekit_url: str = ""
    livekit_api_key: SecretStr = SecretStr("")
    livekit_api_secret: SecretStr = SecretStr("")

    sarvam_tts_model: Literal["bulbul:v3", "bulbul:v4-flash"] = "bulbul:v3"
    sarvam_tts_voice: str = "simran"
    sarvam_tts_language: Literal["auto", "en-IN", "hi-IN"] = "auto"
    sarvam_tts_pace: float = Field(default=1.0, ge=.5, le=2)
    sarvam_tts_dictionary_id: str = ""
    tts_timeout_seconds: float = Field(default=7, ge=1, le=30)
    livekit_agent_name: str = Field(default="arya-receptionist", min_length=1)
    dashboard_key: SecretStr = SecretStr("")

    def postgres_url(self) -> URL:
        try:
            raw = self.docker_database_url.get_secret_value() if self.use_docker_database else ""
            url = make_url(raw or self.database_url.get_secret_value())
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
