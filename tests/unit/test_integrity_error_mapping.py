"""Не любой IntegrityError означает занятый email."""

from sqlalchemy.exc import IntegrityError

from app.repositories.users import is_email_unique_violation


class _DriverError(Exception):
    def __init__(self, sqlstate: str, constraint_name: str | None) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate
        self.constraint_name = constraint_name


def _integrity_error(sqlstate: str, constraint_name: str | None) -> IntegrityError:
    return IntegrityError("INSERT INTO users ...", {}, _DriverError(sqlstate, constraint_name))


def test_unique_violation_on_email_is_recognized() -> None:
    assert is_email_unique_violation(_integrity_error("23505", "uq_users_email")) is True


def test_unique_violation_on_another_constraint_is_not_email_conflict() -> None:
    assert is_email_unique_violation(_integrity_error("23505", "uq_users_phone")) is False


def test_foreign_key_violation_is_not_email_conflict() -> None:
    assert is_email_unique_violation(_integrity_error("23503", "fk_users_role_id_roles")) is False


def test_not_null_violation_is_not_email_conflict() -> None:
    assert is_email_unique_violation(_integrity_error("23502", None)) is False


def test_driver_error_wrapped_in_cause_chain_is_recognized() -> None:
    """Так выглядит настоящая ошибка: обёртка знает SQLSTATE, но не имя ограничения."""
    driver_error = _DriverError("23505", "uq_users_email")
    wrapper = _DriverError("23505", None)
    wrapper.__cause__ = driver_error
    error = IntegrityError("INSERT INTO users ...", {}, wrapper)

    assert is_email_unique_violation(error) is True


def test_wrapper_without_matching_constraint_in_chain_is_not_email_conflict() -> None:
    driver_error = _DriverError("23505", "uq_users_phone")
    wrapper = _DriverError("23505", None)
    wrapper.__cause__ = driver_error
    error = IntegrityError("INSERT INTO users ...", {}, wrapper)

    assert is_email_unique_violation(error) is False
