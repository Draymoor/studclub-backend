# Заявки пользователя.
import uuid

from sqlalchemy.orm import Session

from ..models import Booking, BookingEventSnapshot, Event, Room, User, UserSubmission
from ..validation import ApiError, slots_overlap, validate_slot
from . import schedule


def submit(db: Session, user: User, body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')
    request_id = body.get('requestId')
    if not isinstance(request_id, str) or not request_id.strip():
        raise ApiError(400, 'Укажите идентификатор запроса')

    schedule.acquire_lock(db)
    previous = db.get(UserSubmission, {'user_id': user.id, 'request_id': request_id})
    if previous is not None:
        if previous.body_json == body:
            return previous.result_json
        raise ApiError(409, 'Этот идентификатор уже использован для другой заявки')

    title = body.get('title')
    if not isinstance(title, str) or not title.strip():
        raise ApiError(400, 'Укажите название мероприятия')
    slots = body.get('slots')
    if not isinstance(slots, list) or not slots:
        raise ApiError(400, 'Укажите хотя бы один интервал')

    replaces_event_id = body.get('replacesEventId')
    replaced_event = None
    if 'replacesEventId' in body and not isinstance(replaces_event_id, str):
        raise ApiError(400, 'Укажите идентификатор исходного мероприятия')
    if replaces_event_id is not None:
        if not replaces_event_id.strip():
            raise ApiError(400, 'Укажите идентификатор исходного мероприятия')
        if len(slots) != 1:
            raise ApiError(400, 'Для изменения мероприятия укажите один интервал')
        replaced_event = db.query(Event).filter(
            Event.id == replaces_event_id, Event.owner_id == user.id).first()
        if replaced_event is None:
            raise ApiError(404, 'Мероприятие не найдено')

    room_ids = {room.id for room in db.query(Room).all()}
    events = [schedule.event_dict(event)
              for event in db.query(Event).filter(Event.id != replaces_event_id).all()]

    bookings: list[dict] = []
    conflicts: list[dict] = []
    for slot in slots:
        if not isinstance(slot, dict):
            raise ApiError(400, 'Некорректный интервал')
        clean, error = validate_slot({**slot, 'title': title}, need_title=True)
        if error:
            raise ApiError(400, error)
        if clean['roomId'] not in room_ids:
            raise ApiError(400, 'Аудитория не найдена')

        booking = Booking(
            id=str(uuid.uuid4()), user_id=user.id, status='pending',
            date=clean['date'], room_id=clean['roomId'], title=clean['title'],
            start_time=clean['startTime'], end_time=clean['endTime'],
            replaces_event_id=replaced_event.id if replaced_event is not None else None,
        )
        db.add(booking)
        db.flush()
        if replaced_event is not None:
            db.add(BookingEventSnapshot(
                booking_id=booking.id, event_json=schedule.event_dict(replaced_event)))

        data = schedule.booking_dict(booking)
        bookings.append(data)
        overlapping = [event for event in events if slots_overlap(event, data)]
        if overlapping:
            conflicts.append({'bookingId': booking.id, 'events': overlapping})

    result = {'bookings': bookings, 'conflicts': conflicts}
    db.add(UserSubmission(user_id=user.id, request_id=request_id, body_json=body, result_json=result))
    db.commit()
    return result


def edit(db: Session, user: User, booking_id: str, body) -> dict:
    booking = schedule.lock_row(db, Booking, booking_id)
    if booking is None or booking.user_id != user.id:
        raise ApiError(404, 'Заявка не найдена')
    if booking.status != 'pending':
        raise ApiError(409, 'Изменить можно только заявку на согласовании')

    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')
    clean, error = validate_slot(body, need_title=True)
    if error:
        raise ApiError(400, error)
    room_ids = {room.id for room in db.query(Room).all()}
    if clean['roomId'] not in room_ids:
        raise ApiError(400, 'Аудитория не найдена')

    booking.date = schedule.parse_date(clean['date'])
    booking.room_id = clean['roomId']
    booking.title = clean['title']
    booking.start_time = clean['startTime']
    booking.end_time = clean['endTime']
    db.commit()
    return schedule.booking_dict(booking)


def withdraw(db: Session, user: User, booking_id: str, body) -> dict:
    booking = schedule.lock_row(db, Booking, booking_id)
    if booking is None or booking.user_id != user.id:
        raise ApiError(404, 'Заявка не найдена')
    if booking.status != 'pending':
        raise ApiError(409, 'Отозвать можно только заявку на согласовании')
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')

    current = schedule.booking_dict(booking)
    original = body.get('original')
    if _fields_changed(current, original if isinstance(original, dict) else {}):
        raise ApiError(409, 'Заявка изменилась. Обновите список заявок.')

    booking.status = 'cancelled'
    db.query(BookingEventSnapshot).filter(BookingEventSnapshot.booking_id == booking.id).delete()
    db.commit()
    return schedule.booking_dict(booking)


def _fields_changed(current: dict, original: dict) -> bool:
    from ..validation import fields_changed
    return fields_changed(current, original)