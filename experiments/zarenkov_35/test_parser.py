"""Проверки разбора дат событий галереи Заренкова."""

from datetime import date, datetime

from parser import is_current, parse_range


def test_numeric_range_with_explicit_years():
    """Разбирает цифровой диапазон с явно заданными годами."""
    starts_at, ends_at = parse_range(
        '17.12.2026 - 17.01.2027',
        date(2026, 12, 21),
    )

    assert starts_at == datetime(2026, 12, 17)
    assert ends_at == datetime(2027, 1, 17)


def test_range_without_year_uses_current_period():
    """Восстанавливает годы диапазона без указания года."""
    starts_at, ends_at = parse_range(
        '24.11 - 15.01',
        date(2026, 12, 21),
    )

    assert starts_at == datetime(2026, 11, 24)
    assert ends_at == datetime(2027, 1, 15)


def test_event_date_without_year_uses_next_occurrence():
    """Определяет ближайший будущий год для даты без года."""
    starts_at, ends_at = parse_range('27 декабря', date(2026, 12, 21))

    assert starts_at == datetime(2026, 12, 27)
    assert ends_at is None


def test_expired_range_is_not_current():
    """Исключает диапазон, завершившийся до текущей даты."""
    starts_at, ends_at = parse_range(
        '24.11 - 15.12',
        date(2026, 12, 21),
    )

    assert not is_current(starts_at, ends_at, date(2026, 12, 21))
