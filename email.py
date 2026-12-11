"""Email delivery helpers using the configured SMTP server."""

import html
import smtplib
import ssl
from email.message import EmailMessage
from typing import Mapping


def _parse_bool(value: object, default: bool) -> bool:
    """Parse boolean-like configuration values safely."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return default


def _extract_smtp_settings(config: Mapping[str, object]) -> dict:
    """Validate and normalize SMTP configuration settings."""
    host = config.get("MAIL_SERVER")
    username = config.get("MAIL_USERNAME")
    password = config.get("MAIL_PASSWORD")
    sender = config.get("MAIL_DEFAULT_SENDER") or username
    port_value = config.get("MAIL_PORT", 587)

    if not isinstance(host, str) or not host.strip():
        raise RuntimeError("MAIL_SERVER must be configured.")
    if not isinstance(username, str) or not username.strip():
        raise RuntimeError("MAIL_USERNAME must be configured.")
    if not isinstance(password, str) or not password:
        raise RuntimeError("MAIL_PASSWORD must be configured.")
    if not isinstance(sender, str) or not sender.strip():
        raise RuntimeError("MAIL_DEFAULT_SENDER or MAIL_USERNAME must be configured.")

    if not isinstance(port_value, (str, int)):
        raise RuntimeError("Email delivery is not configured.")

    try:
        port = int(port_value)
    except (TypeError, ValueError) as error:
        raise RuntimeError("MAIL_PORT must be a valid port number.") from error

    explicit_ssl = config.get("MAIL_USE_SSL")
    use_ssl = _parse_bool(explicit_ssl, default=(port == 465))
    use_tls = _parse_bool(config.get("MAIL_USE_TLS"), default=not use_ssl)

    return {
        "host": host.strip(),
        "port": port,
        "username": username.strip(),
        "password": password,
        "sender": sender.strip(),
        "use_ssl": use_ssl,
        "use_tls": use_tls,
    }


def _send_smtp_email(
    config: Mapping[str, object],
    subject: str,
    recipient: str,
    text_body: str,
    html_body: str | None = None,
) -> None:
    """Send an email message over the configured SMTP server."""
    smtp_cfg = _extract_smtp_settings(config)

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = smtp_cfg["sender"]
    message["To"] = recipient
    message.set_content(text_body)
    if html_body:
        message.add_alternative(html_body, subtype="html")

    tls_context = ssl.create_default_context()
    if smtp_cfg["use_ssl"]:
        with smtplib.SMTP_SSL(
            smtp_cfg["host"], smtp_cfg["port"], timeout=10, context=tls_context
        ) as server:
            server.login(smtp_cfg["username"], smtp_cfg["password"])
            server.send_message(message)
        return

    with smtplib.SMTP(smtp_cfg["host"], smtp_cfg["port"], timeout=10) as server:
        if smtp_cfg["use_tls"]:
            server.starttls(context=tls_context)
        server.login(smtp_cfg["username"], smtp_cfg["password"])
        server.send_message(message)


def send_verification_email(
    config: Mapping[str, object],
    name: str,
    recipient: str,
    verification_code: str,
    expiration_seconds: int = 600,
) -> None:
    """Send an email address verification code through the configured SMTP server."""
    safe_name = html.escape(name)
    safe_code = html.escape(verification_code)
    if expiration_seconds % 60 == 0:
        expiration_text = f"{expiration_seconds // 60} minutes"
    else:
        expiration_text = f"{expiration_seconds} seconds"
    text_body = (
        f"Hello {name},\n\n"
        "Thank you for registering with AI Study Weakness Analyser.\n"
        "Enter this verification code in the app to verify your email address:\n\n"
        f"{verification_code}\n\n"
        f"This code expires in {expiration_text} and can only be used once.\n"
        "If you did not create this account, you can safely ignore this message.\n"
    )
    html_body = (
        "<div style=\"font-family: Arial, sans-serif; line-height: 1.6; color: #1f2937;\">"
        "<h2 style=\"color: #0d6efd;\">Verify Your Email Address</h2>"
        f"<p>Hello {safe_name},</p>"
        "<p>Thank you for registering with <strong>AI Study Weakness Analyser</strong>. "
        "Enter this code on the verification page to activate your login:</p>"
        f"<p style=\"margin: 24px 0; font-size: 30px; letter-spacing: 8px; "
        f"font-weight: bold; color: #0d6efd;\">{safe_code}</p>"
        f"<p style=\"font-size: 13px; color: #6b7280;\">This code expires in {expiration_text} "
        "and can only be used once. "
        "If you did not create an account, you can ignore this email.</p>"
        "</div>"
    )
    _send_smtp_email(
        config=config,
        subject="Your AI Study Weakness Analyser verification code",
        recipient=recipient,
        text_body=text_body,
        html_body=html_body,
    )


def send_password_reset_email(
    config: Mapping[str, object],
    name: str,
    recipient: str,
    reset_url: str,
) -> None:
    """Send a password-reset link through the configured SMTP server."""
    safe_name = html.escape(name)
    safe_url = html.escape(reset_url)
    text_body = (
        f"Hello {name},\n\n"
        "We received a request to reset your AI Study Weakness Analyser password.\n"
        "Open the link below to choose a new password:\n\n"
        f"{reset_url}\n\n"
        "This link will expire in 30 minutes and can only be used once.\n"
        "If you did not request a password reset, please ignore this email.\n"
    )
    html_body = (
        "<div style=\"font-family: Arial, sans-serif; line-height: 1.6; color: #1f2937;\">"
        "<h2 style=\"color: #0d6efd;\">Reset Your Password</h2>"
        f"<p>Hello {safe_name},</p>"
        "<p>We received a request to reset your password for <strong>AI Study Weakness Analyser</strong>. "
        "Click the button below to set a new password:</p>"
        f"<p style=\"margin: 24px 0;\"><a href=\"{safe_url}\" "
        "style=\"background-color: #0d6efd; color: #ffffff; padding: 12px 22px; "
        "text-decoration: none; border-radius: 6px; font-weight: bold;\">Reset Password</a></p>"
        "<p style=\"font-size: 13px; color: #6b7280;\">Or copy and paste this link into your browser:<br>"
        f"<a href=\"{safe_url}\">{safe_url}</a></p>"
        "<p style=\"font-size: 13px; color: #6b7280;\">This link expires in 30 minutes and becomes invalid "
        "once your password is changed. If you did not request this, you can safely ignore this email.</p>"
        "</div>"
    )
    _send_smtp_email(
        config=config,
        subject="Reset your AI Study Weakness Analyser password",
        recipient=recipient,
        text_body=text_body,
        html_body=html_body,
    )
