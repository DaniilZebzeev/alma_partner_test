import pytest

from app.models.user import normalize_email
from app.schemas.auth import RegisterRequest, normalize_email_input


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("user@example.com", "user@example.com"),
        ("  user@example.com  ", "user@example.com"),
        ("USER@EXAMPLE.COM", "user@example.com"),
        ("\tUser@Example.Com\n", "user@example.com"),
    ],
)
def test_normalize_email(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


def test_register_request_applies_normalization() -> None:
    request = RegisterRequest(email="  ADMIN@Example.COM ", password="StrongPassword123!")

    assert request.email == "admin@example.com"


@pytest.mark.parametrize("raw", [None, 42, ["user@example.com"]])
def test_non_string_input_is_left_to_pydantic(raw: object) -> None:
    """BeforeValidator не должен падать сам — про формат сообщит pydantic."""
    assert normalize_email_input(raw) is raw
