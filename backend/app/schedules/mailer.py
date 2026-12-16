"""Sending email through SMTP (Part 19). The settings come only from the environment
(SMTP_* in .env, app/config.py), never from the database.

Everything sends through `get_mailer()`: tests replace it with a fake (tests/conftest.py),
so a test run never reaches a real mail server.
"""

import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

from app.config import settings

SMTP_TIMEOUT_SECONDS = 20


@dataclass
class Attachment:
    filename: str
    content: bytes
    mime: str = "text/csv"


@dataclass
class InlineImage:
    """An image the HTML shows with <img src="cid:{cid}"> (a related part, not a data: URL)."""

    cid: str
    content: bytes
    filename: str
    mime: str = "image/png"


@dataclass
class Email:
    to: list[str]
    subject: str
    text: str
    html: str | None = None
    attachments: list[Attachment] = field(default_factory=list)
    images: list[InlineImage] = field(default_factory=list)

    def size(self) -> int:
        """About what it weighs on the wire (base64 adds a third)."""
        raw = sum(len(a.content) for a in self.attachments)
        raw += sum(len(i.content) for i in self.images)
        return (raw * 4) // 3 + len(self.text) + len(self.html or "")


class MailError(Exception):
    """Sending failed; the message is readable (no password in it)."""


class Mailer(Protocol):
    def send(self, email: Email) -> None: ...


def is_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def status() -> dict[str, object]:
    """What the admin settings page shows. Never the password: only whether there is one."""
    return {
        "configured": is_configured(),
        "host": settings.smtp_host,
        "port": settings.smtp_port,
        "user": settings.smtp_user,
        "from_address": settings.smtp_from,
        "tls": settings.smtp_tls,
        "has_password": bool(settings.smtp_password),
    }


def build_message(email: Email, sender: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(email.to)
    message["Subject"] = email.subject
    message.set_content(email.text)  # the plain-text version, always
    if email.html:
        message.add_alternative(email.html, subtype="html")
        parts = message.get_payload()
        html_part = parts[-1] if isinstance(parts, list) else None
        assert isinstance(html_part, EmailMessage)
        for image in email.images:
            maintype, subtype = image.mime.split("/", 1)
            html_part.add_related(
                image.content,
                maintype=maintype,
                subtype=subtype,
                cid=f"<{image.cid}>",
                filename=image.filename,
                disposition="inline",
            )
    for item in email.attachments:
        maintype, subtype = item.mime.split("/", 1)
        message.add_attachment(
            item.content, maintype=maintype, subtype=subtype, filename=item.filename
        )
    return message


class SmtpMailer:
    def send(self, email: Email) -> None:
        if not is_configured():
            raise MailError("Email isn't set up: SMTP_HOST and SMTP_FROM are needed in .env.")
        assert settings.smtp_host
        assert settings.smtp_from
        message = build_message(email, settings.smtp_from)
        try:
            smtp: smtplib.SMTP
            if settings.smtp_tls == "ssl":
                smtp = smtplib.SMTP_SSL(
                    settings.smtp_host,
                    settings.smtp_port,
                    timeout=SMTP_TIMEOUT_SECONDS,
                    context=ssl.create_default_context(),
                )
            else:
                smtp = smtplib.SMTP(
                    settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS
                )
            with smtp:
                if settings.smtp_tls == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password or "")
                smtp.send_message(message)
        except smtplib.SMTPAuthenticationError:
            raise MailError(
                "The mail server refused the login (SMTP_USER / SMTP_PASSWORD)."
            ) from None
        except smtplib.SMTPRecipientsRefused as exc:
            refused = ", ".join(str(r) for r in exc.recipients)
            raise MailError(f"The mail server refused these recipients: {refused}") from None
        except (smtplib.SMTPException, OSError) as exc:
            raise MailError(
                f"Couldn't send through {settings.smtp_host}:{settings.smtp_port}: {exc}"
            ) from None


_mailer: Mailer = SmtpMailer()


def get_mailer() -> Mailer:
    return _mailer


def set_mailer(mailer: Mailer) -> Mailer:
    """Swap the mailer (tests); returns the previous one."""
    global _mailer
    previous, _mailer = _mailer, mailer
    return previous
