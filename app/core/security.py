from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import Settings

# Параметры задаются явно, а не берутся из умолчаний pwdlib: на них завязан
# расчёт памяти (PASSWORD_HASHING_CONCURRENCY x ARGON2_MEMORY_COST), и молчаливое
# изменение при обновлении библиотеки сломало бы этот расчёт.
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 65536  # KiB, то есть 64 MiB на одно хеширование
ARGON2_PARALLELISM = 4

_password_hash = PasswordHash(
    (
        Argon2Hasher(
            time_cost=ARGON2_TIME_COST,
            memory_cost=ARGON2_MEMORY_COST,
            parallelism=ARGON2_PARALLELISM,
        ),
    )
)


def hash_password(password: str) -> str:
    """Возвращает Argon2-хеш пароля (соль генерируется внутри pwdlib)."""
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Проверяет пароль против хеша.

    Нераспознанный хеш (повреждённая или чужая запись в БД) — это не сбой
    сервера, а несовпадение учётных данных: pwdlib кидает ``UnknownHashError``,
    и без этой ветки логин отдавал бы 500 вместо 401.
    """
    try:
        return _password_hash.verify(password, password_hash)
    except UnknownHashError:
        return False


def create_access_token(user_id: int, settings: Settings) -> str:
    """Создаёт JWT со строковым ``sub`` и ограниченным сроком жизни."""
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(
        payload,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str, settings: Settings) -> int:
    """Проверяет подпись и срок жизни токена и возвращает ID пользователя.

    Список алгоритмов задаётся явно, поэтому токены с ``alg=none`` или с любым
    другим алгоритмом отвергаются на уровне библиотеки.

    :raises jwt.PyJWTError: токен повреждён, просрочен или подписан иначе.
    :raises ValueError: в токене нет корректного ``sub``.
    """
    payload = jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "sub"]},
    )
    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise ValueError("Token subject is missing or has an unexpected type")
    return int(subject)
