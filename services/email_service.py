# Sending emails (SMTP)
"""
Sends emails through any SMTP server: Gmail, Outlook, Amazon SES, or your email provider.
Settings come from .streamlit/secrets.toml or the environment (.env):

    SMTP_HOST      e.g. smtp.gmail.com or email-smtp.eu-central-1.amazonaws.com
    SMTP_PORT      587 (STARTTLS, default) or 465 (SSL)
    SMTP_USER      login name
    SMTP_PASSWORD  password or app password
    EMAIL_FROM     sender, e.g. "RenovAIte <noreply@example.com>" (default: SMTP_USER)

Without SMTP_HOST nothing is sent and is_configured() is False.
"""

import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Iterable, Optional, Tuple

try:
    import streamlit as st
except ImportError:  # pragma: no cover
    st = None

Attachment = Tuple[str, bytes, str]  # (file name, content, MIME type)


def _setting(name: str) -> str:
    if st is not None:
        try:
            value = st.secrets.get(name)
            if value:
                return str(value).strip()
        except Exception:
            pass
    return (os.getenv(name) or "").strip()


def is_configured() -> bool:
    return bool(_setting("SMTP_HOST"))


def send_email(to: str, subject: str, text: str, html: Optional[str] = None,
               attachments: Iterable[Attachment] = ()) -> Tuple[bool, str]:
    """Sends one email. Returns (sent, error text)."""
    host = _setting("SMTP_HOST")
    if not host:
        return False, "Email sending is not set up."
    if not to or "@" not in to:
        return False, "No valid email address."
    user, password = _setting("SMTP_USER"), _setting("SMTP_PASSWORD")
    port = int(_setting("SMTP_PORT") or 587)

    msg = EmailMessage()
    msg["From"] = _setting("EMAIL_FROM") or user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    for name, data, mime in attachments:
        main, _, sub = mime.partition("/")
        msg.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=name)

    try:
        context = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
            server.starttls(context=context)
        with server:
            if user:
                server.login(user, password)
            server.send_message(msg)
        return True, ""
    except Exception as err:
        print(f"[EMAIL] Sending failed: {type(err).__name__}: {err}")
        return False, "The email couldn't be sent."
