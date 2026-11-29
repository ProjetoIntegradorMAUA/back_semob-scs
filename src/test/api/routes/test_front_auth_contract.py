from fastapi.testclient import TestClient

from src.app.api.dependencies import get_user_repository
from src.app.core.config import get_settings
from src.app.main import app
from src.app.services.auth_service import hash_password


class FrontContractUsers:
    def __init__(self):
        self.user = {
            "id": "66f000000000000000000001",
            "nome": "Gestor SEMOB",
            "email": "gestor@semob.com.br",
            "senha_hash": hash_password("senha-correta"),
            "ativo": True,
            "session_version": 0,
        }

    def get_by_email(self, email):
        return self.user if email == self.user["email"] else None

    def get(self, user_id):
        return self.user if user_id == self.user["id"] else None

    def revoke_sessions(self, user_id, changes=None):
        self.user.update(changes or {})
        self.user["session_version"] += 1
        return self.user


def test_front_login_profile_logout_and_cors(monkeypatch):
    monkeypatch.setattr(get_settings(), "jwt_secret_key", "segredo-de-teste-com-trinta-e-dois-caracteres")
    users = FrontContractUsers()
    app.dependency_overrides[get_user_repository] = lambda: users
    try:
        with TestClient(app) as client:
            preflight = client.options(
                "/api/v1/auth/login",
                headers={
                    "Origin": "http://localhost:8080",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers["access-control-allow-origin"] == "http://localhost:8080"

            rejected = client.post(
                "/api/v1/auth/login",
                json={"email": "gestor@semob.com.br", "senha": "senha-errada"},
            )
            assert rejected.status_code == 401

            login = client.post(
                "/api/v1/auth/login",
                json={"email": "gestor@semob.com.br", "senha": "senha-correta"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            profile = client.get("/api/v1/auth/me", headers=headers)
            assert profile.status_code == 200
            assert profile.json()["nome"] == "Gestor SEMOB"
            assert "senha_hash" not in profile.json()

            logout = client.post("/api/v1/auth/logout-all", headers=headers)
            assert logout.status_code == 204
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    finally:
        app.dependency_overrides.clear()
