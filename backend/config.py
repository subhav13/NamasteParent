"""Settings, read from the environment or the root .env file."""

from pathlib import Path
from typing import Literal, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # App
    APP_ENV: Literal["development", "production"] = "development"
    APP_URL: str = "http://localhost:8001"
    CORS_ORIGINS: str = "http://localhost:3000"
    GLOBAL_COMMUNICATIONS_STOP: bool = False
    MAX_WEEKLY_RESCHEDULES: int = 3

    # Supabase
    SUPABASE_URL: str
    SUPABASE_SECRET_KEY: str
    SUPABASE_PUBLISHABLE_KEY: str = ""

    # Voice
    VOICE_PROVIDER: Literal["sarvam", "gemini_live"] = "sarvam"
    VOICE_AGENT_ENABLED: bool = False

    SARVAM_API_KEY: Optional[str] = None
    SARVAM_STT_MODEL: str = "saaras:v4"
    SARVAM_STT_MODE: str = "codemix"
    SARVAM_LANGUAGE: str = "hi-IN"
    SARVAM_LLM_MODEL: str = "sarvam-105b-conversations"
    SARVAM_LLM_BASE_URL: str = "https://api.sarvam.ai/v2"
    SARVAM_EXTRACTION_MODEL: str = "sarvam-105b"
    SARVAM_TTS_MODEL: str = "bulbul:v4-flash"
    SARVAM_TTS_VOICE: str = "ishita_enhi_companion"

    GEMINI_API_KEY: Optional[str] = None
    GEMINI_VOICE_MODEL: str = "models/gemini-3.1-flash-live-preview"
    GEMINI_VOICE_ID: str = "Aoede"
    GEMINI_EXTRACTION_MODEL: str = "gemini-3.1-flash-lite"

    # Piopiy
    AGENT_ID: Optional[str] = None
    AGENT_TOKEN: Optional[str] = None
    EXPECTED_AGENT_ID: Optional[str] = None
    AGENT_DEBUG: bool = False
    PIOPIY_API_TOKEN: Optional[str] = None
    PIOPIY_CALLER_ID: Optional[str] = None
    PIOPIY_SIGNALING_URL: str = "https://signaling.piopiy.com"
    PIOPIY_ORG_ID: Optional[str] = None
    PIOPIY_WEBHOOK_SECRET: Optional[str] = None

    # Scheduling
    CRON_SECRET: str
    SCHEDULER_BACKEND: Literal["local", "cloud_tasks"] = "local"
    GCP_PROJECT_ID: Optional[str] = None
    GCP_REGION: str = "asia-south1"
    GCP_QUEUE_NAME: str = "call-retries"
    GCP_OIDC_AUDIENCE: Optional[str] = None
    SERVICE_ACCOUNT_EMAIL: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).parent.parent / ".env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def agent_uuid(self) -> Optional[str]:
        """AGENT_ID may be `uuid@workspace`; the REST API wants only the uuid."""
        return self.AGENT_ID.split("@")[0] if self.AGENT_ID else None


settings = Settings()
