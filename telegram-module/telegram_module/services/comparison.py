import hashlib
import json

from datetime import date, time, datetime


TRACKED_FIELDS = (
    'title',
    'date',
    'time',
    'venue',
    'event_type',
    'cast',
    'conductor',
    'source_url',
    'ticket_url',
)


def normalize_value(value):
    if isinstance(value, (date, time, datetime)):
        return value.isoformat()

    if isinstance(value, str):
        return ' '.join(value.split())

    if isinstance(value, list):
        normalized = [normalize_value(item) for item in value]
        return sorted(
            normalized,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=False,
                sort_keys=True,
            ),
        )

    if isinstance(value, dict):
        return {
            key: normalize_value(item)
            for key, item in sorted(value.items())
        }
    return value


def get_comparable_data(event: dict) -> dict:
    return {
        field: normalize_value(event.get(field))
        for field in TRACKED_FIELDS
    }


def calculate_hash(event: dict) -> str:
    content = json.dumps(
        get_comparable_data(event),
        ensure_ascii=False,
        sort_keys=True,
    )

    return hashlib.sha256(
        content.encode('utf-8')
    ).hexdigest()


def split_cast_entry(entry):
    if ' — ' in entry:
        role, actor = entry.split(' — ', 1)
        return role.strip(), actor.strip()
    return entry.strip(), entry.strip()


def compare_cast(old_cast, new_cast):
    old_by_role = {
        role: actor
        for role, actor in map(
            split_cast_entry,
            old_cast or [],
        )
    }

    new_by_role = {
        role: actor
        for role, actor in map(
            split_cast_entry,
            new_cast or [],
        )
    }

    changes = []
    for role in dict.fromkeys(
        list(old_by_role) + list(new_by_role)
    ):
        old_actor = old_by_role.get(role)
        new_actor = new_by_role.get(role)
        if old_actor != new_actor:
            changes.append({
                'role': role,
                'old': old_actor or 'Не указан',
                'new': new_actor or 'Не указан',
            })
    return changes


def compare_events(old_event, new_event: dict) -> dict:
    changes = {}
    for field in TRACKED_FIELDS:
        old_value = normalize_value(getattr(old_event, field))
        new_value = normalize_value(new_event.get(field))

        if field == 'cast':
            cast_changes = compare_cast(
                getattr(old_event, field),
                new_event.get(field),
            )
            if cast_changes:
                changes[field] = {
                    'old': old_value,
                    'new': new_value,
                    'details': cast_changes,
                }
        elif old_value != new_value:
            changes[field] = {
                'old': old_value,
                'new': new_value,
            }
    return changes
