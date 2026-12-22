from html import escape
from datetime import date, time


def safe(value) -> str:
    if value is None:
        return 'Не указано'
    return escape(str(value))


def format_date(value):
    if isinstance(value, str):
        value = date.fromisoformat(value)
    return value.strftime('%d.%m.%Y')


def format_time(value):
    if isinstance(value, str):
        value = time.fromisoformat(value)
    return value.strftime('%H:%M')


def format_description(description):
    if not description:
        return 'Не указано'

    if isinstance(description, list):
        return '\n'.join(
            f'• {safe(item)}'
            for item in description
            if item
        ) or 'Не указано'

    return safe(description)


def format_description_changes(changes):
    added = changes.get('added', [])
    removed = changes.get('removed', [])
    if not added and not removed:
        return ''

    lines = ['<b>📝 Изменения в описании:</b>']

    if added:
        lines.append('<b>➕ Добавлено:</b>')
        for sentence in added:
            lines.append(f'• {safe(sentence)}')

    if removed:
        lines.append('<b>➖ Удалено:</b>')
        for sentence in removed:
            lines.append(f'• {safe(sentence)}')

    return '\n'.join(lines)


def format_event(event: dict) -> str:
    cast = event.get('cast') or []
    cast_text = (
        '\n'.join(f'• {safe(actor)}' for actor in cast)
        if cast
        else 'Не указан'
    )
    description = format_description(
        event.get('description')
    )
    event_date = (
        safe(format_date(event['date']))
        if event.get('date')
        else 'Не указана'
    )
    event_time = (
        safe(format_time(event['time']))
        if event.get('time')
        else 'Не указано'
    )

    links = []
    if event.get('ticket_url'):
        links.append(f'<a href="{safe(event["ticket_url"])}">Билеты</a>')
    if event.get('source_url'):
        links.append(f'<a href="{safe(event["source_url"])}">Сайт</a>')

    return (
        '🆕 <b>НОВОЕ МЕРОПРИЯТИЕ</b>\n\n'
        f'🎭 <b>{safe(event.get("title"))}</b>\n\n'
        f'🏛 <b>Площадка:</b> {safe(event.get("venue"))}\n'
        f'📅 <b>Дата:</b> {event_date}\n'
        f'🕒 <b>Время:</b> {event_time}\n'
        f'🎼 <b>Тип:</b> {safe(event.get("event_type"))}\n\n'
        f'<b>Описание:</b>\n{description}\n\n'
        f'<b>Состав:</b>\n{cast_text}\n\n'
        f'<b>Дирижёр:</b> {safe(event.get("conductor"))}\n\n'
        + ' | '.join(links)
    )


def format_update(event: dict, changes: dict) -> str:
    lines = []
    labels = {
        'title': 'Название',
        'date': 'Дата',
        'time': 'Время',
        'venue': 'Место проведения',
        'event_type': 'Тип события',
        'conductor': 'Дирижёр',
        'source_url': 'Ссылка',
        'ticket_url': 'Ссылка на билеты',
    }

    for field, values in changes.items():
        if field == 'description':
            description_text = format_description_changes(values)
            if description_text:
                lines.append(description_text)
            continue

        if field == 'cast':
            for item in values.get('details', []):
                role = safe(item['role'])
                old_name = safe(item['old'])
                new_name = safe(item['new'])
                lines.append(
                    f'• <b>{role or "Состав"}:</b>\n'
                    f'  Было: {old_name}\n'
                    f'  Стало: {new_name}'
                )
            continue

        label = labels.get(field, field)

        if field == 'time':
            old_value = safe(format_time(values['old']))
            new_value = safe(format_time(values['new']))
        elif field == 'date':
            old_value = safe(format_date(values['old']))
            new_value = safe(format_date(values['new']))
        else:
            old_value = safe(values['old'])
            new_value = safe(values['new'])

        lines.append(
            f'• <b>{label}:</b>\n'
            f'  Было: {old_value}\n'
            f'  Стало: {new_value}'
        )

    event_date = (
        safe(format_date(event['date']))
        if event.get('date')
        else 'Не указана'
    )

    event_time = (
        safe(format_time(event['time']))
        if event.get('time')
        else 'Не указано'
    )

    source_url = event.get('source_url')
    link = (
        f'\n\n<a href="{safe(source_url)}">Сайт</a>'
        if source_url
        else ''
    )

    return (
        f'🔔 <b>ИЗМЕНЕНИЕ</b>\n\n'
        f'🎭 <b>{safe(event.get("title"))}</b>\n'
        f'🏛 <b>Площадка:</b> {safe(event.get("venue"))}\n'
        f'📅 <b>Дата:</b> {event_date}\n'
        f'🕒 <b>Время:</b> {event_time}\n\n'
        + '\n\n'.join(lines)
        + link
    )
