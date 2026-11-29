from pydantic import EmailStr, Field, model_validator

from src.app.schemas.common import ApiSchema


class PasswordRecoveryRequest(ApiSchema):
    email: EmailStr


class PasswordRecoveryConfirm(PasswordRecoveryRequest):
    codigo: str = Field(pattern=r"^\d{6}$")
    nova_senha: str = Field(min_length=8, max_length=128)
    confirmacao_senha: str

    @model_validator(mode="after")
    def validate_confirmation(self):
        if self.nova_senha != self.confirmacao_senha:
            raise ValueError("A confirmação não confere com a nova senha.")
        return self
