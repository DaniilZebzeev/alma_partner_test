from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# 320 = 64 (local part) + 1 (@) + 255 (domain) — верхняя граница длины email.
EMAIL_MAX_LENGTH = 320
# Argon2id-хеш в PHC-формате занимает ~100 символов; 255 даёт запас на смену параметров.
PASSWORD_HASH_MAX_LENGTH = 255


def normalize_email(email: str) -> str:
    """Канонический вид email: без пробелов по краям и в нижнем регистре.

    Живёт рядом с моделью, а не в схемах, потому что это инвариант хранения:
    уникальное ограничение ``uq_users_email`` работает по точному совпадению
    строки, поэтому в базу должен попадать только нормализованный email.
    Полная RFC-нормализация локальной части намеренно не выполняется.
    """
    return email.strip().lower()


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # unique=True -> ограничение uq_users_email, единственный источник истины
    # при конкурентной регистрации.
    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(PASSWORD_HASH_MAX_LENGTH), nullable=False)
    # Значение задаёт база. SQLAlchemy забирает его из RETURNING этого же INSERT,
    # поэтому ленивой догрузки (и неожиданного IO в async-коде) не происходит.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
