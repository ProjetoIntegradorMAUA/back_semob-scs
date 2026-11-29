import smtplib
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.app.api.dependencies import get_password_reset_repository, get_user_repository
from src.app.api.routes import auth
from src.app.core.config import get_settings
from src.app.main import app
from src.app.repositories.password_reset_repository import PasswordResetRepository
from src.app.schemas.password_recovery import PasswordRecoveryConfirm
from src.app.services.password_recovery import code_hash, new_code, send_recovery_email


class Users:
    def __init__(self):
        self.user = {"id": "66f000000000000000000001", "email": "gestor@semob.com.br", "ativo": True}
        self.fail_update = False

    def get_by_email(self, email):
        return self.user if self.user and email == self.user["email"] else None

    def revoke_sessions(self, user_id, changes):
        if self.fail_update:
            return None
        self.user.update(changes)
        return self.user


class Resets:
    def __init__(self):
        self.record = None
        self.cooldown = False

    def issue(self, email, digest, now):
        if self.cooldown:
            return False
        self.record = (email, digest, now)
        return True

    def consume(self, email, digest, now):
        if self.record and self.record[0:2] == (email, digest):
            self.record = None
            return True
        return False

    def discard(self, email):
        self.record = None


def test_password_recovery_http_flow(monkeypatch):
    users, resets, sent = Users(), Resets(), []
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_password_reset_repository] = lambda: resets
    settings = get_settings()
    monkeypatch.setattr(settings, "smtp_host", "localhost")
    monkeypatch.setattr(settings, "jwt_secret_key", "segredo-de-teste-com-trinta-e-dois-caracteres")
    monkeypatch.setattr(auth, "new_code", lambda: "123456")
    monkeypatch.setattr(auth, "send_recovery_email", lambda email, code, _: sent.append((email, code)))
    payload = {"email": "gestor@semob.com.br"}
    confirmation = {**payload, "codigo": "123456", "nova_senha": "senha-nova-123", "confirmacao_senha": "senha-nova-123"}
    try:
        with TestClient(app) as client:
            assert client.post("/api/v1/auth/password-recovery/request", json=payload).status_code == 202
            assert sent == [(payload["email"], "123456")]
            resets.cooldown = True
            assert client.post("/api/v1/auth/password-recovery/request", json=payload).status_code == 202
            assert len(sent) == 1
            resets.cooldown = False
            assert client.post("/api/v1/auth/password-recovery/confirm", json={**confirmation, "codigo": "000000"}).status_code == 400
            assert client.post("/api/v1/auth/password-recovery/confirm", json=confirmation).status_code == 204
            assert users.user["senha_hash"]
            assert client.post("/api/v1/auth/password-recovery/confirm", json=confirmation).status_code == 400

            users.user["ativo"] = False
            assert client.post("/api/v1/auth/password-recovery/request", json=payload).status_code == 202
            assert len(sent) == 1
            users.user["ativo"] = True
            users.user = None
            assert client.post("/api/v1/auth/password-recovery/request", json=payload).status_code == 202
            users.user = {"id": "1", "email": payload["email"], "ativo": True}

            resets.issue(payload["email"], code_hash(payload["email"], "123456", settings.jwt_secret_key), datetime.now(timezone.utc))
            users.user = None
            assert client.post("/api/v1/auth/password-recovery/confirm", json=confirmation).status_code == 400
            users.user = {"id": "1", "email": payload["email"], "ativo": False}
            resets.issue(payload["email"], code_hash(payload["email"], "123456", settings.jwt_secret_key), datetime.now(timezone.utc))
            assert client.post("/api/v1/auth/password-recovery/confirm", json=confirmation).status_code == 400
            users.user["ativo"] = True
            users.fail_update = True
            resets.issue(payload["email"], code_hash(payload["email"], "123456", settings.jwt_secret_key), datetime.now(timezone.utc))
            assert client.post("/api/v1/auth/password-recovery/confirm", json=confirmation).status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_password_recovery_smtp_unavailable_and_send_failure(monkeypatch):
    users, resets = Users(), Resets()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_password_reset_repository] = lambda: resets
    settings = get_settings()
    with monkeypatch.context() as patch:
        patch.setattr(settings, "smtp_host", "")
        with TestClient(app) as client:
            assert client.post("/api/v1/auth/password-recovery/request", json={"email": users.user["email"]}).status_code == 503
    monkeypatch.setattr(settings, "smtp_host", "localhost")
    monkeypatch.setattr(auth, "send_recovery_email", MagicMock(side_effect=smtplib.SMTPException("offline")))
    try:
        with TestClient(app) as client:
            assert client.post("/api/v1/auth/password-recovery/request", json={"email": users.user["email"]}).status_code == 503
            assert resets.record is None
    finally:
        app.dependency_overrides.clear()


def test_password_recovery_validation_and_repository():
    assert isinstance(get_password_reset_repository(MagicMock()), PasswordResetRepository)
    with pytest.raises(ValidationError):
        PasswordRecoveryConfirm(email="gestor@semob.com.br", codigo="123456", nova_senha="senha-nova", confirmacao_senha="diferente")
    collection = MagicMock()
    repository = PasswordResetRepository(MagicMock(password_resets=collection))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    collection.find_one.return_value = None
    assert repository.issue("gestor@semob.com.br", "digest", now)
    collection.replace_one.assert_called_once()
    collection.find_one.return_value = {"created_at": now - timedelta(seconds=20)}
    assert not repository.issue("gestor@semob.com.br", "digest", now)
    collection.find_one_and_update.return_value = {"consumed": True}
    assert repository.consume("gestor@semob.com.br", "digest", now)
    collection.find_one_and_update.return_value = None
    assert not repository.consume("gestor@semob.com.br", "bad", now)
    collection.update_one.assert_called_once()
    repository.discard("gestor@semob.com.br")
    collection.delete_one.assert_called_once()


def test_password_recovery_code_and_smtp_modes(monkeypatch):
    monkeypatch.setattr("src.app.services.password_recovery.secrets.randbelow", lambda _: 7)
    assert new_code() == "000007"
    assert code_hash("GESTOR@SEMOB.COM.BR", "123456", "key") == code_hash("gestor@semob.com.br", "123456", "key")
    sent = []

    class Server:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("smtp.local", 587, 10)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            sent.append("tls")

        def login(self, user, password):
            sent.append((user, password))

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr("src.app.services.password_recovery.smtplib.SMTP", Server)
    monkeypatch.setattr("src.app.services.password_recovery.smtplib.SMTP_SSL", Server)
    settings = get_settings().model_copy(update={"smtp_host": "smtp.local", "smtp_port": 587, "smtp_username": "user", "smtp_password": "pass"})
    send_recovery_email("gestor@semob.com.br", "123456", settings)
    assert sent[0] == "tls"
    assert sent[1] == ("user", "pass")
    assert "123456" in sent[2].get_content()
    sent.clear()
    send_recovery_email("gestor@semob.com.br", "123456", settings.model_copy(update={"smtp_ssl": True, "smtp_username": ""}))
    assert len(sent) == 1
