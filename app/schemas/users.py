from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr

# Значения по умолчанию и границы страницы для GET /users.
DEFAULT_PAGE_LIMIT = 50
MIN_PAGE_LIMIT = 1
MAX_PAGE_LIMIT = 100


class UserRead(BaseModel):
    """Публичное представление пользователя. password_hash сюда не попадает."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    created_at: datetime


class UsersPage(BaseModel):
    items: list[UserRead]
    next_cursor: int | None
    has_more: bool
