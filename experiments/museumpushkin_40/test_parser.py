"""Проверки разбора дат афиши Музея Пушкина."""

from datetime import date, datetime

from parser import is_current, parse_range


def test_range_without_year_crosses_new_year():
    """Правильно определяет годы диапазона на стыке календарных лет."""
    starts_at, ends_at = parse_range(
        '26 декабря - 6 января',
        date(2026, 12, 21),
    )

    assert starts_at == datetime(2026, 12, 26)
    assert ends_at == datetime(2027, 1, 6)


def test_until_date_is_the_end_only():
    """Сохраняет только окончание для периода «до указанной даты»."""
    starts_at, ends_at = parse_range(
        'До 25 марта 2027 года',
        date(2026, 12, 21),
    )

    assert starts_at is None
    assert ends_at == datetime(2027, 3, 25)
    assert is_current(starts_at, ends_at, date(2026, 12, 21))


def test_expired_event_is_filtered():
    """Исключает событие с уже прошедшим периодом."""
    assert not is_current(
        datetime(2026, 11, 1),
        datetime(2026, 11, 30),
        date(2026, 12, 1),
    )


def test_time_is_not_parsed_as_a_date():
    """Не принимает минуты из времени события за название месяца."""
    starts_at, ends_at = parse_range(
        '5 января в 11:00 и 13:00',
        date(2026, 12, 21),
    )

    assert starts_at == datetime(2027, 1, 5)
    assert ends_at is None
