import hashlib
import hmac
import secrets
import smtplib
from email.message import EmailMessage

from src.app.core.config import Settings


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def code_hash(email: str, code: str, secret: str) -> str:
    return hmac.new(
        secret.encode(), f"{email.lower()}:{code}".encode(), hashlib.sha256
    ).hexdigest()


def send_recovery_email(email: str, code: str, settings: Settings) -> None:
    message = EmailMessage()
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message["Subject"] = "SEMOB-SCS: recuperação de senha"
    message.set_content(
        f"Seu código de recuperação é {code}. Ele expira em 10 minutos. "
        "Se você não solicitou a troca, ignore esta mensagem."
    )
    smtp_class = smtplib.SMTP_SSL if settings.smtp_ssl else smtplib.SMTP
    with smtp_class(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        if settings.smtp_starttls and not settings.smtp_ssl:
            server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
