import pytest
from httpx import AsyncClient

from tests.integration.conftest import SeedUsers

PASSWORD = "StrongPassword123!"


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    payload = {"email": "auth@example.com", "password": PASSWORD}
    register = await client.post("/register", json=payload)
    assert register.status_code == 201
    login = await client.post("/login", json=payload)
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_requires_authentication(client: AsyncClient) -> None:
    response = await client.get("/users")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_rejects_invalid_token(client: AsyncClient) -> None:
    response = await client.get("/users", headers={"Authorization": "Bearer invalid-token"})

    assert response.status_code == 401


async def test_returns_page_without_password_hash(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.get("/users", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["items"]
    assert set(body["items"][0]) == {"id", "email", "created_at"}
    assert "password_hash" not in response.text


async def test_empty_result_beyond_last_cursor(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    response = await client.get("/users?after_id=999999", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None, "has_more": False}


@pytest.mark.parametrize("limit", [0, 101, -1])
async def test_rejects_limit_outside_allowed_range(
    client: AsyncClient, auth_headers: dict[str, str], limit: int
) -> None:
    response = await client.get(f"/users?limit={limit}", headers=auth_headers)

    assert response.status_code == 422


async def test_minimal_limit_returns_single_item(
    client: AsyncClient, auth_headers: dict[str, str], seed_users: SeedUsers
) -> None:
    await seed_users(5)

    response = await client.get("/users?limit=1", headers=auth_headers)

    body = response.json()
    assert len(body["items"]) == 1
    assert body["has_more"] is True
    assert body["next_cursor"] == body["items"][0]["id"]


async def test_pages_are_ordered_and_do_not_overlap(
    client: AsyncClient, auth_headers: dict[str, str], seed_users: SeedUsers
) -> None:
    await seed_users(25)

    first = (await client.get("/users?limit=10", headers=auth_headers)).json()
    second = (
        await client.get(f"/users?limit=10&after_id={first['next_cursor']}", headers=auth_headers)
    ).json()

    first_ids = [item["id"] for item in first["items"]]
    second_ids = [item["id"] for item in second["items"]]

    assert len(first_ids) == len(second_ids) == 10
    assert first["has_more"] is True
    assert first_ids == sorted(first_ids)
    assert second_ids == sorted(second_ids)
    assert set(first_ids).isdisjoint(second_ids)
    assert max(first_ids) < min(second_ids)


async def test_last_page_reports_no_more_results(
    client: AsyncClient, auth_headers: dict[str, str], seed_users: SeedUsers
) -> None:
    # 1 зарегистрированный + 4 засеянных = 5 пользователей.
    await seed_users(4)

    page = (await client.get("/users?limit=5", headers=auth_headers)).json()

    assert len(page["items"]) == 5
    assert page["has_more"] is False
    assert page["next_cursor"] == page["items"][-1]["id"]


async def test_full_scan_of_large_table_is_consistent(
    client: AsyncClient, auth_headers: dict[str, str], seed_users: SeedUsers
) -> None:
    """10 000+ записей: страницы не пересекаются и покрывают всю таблицу."""
    await seed_users(10_000)
    expected_total = 10_001

    seen: list[int] = []
    after_id: int | None = None
    while True:
        url = "/users?limit=100" + (f"&after_id={after_id}" if after_id is not None else "")
        page = (await client.get(url, headers=auth_headers)).json()
        seen.extend(item["id"] for item in page["items"])
        if not page["has_more"]:
            break
        after_id = page["next_cursor"]

    assert len(seen) == expected_total
    assert len(set(seen)) == expected_total
    assert seen == sorted(seen)
