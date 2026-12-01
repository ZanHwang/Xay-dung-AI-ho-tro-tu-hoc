"""Sending email through Brevo's HTTPS API.

Render's free plan blocks outbound SMTP (ports 25/465/587, since 09/2025), so
mail goes over HTTPS. Configure BREVO_API_KEY and MAIL_FROM_EMAIL (a sender
address verified in Brevo); without them `mail_ready()` is False and nothing
is sent.
"""
import logging

import httpx

from app.config import settings

BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"
log = logging.getLogger(__name__)


class MailError(RuntimeError):
    """The mail service refused or could not be reached."""


def mail_ready() -> bool:
    return bool(settings.brevo_api_key and settings.mail_from_email)


async def send_email(to: str, subject: str, html: str, text: str) -> None:
    if not mail_ready():
        raise MailError("Email sending is not configured.")
    from app.ai.llm import _http  # the shared connection pool

    try:
        response = await _http().post(
            BREVO_SEND_URL,
            headers={"api-key": settings.brevo_api_key, "accept": "application/json", "content-type": "application/json"},
            json={
                "sender": {"name": settings.mail_from_name, "email": settings.mail_from_email},
                "to": [{"email": to}],
                "subject": subject,
                "htmlContent": html,
                "textContent": text,
            },
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise MailError(f"Brevo unreachable: {type(exc).__name__}") from exc
    if response.status_code >= 300:
        # Brevo's error body names the problem (bad key, unverified sender);
        # it never contains the message itself.
        raise MailError(f"Brevo answered {response.status_code}: {response.text[:300]}")
