from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import enforce_register_rate_limit, get_auth_service
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse
from app.schemas.users import UserRead
from app.services.auth import AuthService

router = APIRouter(tags=["auth"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserRead,
    summary="Регистрация пользователя",
    dependencies=[Depends(enforce_register_rate_limit)],
    responses={
        status.HTTP_409_CONFLICT: {"description": "Email уже зарегистрирован"},
        status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Превышен лимит запросов"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Redis недоступен"},
    },
)
async def register(
    payload: RegisterRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserRead:
    user = await service.register(email=payload.email, password=payload.password)
    return UserRead.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Получение JWT access token",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Неверные учётные данные"}},
)
async def login(
    payload: LoginRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    access_token = await service.login(email=payload.email, password=payload.password)
    return TokenResponse(access_token=access_token)
