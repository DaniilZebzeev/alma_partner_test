from typing import Annotated

from pydantic import BaseModel, BeforeValidator, EmailStr, Field

from app.models.user import EMAIL_MAX_LENGTH, normalize_email

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def normalize_email_input(value: object) -> object:
    """BeforeValidator поверх :func:`normalize_email`.

    Нестроковый вход отдаётся pydantic как есть: про формат он сообщит сам,
    и его 422 будет понятнее, чем ``AttributeError`` отсюда.
    """
    if isinstance(value, str):
        return normalize_email(value)
    return value


NormalizedEmail = Annotated[
    EmailStr,
    BeforeValidator(normalize_email_input),
    Field(max_length=EMAIL_MAX_LENGTH, examples=["user@example.com"]),
]

Password = Annotated[
    str,
    Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        examples=["StrongPassword123!"],
    ),
]


class RegisterRequest(BaseModel):
    email: NormalizedEmail
    password: Password


class LoginRequest(BaseModel):
    email: NormalizedEmail
    # Длина пароля здесь не ограничивается вообще: и слишком короткий, и слишком
    # длинный пароль — это неверные учётные данные (401), а не ошибка формата
    # запроса (422). Стоимость Argon2 от длины входа не зависит.
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
