from app.repositories.users import UserRepository
from app.schemas.users import UserRead, UsersPage


class UserService:
    def __init__(self, repository: UserRepository) -> None:
        self._repository = repository

    async def list_page(self, after_id: int | None, limit: int) -> UsersPage:
        """Возвращает keyset-страницу пользователей.

        Запрашиваем ``limit + 1`` записей: лишняя запись говорит о наличии
        следующей страницы и в ответ не попадает.
        """
        rows = await self._repository.list_after(after_id=after_id, limit=limit + 1)
        has_more = len(rows) > limit
        items = rows[:limit]
        return UsersPage(
            items=[UserRead.model_validate(user) for user in items],
            next_cursor=items[-1].id if items else None,
            has_more=has_more,
        )
