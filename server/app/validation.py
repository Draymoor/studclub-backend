# Правила дат и интервалов.
import re
from datetime import date as Date

DATE_RE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')
CLOCK_RE = re.compile(r'^[0-9]{2}:[0-9]{2}$')


def ApiError(status: int, message: str):
    from fastapi import HTTPException
    return HTTPException(status, detail=message)


def local_date(value: str) -> Date | None:
    # Валидная дата YYYY-MM-DD, без 2027-02-29.
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return None
    try:
        return Date.fromisoformat(value)
    except ValueError:
        return None


def week_start(value) -> str | None:
    # ISO-строка или date -> ISO-строка понедельника.
    if not isinstance(value, Date):
        value = local_date(value)
    if value is None:
        return None
    return (Date.fromordinal(value.toordinal() - value.weekday())).isoformat()


def time_minutes(value) -> int | None:
    # HH:mm в минутах; '24:00' -> 1440
    if not isinstance(value, str) or not CLOCK_RE.fullmatch(value):
        return None
    hours, minutes = int(value[:2]), int(value[3:])
    if value == '24:00':
        return 1440
    if hours > 23 or minutes > 59:
        return None
    return hours * 60 + minutes


def validate_slot(value, *, need_title: bool):
    # Валидация интервала: (clean, error_message).
    if not isinstance(value, dict):
        return None, 'Укажите название мероприятия'

    title = None
    if need_title:
        raw = value.get('title')
        if not isinstance(raw, str) or not raw.strip():
            return None, 'Укажите название мероприятия'
        title = raw.strip()

    room_id = value.get('roomId')
    if not isinstance(room_id, str) or not room_id:
        return None, 'Выберите аудиторию'

    date = value.get('date')
    if local_date(date) is None:
        return None, 'Укажите дату мероприятия'

    start = value.get('startTime')
    end = value.get('endTime')
    sm = time_minutes(start)
    if sm is None:
        return None, 'Введите время от 00:00 до 23:59'
    em = time_minutes(end)
    if em is None:
        em_ok = end == '24:00'
        if not em_ok:
            return None, 'Введите время от 00:00 до 24:00'
    if em is not None:
        minutes = em - sm
        if minutes <= 0:
            return None, 'Окончание должно быть позже начала'
        if minutes < 15:
            return None, 'Минимальная длительность — 15 минут'

    clean = {
        'roomId': room_id,
        'date': date,
        'startTime': start,
        'endTime': end,
    }
    if need_title:
        clean['title'] = title
    return clean, None


def slots_overlap(left: dict, right: dict) -> bool:
    return (left['date'] == right['date'] and left['roomId'] == right['roomId']
            and left['startTime'] < right['endTime'] and right['startTime'] < left['endTime'])


EDITABLE_FIELDS = ('title', 'roomId', 'date', 'startTime', 'endTime')


def fields_changed(current: dict, original: dict) -> bool:
    return any(current.get(key) != original.get(key) for key in EDITABLE_FIELDS)