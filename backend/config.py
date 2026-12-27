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
    # Guards on who can be called and how often: every call is billed to whoever runs this.
    ALLOWED_PHONE_PREFIXES: str = "+91"  # comma separated; "+" allows every country
    MAX_DAILY_CALLS_PER_USER: int = 30  # any 24 hours, all family members, retries included

    # Sign-in
    JWT_SECRET: str = ""  # required to start the server: at least 32 random characters
    ALLOW_REGISTRATION: Optional[bool] = None  # unset: open in development, closed in production

    # Database: a local SQLite file, or Cloudflare D1
    DB_BACKEND: Literal["sqlite", "d1"] = "sqlite"
    SQLITE_PATH: str = "data/namasteparent.db"  # relative to the repository root
    CLOUDFLARE_ACCOUNT_ID: Optional[str] = None
    CLOUDFLARE_D1_DATABASE_ID: Optional[str] = None
    CLOUDFLARE_API_TOKEN: Optional[str] = None

    # Voice
    VOICE_PROVIDER: Literal["sarvam", "gemini_live"] = "sarvam"
    VOICE_AGENT_ENABLED: bool = False
    # Gemini Live makes sound directly, so its words cannot be checked. It runs only when this is set.
    ALLOW_UNCHECKED_VOICE: bool = False

    SARVAM_API_KEY: Optional[str] = None
    SARVAM_STT_MODEL: str = "saaras:v4"
    SARVAM_STT_MODE: str = "codemix"
    SARVAM_LANGUAGE: str = "hi-IN"
    SARVAM_LLM_MODEL: str = "sarvam-105b-conversations"
    SARVAM_LLM_BASE_URL: str = "https://api.sarvam.ai/v2"
    SARVAM_EXTRACTION_MODEL: str = "sarvam-105b"
    SARVAM_TTS_MODEL: str = "bulbul:v4-flash"
    SARVAM_TTS_VOICE: str = "ishita_enhi_companion"
    SARVAM_TRANSLATE_MODEL: Literal["mayura:v1", "sarvam-translate:v1"] = "mayura:v1"
    SARVAM_TRANSLATE_URL: str = "https://api.sarvam.ai/translate"
    SARVAM_TRANSLITERATE_URL: str = "https://api.sarvam.ai/transliterate"
    # Characters each account may have translated on request in a day: each one is billed.
    MAX_DAILY_TRANSLATED_CHARS_PER_USER: int = 20000
    # Sarvam Dictate, for the family's voice notes: built to its documentation, not yet tried live.
    SARVAM_DICTATE_URL: str = "https://api.sarvam.ai/v2/dictate"
    SARVAM_DICTATE_MODEL: str = "dictate-v1"
    # Sarvam's Decisions API: built to its documentation, not yet tried live.
    SARVAM_DECISIONS_URL: str = "https://api.sarvam.ai/v2/systemone"
    SARVAM_DECISION_MODEL: str = "sarvam-prism"
    # After a call, find the parent's own words behind each worry in its note.
    NOTE_EVIDENCE: bool = True
    # During a call, ask a second model about each sentence on medicines. Off until
    # scripts/check_decisions_live.py shows it is right and fast enough.
    SPOKEN_SECOND_OPINION: bool = False
    SARVAM_DOCUMENT_URL: str = "https://api.sarvam.ai/doc-ai/v1"
    SARVAM_DOCUMENT_MODE: Literal["basic", "advanced"] = "basic"
    # Pages each account may have read in a day: each one is billed.
    MAX_DAILY_DOCUMENT_PAGES_PER_USER: int = 10
    # A second model reads each photographed prescription too, and the two readings are compared.
    # Built to Sarvam's documentation, not yet tried live. About ₹0.20 a page.
    SECOND_READER: bool = True
    SARVAM_SECOND_READER_MODEL: Literal["gemma4", "glm5.3-flash"] = "gemma4"
    SARVAM_SECOND_READER_URL: str = "https://api.sarvam.ai/v2/chat/completions"
    # Content Studio dubbing, used only by scripts/dub_demo.py on the demo's own clip.
    SARVAM_DUBBING_URL: str = "https://api.sarvam.ai/dubbing"

    # Sarvam Voice Agents, for rehearsing difficult calls (docs/rehearsal.md). It never rings anyone:
    # Piopiy does. Built to Sarvam's documentation, not yet tried live.
    SARVAM_AGENTS_API_KEY: Optional[str] = None  # the Voice Agents workspace's own key
    SARVAM_ORG_ID: Optional[str] = None
    SARVAM_WORKSPACE_ID: Optional[str] = None
    SARVAM_AGENT_APP_ID: Optional[str] = None
    SARVAM_AGENT_APP_VERSION: Optional[int] = None  # the committed version to rehearse
    SARVAM_EVALS_URL: str = "https://apps.sarvam.ai/api/evals"
    SARVAM_APP_RUNTIME_URL: str = "https://apps.sarvam.ai/api/app-runtime"
    # "Talk to Asha yourself": a signed-in person plays the parent in the browser. Off unless set.
    # ₹3.50 a minute, rounded up, so one talk of 110 seconds is at most ₹7.
    REHEARSAL_ENABLED: bool = False
    REHEARSAL_SECONDS: int = 110
    REHEARSAL_PER_DAY: int = 5  # talks a day, all accounts together
    REHEARSAL_OPEN_PER_DAY: int = 0  # talks a day for visitors without an account; 0 allows none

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
        hide_input_in_errors=True,  # a startup error must not print the other settings
    )

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def registration_open(self) -> bool:
        if self.ALLOW_REGISTRATION is None:
            return not self.is_production
        return self.ALLOW_REGISTRATION

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def allowed_phone_prefixes(self) -> tuple[str, ...]:
        return tuple(x.strip() for x in self.ALLOWED_PHONE_PREFIXES.split(",") if x.strip())

    @property
    def agent_uuid(self) -> Optional[str]:
        """AGENT_ID may be `uuid@workspace`; the REST API wants only the uuid."""
        return self.AGENT_ID.split("@")[0] if self.AGENT_ID else None


settings = Settings()
