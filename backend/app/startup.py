"""Configuration checks that stop the server before it can do damage."""

from app.logger import logger
from app.security.tokens import MIN_SECRET_LENGTH
from app.services import owner_enrollment
from config import settings


def validate_startup() -> None:
    if (
        owner_enrollment.configured()
        or settings.OWNER_ACCOUNT_ID
        or settings.OWNER_DESTINATION
        or settings.OWNER_LIMITS_VERIFIED
    ):
        raise RuntimeError("Owner test settings require the isolated application.")
    if len(settings.JWT_SECRET) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"Set JWT_SECRET to at least {MIN_SECRET_LENGTH} random characters; "
            "`openssl rand -hex 32` makes one."
        )
    if settings.JWT_SECRET == settings.CRON_SECRET:
        raise RuntimeError("JWT_SECRET must differ from CRON_SECRET.")
    # Anyone who can reach an open sign-up can place calls that are billed to the operator.
    if settings.registration_open and settings.VOICE_AGENT_ENABLED:
        logger.warning(
            "[Server] Sign-up is open and calls are on. Set ALLOW_REGISTRATION=false before "
            "other people can reach this server."
        )

    # Two environments sharing an agent would steal each other's calls.
    if settings.EXPECTED_AGENT_ID and settings.AGENT_ID != settings.EXPECTED_AGENT_ID:
        raise RuntimeError("AGENT_ID does not match EXPECTED_AGENT_ID for this environment.")

    if settings.is_production:
        required = ["PIOPIY_WEBHOOK_SECRET"]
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
