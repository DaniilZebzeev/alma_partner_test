from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.security import (
    ARGON2_MEMORY_COST,
    ARGON2_PARALLELISM,
    ARGON2_TIME_COST,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

PASSWORD = "StrongPassword123!"


def test_hash_is_argon2_and_salted() -> None:
    first = hash_password(PASSWORD)
    second = hash_password(PASSWORD)

    assert first.startswith("$argon2")
    assert first != PASSWORD
    assert first != second  # разная соль
    assert verify_password(PASSWORD, first)
    assert not verify_password("AnotherPassword1!", first)


def test_argon2_parameters_are_pinned() -> None:
    """Параметры заданы явно, а не унаследованы из умолчаний pwdlib.

    На них завязан расчёт памяти под PASSWORD_HASHING_CONCURRENCY, поэтому
    их молчаливое изменение при обновлении библиотеки должно ломать тест,
    а не оценку потребления памяти в проде.
    """
    assert f"m={ARGON2_MEMORY_COST}" in hash_password(PASSWORD)
    assert f"t={ARGON2_TIME_COST}" in hash_password(PASSWORD)
    assert f"p={ARGON2_PARALLELISM}" in hash_password(PASSWORD)


@pytest.mark.parametrize(
    "stored_hash",
    ["", "not-a-hash-at-all", "$unknown$v=19$whatever", "seeded-hash-not-a-real-argon2-hash"],
)
def test_unrecognized_hash_is_a_mismatch_not_a_crash(stored_hash: str) -> None:
    """Повреждённая запись в password_hash — это 401, а не 500.

    pwdlib кидает UnknownHashError, если ни один хешер не опознал строку.
    """
    assert verify_password(PASSWORD, stored_hash) is False


def test_access_token_roundtrip(settings: Settings) -> None:
    token = create_access_token(42, settings)

    assert decode_access_token(token, settings) == 42


def test_token_signed_with_another_secret_is_rejected(settings: Settings) -> None:
    foreign = settings.model_copy(update={"jwt_secret_key": SecretStr("another-secret")})
    token = create_access_token(42, foreign)

    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(token, settings)


def test_expired_token_is_rejected(settings: Settings) -> None:
    expired_at = datetime.now(UTC) - timedelta(seconds=1)
    token = jwt.encode(
        {"sub": "42", "exp": int(expired_at.timestamp())},
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token, settings)


def test_token_without_subject_is_rejected(settings: Settings) -> None:
    token = jwt.encode(
        {"exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())},
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(jwt.MissingRequiredClaimError):
        decode_access_token(token, settings)
