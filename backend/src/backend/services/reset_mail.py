import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode

from backend.core.config import Settings

logger = logging.getLogger(__name__)


def send_reset(settings: Settings, email: str, token: str) -> None:
    if (
        not settings.smtp_host
        or not settings.smtp_sender
        or not settings.reset_frontend_origin
    ):
        return
    link = f"{settings.reset_frontend_origin}/?{urlencode({'reset': token})}"
    message = EmailMessage()
    message["From"] = settings.smtp_sender
    message["To"] = email
    message["Subject"] = "Reset your FlowPilot password"
    message.set_content(
        f"Use this link within 30 minutes to reset your password:\n\n{link}\n"
    )
    try:
        with smtplib.SMTP_SSL(
            settings.smtp_host,
            settings.smtp_port,
            timeout=8,
            context=ssl.create_default_context(),
        ) as smtp:
            if settings.smtp_username and settings.smtp_password:
                smtp.login(
                    settings.smtp_username, settings.smtp_password.get_secret_value()
                )
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        logger.warning(
            "password_reset_delivery_failed error_type=%s", type(exc).__name__
        )
