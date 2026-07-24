"""Структурированное логирование: одна строка JSON на запись, без лишних полей."""

import json
import logging
import sys
from typing import Any

import pytest

from app.core.logging import JsonFormatter


def _format(record: logging.LogRecord) -> dict[str, Any]:
    rendered = JsonFormatter().format(record)
    assert "\n" not in rendered, "запись должна укладываться в одну строку"
    payload: dict[str, Any] = json.loads(rendered)
    return payload


def _record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="app.test", level=logging.INFO, pathname=__file__, lineno=1,
        msg=message, args=None, exc_info=None,
    )
    record.__dict__.update(extra)
    return record


def test_record_is_rendered_as_json_with_expected_keys() -> None:
    payload = _format(_record("User registered"))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["message"] == "User registered"
    assert payload["timestamp"]


def test_extra_fields_are_promoted_to_top_level() -> None:
    payload = _format(_record("User registered", user_id=42, app_env="test"))

    assert payload["user_id"] == 42
    assert payload["app_env"] == "test"


def test_internal_record_attributes_are_not_leaked() -> None:
    """В лог не должны попадать pathname, args и прочая кухня LogRecord."""
    payload = _format(_record("User registered", user_id=42))

    assert set(payload) == {"timestamp", "level", "logger", "message", "user_id"}


def test_percent_style_arguments_are_interpolated() -> None:
    """uvicorn пишет access-лог через %-подстановку — она должна отработать."""
    record = logging.LogRecord(
        name="uvicorn.access", level=logging.INFO, pathname=__file__, lineno=1,
        msg="%s - %s", args=("GET /users", 200), exc_info=None,
    )

    assert _format(record)["message"] == "GET /users - 200"


def test_exception_goes_to_a_dedicated_field() -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="app.test", level=logging.ERROR, pathname=__file__, lineno=1,
        msg="Unhandled application error", args=None, exc_info=exc_info,
    )
    payload = _format(record)

    assert payload["message"] == "Unhandled application error"
    assert "RuntimeError: boom" in payload["exception"]


def test_non_serializable_extra_does_not_break_the_line() -> None:
    """Логирование не должно падать из-за неожиданного типа в extra."""
    payload = _format(_record("Rate limiter storage is unavailable", limiter=object()))

    assert isinstance(payload["limiter"], str)


@pytest.mark.parametrize("message", ["кириллица", 'кавычки "и" \\ слеши'])
def test_unicode_survives_without_escaping(message: str) -> None:
    payload = _format(_record(message))

    assert payload["message"] == message
