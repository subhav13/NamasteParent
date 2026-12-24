"""Configuration checks that stop the server before it can do damage."""

from config import settings


def validate_startup() -> None:
    # Two environments sharing an agent would steal each other's calls.
    if settings.EXPECTED_AGENT_ID and settings.AGENT_ID != settings.EXPECTED_AGENT_ID:
        raise RuntimeError("AGENT_ID does not match EXPECTED_AGENT_ID for this environment.")

    if settings.is_production:
        required = ["PIOPIY_WEBHOOK_SECRET", "SUPABASE_PUBLISHABLE_KEY"]
        if settings.VOICE_AGENT_ENABLED:
            required.append("EXPECTED_AGENT_ID")
        if settings.SCHEDULER_BACKEND == "cloud_tasks":
            required += ["GCP_PROJECT_ID", "APP_URL", "SERVICE_ACCOUNT_EMAIL", "GCP_OIDC_AUDIENCE"]
        missing = [name for name in required if not getattr(settings, name)]
        if missing:
            raise RuntimeError(f"Missing required production settings: {', '.join(missing)}")

    if settings.VOICE_AGENT_ENABLED:
        from app.voice.agent import validate_voice_config

        validate_voice_config()
