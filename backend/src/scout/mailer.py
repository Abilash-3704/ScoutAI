"""Outgoing email over SMTP (Mailpit in local dev)."""

import asyncio
import smtplib
from email.message import EmailMessage

from scout.config import Settings


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    def _send(self, message: EmailMessage) -> None:
        with smtplib.SMTP(self._s.smtp_host, self._s.smtp_port, timeout=15) as smtp:
            if self._s.smtp_starttls:
                smtp.starttls()
            if self._s.smtp_username:
                smtp.login(self._s.smtp_username, self._s.smtp_password or "")
            smtp.send_message(message)

    async def send(self, to: str, subject: str, text: str, html: str | None = None) -> None:
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = self._s.smtp_from, to, subject
        message.set_content(text)
        if html:
            message.add_alternative(html, subtype="html")
        await asyncio.to_thread(self._send, message)
