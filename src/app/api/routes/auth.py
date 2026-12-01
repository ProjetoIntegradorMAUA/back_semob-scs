import logging
import smtplib
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from src.app.api.dependencies import (
    get_current_user,
    get_password_reset_repository,
    get_user_repository,
)
from src.app.core.config import get_settings
from src.app.repositories.password_reset_repository import PasswordResetRepository
from src.app.repositories.user_repository import UserRepository
from src.app.schemas.password_recovery import PasswordRecoveryConfirm, PasswordRecoveryRequest
from src.app.schemas.user import (
    CurrentUserUpdate,
    PasswordChange,
    TokenResponse,
    UserLogin,
    UserResponse,
)
from src.app.services.auth_service import (
    authenticate_user,
    create_access_token,
    hash_password,
    verify_password,
)
from src.app.services.password_recovery import code_hash, new_code, send_recovery_email

router = APIRouter(prefix="/auth", tags=["Autenticação"])
logger = logging.getLogger(__name__)


def _public_user(user: dict) -> UserResponse:
    return UserResponse.from_document(user)


@router.post("/password-recovery/request", status_code=status.HTTP_202_ACCEPTED)
def request_password_recovery(
    data: PasswordRecoveryRequest,
    users: Annotated[UserRepository, Depends(get_user_repository)],
    resets: Annotated[PasswordResetRepository, Depends(get_password_reset_repository)],
):
    settings = get_settings()
    if not settings.smtp_host:
        raise HTTPException(status_code=503, detail="Recuperação por e-mail indisponível.")
    email = str(data.email).lower()
    user = users.get_by_email(email)
    if user and user.get("ativo", True):
        code = new_code()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if resets.issue(email, code_hash(email, code, settings.jwt_secret_key), now):
            try:
                send_recovery_email(email, code, settings)
            except (OSError, smtplib.SMTPException):
                resets.discard(email)
                logger.exception("Falha no envio da recuperação de senha")
                raise HTTPException(
                    status_code=503, detail="Recuperação por e-mail indisponível."
                ) from None
    return {"message": "Se a conta existir, enviaremos um código de recuperação."}


@router.post("/password-recovery/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_recovery(
    data: PasswordRecoveryConfirm,
    users: Annotated[UserRepository, Depends(get_user_repository)],
    resets: Annotated[PasswordResetRepository, Depends(get_password_reset_repository)],
):
    email = str(data.email).lower()
    settings = get_settings()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    digest = code_hash(email, data.codigo, settings.jwt_secret_key)
    if not resets.consume(email, digest, now):
        raise HTTPException(status_code=400, detail="Código inválido ou expirado.")
    user = users.get_by_email(email)
    if user is None or not user.get("ativo", True):
        raise HTTPException(status_code=400, detail="Código inválido ou expirado.")
    updated = users.revoke_sessions(user["id"], {"senha_hash": hash_password(data.nova_senha)})
    if updated is None:
        raise HTTPException(status_code=400, detail="Código inválido ou expirado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/me",
    response_model=UserResponse,
    description="Retorna o perfil associado ao token sem expor o hash da senha.",
)
def get_authenticated_user(
    user: Annotated[dict, Depends(get_current_user)],
):
    return _public_user(user)


@router.patch("/me", response_model=UserResponse)
def update_authenticated_user(
    data: CurrentUserUpdate,
    user: Annotated[dict, Depends(get_current_user)],
    repository: Annotated[UserRepository, Depends(get_user_repository)],
):
    updated = repository.update(user["id"], {"nome": data.nome})
    if updated is None:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    return _public_user(updated)


@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_authenticated_user_password(
    data: PasswordChange,
    user: Annotated[dict, Depends(get_current_user)],
    repository: Annotated[UserRepository, Depends(get_user_repository)],
):
    if not verify_password(data.senha_atual, user["senha_hash"]):
        raise HTTPException(status_code=400, detail="Senha atual incorreta.")
    updated = repository.revoke_sessions(
        user["id"],
        {"senha_hash": hash_password(data.nova_senha)},
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all_sessions(
    user: Annotated[dict, Depends(get_current_user)],
    repository: Annotated[UserRepository, Depends(get_user_repository)],
):
    if repository.revoke_sessions(user["id"]) is None:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/login", response_model=TokenResponse)
def login(
    data: UserLogin,
    repository: Annotated[UserRepository, Depends(get_user_repository)],
):
    user = authenticate_user(repository, str(data.email), data.senha)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha inválidos.",
        )

    settings = get_settings()
    return TokenResponse(
        access_token=create_access_token(
            user["id"], settings, user.get("session_version", 0)
        ),
        expires_in=settings.access_token_expire_minutes * 60,
    )
