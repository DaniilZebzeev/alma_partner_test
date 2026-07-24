import pytest
from fastapi import Request

from app.api.dependencies import get_client_ip
from app.core.config import Settings

PROXY_IP = "10.0.0.1"
REAL_CLIENT_IP = "203.0.113.7"


def _request(peer_ip: str, forwarded_for: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode()))
    return Request({"type": "http", "headers": headers, "client": (peer_ip, 41234)})


def test_uses_peer_address_by_default(settings: Settings) -> None:
    request = _request(peer_ip=PROXY_IP, forwarded_for=REAL_CLIENT_IP)

    assert get_client_ip(request, settings) == PROXY_IP


def test_forged_forwarded_for_is_ignored(settings: Settings) -> None:
    """Клиент не может подменить свой IP и получить чужой лимит."""
    request = _request(peer_ip="198.51.100.5", forwarded_for="1.1.1.1, 2.2.2.2")

    assert get_client_ip(request, settings) == "198.51.100.5"


def test_forwarded_for_is_used_behind_a_trusted_proxy(settings: Settings) -> None:
    trusted = settings.model_copy(update={"trusted_proxy_ips": (PROXY_IP,)})
    # Левую запись прислал клиент, правую добавил доверенный прокси.
    request = _request(peer_ip=PROXY_IP, forwarded_for=f"1.1.1.1, {REAL_CLIENT_IP}")

    assert get_client_ip(request, trusted) == REAL_CLIENT_IP


@pytest.mark.parametrize(
    "forwarded_for",
    ["not-an-ip", "", "  ", "1.1.1.1, definitely-not-an-ip", "x" * 4096, "203.0.113.7:8080"],
)
def test_malformed_forwarded_for_falls_back_to_peer_address(
    settings: Settings, forwarded_for: str
) -> None:
    """Мусор из заголовка не должен попадать в ключ Redis.

    Иначе клиент за прокси, пробрасывающим заголовок как есть, управляет и
    количеством ключей, и их длиной.
    """
    trusted = settings.model_copy(update={"trusted_proxy_ips": (PROXY_IP,)})
    request = _request(peer_ip=PROXY_IP, forwarded_for=forwarded_for)

    assert get_client_ip(request, trusted) == PROXY_IP


def test_ipv6_forwarded_for_is_accepted(settings: Settings) -> None:
    trusted = settings.model_copy(update={"trusted_proxy_ips": (PROXY_IP,)})
    request = _request(peer_ip=PROXY_IP, forwarded_for="2001:db8::1")

    assert get_client_ip(request, trusted) == "2001:db8::1"


def test_missing_client_in_scope_does_not_crash(settings: Settings) -> None:
    request = Request({"type": "http", "headers": [], "client": None})

    assert get_client_ip(request, settings) == "unknown"
