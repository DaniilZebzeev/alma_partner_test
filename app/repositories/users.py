from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import EmailAlreadyRegisteredError
from app.models.user import User, normalize_email

# PostgreSQL: unique_violation
_UNIQUE_VIOLATION_SQLSTATE = "23505"
_EMAIL_UNIQUE_CONSTRAINT = "uq_users_email"


def is_email_unique_violation(error: IntegrityError) -> bool:
    """Проверяет, что нарушено именно ограничение уникальности email.

    Любое другое нарушение целостности (другое ограничение, NOT NULL, FK)
    не должно превращаться в 409 — оно пробрасывается наверх как есть.

    Цепочка ``__cause__`` проходится целиком: обёртка SQLAlchemy над asyncpg
    несёт ``sqlstate``, но имя ограничения известно только исходной ошибке
    драйвера, поэтому останавливаться на первом же совпадении по SQLSTATE нельзя.
    """
    candidate: BaseException | None = error.orig
    while candidate is not None:
        sqlstate = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        constraint_name = getattr(candidate, "constraint_name", None)
        if sqlstate == _UNIQUE_VIOLATION_SQLSTATE and constraint_name == _EMAIL_UNIQUE_CONSTRAINT:
            return True
        candidate = candidate.__cause__
    return False


class UserRepository:
    """Доступ к данным пользователей. Транзакцией управляет репозиторий.

    Email нормализуется здесь, а не только в Pydantic-схеме HTTP-слоя.
    ``uq_users_email`` — ограничение на точное совпадение строки, поэтому
    ``User@Example.com`` и ``user@example.com`` оно бы не считало дублями.
    Держать этот инвариант на слое, до которого можно не дойти (админский
    скрипт, bulk-import, будущий эндпоинт), — значит не держать его вовсе.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_email(self, email: str) -> User | None:
        result = await self._session.execute(
            select(User).where(User.email == normalize_email(email))
        )
        return result.scalar_one_or_none()

    async def create(self, email: str, password_hash: str) -> User:
        """Создаёт пользователя в транзакции.

        Единственная настоящая защита от дублей — уникальное ограничение
        PostgreSQL. Конкурентный INSERT приводит к IntegrityError, после
        которого выполняется rollback (иначе сессия останется в состоянии
        failed transaction), а наружу отдаётся доменная ошибка 409.
        """
        user = User(email=normalize_email(email), password_hash=password_hash)
        self._session.add(user)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            if is_email_unique_violation(error):
                raise EmailAlreadyRegisteredError from error
            raise
        return user

    async def list_after(self, after_id: int | None, limit: int) -> list[User]:
        """Keyset-страница: ``WHERE id > after_id ORDER BY id LIMIT :limit``.

        Возвращает ровно то, что попросили: вызывающий код запрашивает
        ``limit + 1`` записей, чтобы узнать о наличии следующей страницы.
        """
        query = select(User).order_by(User.id.asc()).limit(limit)
        if after_id is not None:
            query = query.where(User.id > after_id)
        result = await self._session.execute(query)
        return list(result.scalars().all())
