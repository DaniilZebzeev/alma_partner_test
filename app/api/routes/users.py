from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_current_user_id, get_user_service
from app.schemas.users import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, MIN_PAGE_LIMIT, UsersPage
from app.services.users import UserService

router = APIRouter(tags=["users"])


@router.get(
    "/users",
    response_model=UsersPage,
    summary="Список пользователей (cursor pagination)",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Требуется Bearer token"}},
)
async def list_users(
    service: Annotated[UserService, Depends(get_user_service)],
    _current_user_id: Annotated[int, Depends(get_current_user_id)],
    limit: Annotated[
        int,
        Query(ge=MIN_PAGE_LIMIT, le=MAX_PAGE_LIMIT, description="Размер страницы"),
    ] = DEFAULT_PAGE_LIMIT,
    after_id: Annotated[
        int | None,
        Query(ge=1, description="ID последнего пользователя предыдущей страницы"),
    ] = None,
) -> UsersPage:
    return await service.list_page(after_id=after_id, limit=limit)
