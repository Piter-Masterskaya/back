"""Проверки разбора дат выставок KGallery и фильтрации архива."""

from datetime import date, datetime

from bs4 import BeautifulSoup
from parser import is_current, parse_range


def test_explicit_range_includes_end_date():
    """Разбирает начало и конец диапазона с указанными годами."""
    starts_at, ends_at = parse_range(
        '02 октября 2026 - 14 марта 2027',
        date(2026, 12, 21),
    )

    assert starts_at == datetime(2026, 10, 2)
    assert ends_at == datetime(2027, 3, 14)


def test_old_exhibition_is_filtered():
    """Исключает выставку, период которой уже завершился."""
    starts_at, ends_at = parse_range(
        '19 июля 2026 - 31 октября 2026',
        date(2026, 12, 21),
    )

    assert not is_current(starts_at, ends_at, date(2026, 12, 21))


def test_until_date_does_not_invent_start_date():
    """Не выдумывает начало, если опубликована только дата окончания."""
    starts_at, ends_at = parse_range(
        'До 25 марта 2027 года',
        date(2026, 12, 21),
    )

    assert starts_at is None
    assert ends_at == datetime(2027, 3, 25)


def test_unparseable_dated_card_is_not_assumed_current(monkeypatch):
    """Пропускает карточку, если опубликованный период не разобран."""
    import parser

    soup = BeautifulSoup(
        """
        <div class="t772__col">
          <div class="t-card__uptitle">17 октября 2025 - 09 марта 2025</div>
          <div class="t-card__title"><a href="/archive">Архивная выставка</a></div>
        </div>
        """,
        'lxml',
    )
    monkeypatch.setattr(parser, 'get_soup', lambda url: soup)

    assert parser.collect_events(date(2026, 12, 21)) == []
