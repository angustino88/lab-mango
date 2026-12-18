import logging
from collections.abc import Sequence

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send_email(
    subject: str,
    context: dict,
    template: str,
    receivers: list[str],
    *,
    log_failure_details: bool = True,
    attachments: Sequence[tuple[str, bytes, str]] = (),
) -> bool:
    """Send an HTML email. Returns True on success, False on failure.

    ``attachments``: (file name, content, MIME type) triples, for example a calendar invite.
    """
    try:
        html_content = render_to_string(template, context)
        email = EmailMessage(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=receivers,
        )
        email.content_subtype = "html"
        for filename, content, mimetype in attachments:
            email.attach(filename, content, mimetype)
        return bool(email.send(fail_silently=False))
    except Exception:
        if log_failure_details:
            logger.exception("Failed to send email to %s", receivers)
        else:
            logger.error("Failed to send HTML email")
        return False
