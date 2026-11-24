# Словари событий и заявок, общие операции над ними.
import zlib

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..models import Booking, Event, User


def parse_date(value):
    # ISO-строка -> date; уже date остаётся date.
    from datetime import date as Date
    return value if isinstance(value, Date) else Date.fromisoformat(value)


def iso_date(value) -> str:
    # date или ISO-строка -> ISO-строка (значение до commit остаётся строкой).
    return value.isoformat() if hasattr(value, 'isoformat') else value


def event_dict(event: Event) -> dict:
    return {
        'id': event.id,
        'date': iso_date(event.date),
        'roomId': event.room_id,
        'title': event.title,
        'startTime': event.start_time,
        'endTime': event.end_time,
        'ownerId': event.owner_id,
        'responsible': event.responsible,
    }


def booking_dict(booking: Booking) -> dict:
    data = {
        'id': booking.id,
        'date': iso_date(booking.date),
        'roomId': booking.room_id,
        'title': booking.title,
        'startTime': booking.start_time,
        'endTime': booking.end_time,
        'status': booking.status,
    }
    if booking.event_id is not None:
        data['eventId'] = booking.event_id
    if booking.replaces_event_id is not None:
        data['replacesEventId'] = booking.replaces_event_id
    # Контракт: поля eventId/replacesEventId присутствуют только при непустом значении.
    return {key: value for key, value in data.items() if value is not None}


def lock_row(db: Session, model, row_id: str):
    # Блокировка строки: subsequent read sees the committed state.
    return db.query(model).filter(model.id == row_id).with_for_update(
    ).populate_existing().one_or_none()


# Advisory-локи сериализуют конкурентные операции расписания на одну транзакцию.
_LOCK_KEY = zlib.crc32(b'schedule')


def acquire_lock(db: Session) -> None:
    db.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': _LOCK_KEY})


def find_booking(db: Session, booking_id: str):
    booking = db.get(Booking, booking_id)
    if booking is None:
        return None
    applicant = db.get(User, booking.user_id)
    return booking, applicant.name


def find_event_booking(db: Session, event: Event):
    if event.owner_id is None:
        return None
    return db.query(Booking).filter(
        Booking.event_id == event.id, Booking.status == 'confirmed').first()


def apply_event_changes(db: Session, event: Event, changes: dict) -> None:
    booking = find_event_booking(db, event)
    if booking is not None:
        booking.date = parse_date(changes.get('date', booking.date))
        booking.room_id = changes.get('roomId', booking.room_id)
        booking.title = changes.get('title', booking.title)
        booking.start_time = changes.get('startTime', booking.start_time)
        booking.end_time = changes.get('endTime', booking.end_time)
    event.date = parse_date(changes.get('date', event.date))
    event.room_id = changes.get('roomId', event.room_id)
    event.title = changes.get('title', event.title)
    event.start_time = changes.get('startTime', event.start_time)
    event.end_time = changes.get('endTime', event.end_time)


def cancel_event_booking(db: Session, event: Event) -> None:
    booking = find_event_booking(db, event)
    if booking is None:
        return
    booking.status = 'cancelled'
    booking.event_id = None


def pending_count(db: Session) -> int:
    return db.query(Booking).filter(Booking.status == 'pending').count()
