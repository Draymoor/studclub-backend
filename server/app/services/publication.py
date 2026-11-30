# Заявки организатора.
from sqlalchemy.orm import Session

from ..models import Booking, BookingEventSnapshot, Event, OrganizerEventMove, Room, User, UserPublication
from ..validation import ApiError, fields_changed, slots_overlap, validate_slot, week_start
from . import schedule, events


def incoming(db: Session, week: str) -> list[dict]:
    result = []
    for booking in db.query(Booking).filter(Booking.status == 'pending').order_by(Booking.id).all():
        if week_start(booking.date) != week:
            continue
        applicant = db.get(User, booking.user_id)
        data = schedule.booking_dict(booking)
        data['applicantName'] = applicant.name
        result.append(data)
    return result


def placement(db: Session, booking_id: str, body) -> dict:
    booking = schedule.lock_row(db, Booking, booking_id)
    if booking is None:
        raise ApiError(404, 'Заявка не найдена')
    applicant_name = db.get(User, booking.user_id).name
    if booking.status != 'pending':
        raise ApiError(409, 'Перенести можно только заявку на согласовании')

    if not isinstance(body, dict) or 'original' not in body or 'placement' not in body:
        raise ApiError(400, 'original and placement are required')
    original, error = validate_slot(body['original'], need_title=True)
    if error:
        raise ApiError(400, error)
    placement_slot, error = validate_slot(body['placement'], need_title=False)
    if error:
        raise ApiError(400, error)
    room_ids = {room.id for room in db.query(Room).all()}
    if placement_slot['roomId'] not in room_ids:
        raise ApiError(400, 'Аудитория не найдена')

    if fields_changed(schedule.booking_dict(booking), original):
        raise ApiError(409, 'Заявка изменилась. Обновите список заявок.')

    booking.date = schedule.parse_date(placement_slot['date'])
    booking.room_id = placement_slot['roomId']
    booking.start_time = placement_slot['startTime']
    booking.end_time = placement_slot['endTime']
    db.commit()
    data = schedule.booking_dict(booking)
    data['applicantName'] = applicant_name
    return data


def reject(db: Session, booking_id: str, body) -> dict:
    booking = schedule.lock_row(db, Booking, booking_id)
    if booking is None:
        raise ApiError(404, 'Заявка не найдена')
    if booking.status != 'pending':
        raise ApiError(409, 'Отклонить можно только заявку на согласовании')
    if not isinstance(body, dict) or 'original' not in body:
        raise ApiError(400, 'original is required')

    original, error = validate_slot(body['original'], need_title=True)
    if error:
        raise ApiError(400, error)
    if fields_changed(schedule.booking_dict(booking), original):
        raise ApiError(409, 'Заявка изменилась. Обновите список заявок.')

    booking.status = 'rejected'
    db.query(BookingEventSnapshot).filter(BookingEventSnapshot.booking_id == booking.id).delete()
    db.commit()
    return schedule.booking_dict(booking)


def publish(db: Session, organizer: User, body) -> dict:
    request_id, items = events._parse_batch(
        db, body, 'Укажите идентификатор заявки', 'Укажите хотя бы одну заявку')

    schedule.acquire_lock(db)
    previous = db.get(UserPublication, {'user_id': organizer.id, 'request_id': request_id})
    if previous is not None:
        if previous.body_json == body:
            return previous.result_json
        raise ApiError(409, 'Этот идентификатор уже использован для другой публикации')

    requested = {}
    for item in items:
        if item['id'] in requested:
            raise ApiError(400, 'Заявка указана несколько раз')
        requested[item['id']] = item

    date = items[0]['placement']['date']
    if any(item['placement']['date'] != date for item in items):
        raise ApiError(400, 'Выберите заявки на один день')

    users = db.query(User).order_by(User.id).all()
    replaced_ids: set[str] = set()
    selected = []
    for owner in users:
        for booking in db.query(Booking).filter(Booking.user_id == owner.id).order_by(Booking.id).all():
            item = requested.get(booking.id)
            if item is None:
                continue
            if booking.status != 'pending' or fields_changed(schedule.booking_dict(booking), item['original']):
                raise ApiError(409, 'Заявка изменилась. Обновите список заявок.')
            if item['original']['date'] != item['placement']['date']:
                raise ApiError(400, 'Публикация доступна в пределах дня заявки')

            source = None
            if booking.replaces_event_id is not None:
                source = db.query(Event).filter(
                    Event.id == booking.replaces_event_id, Event.owner_id == owner.id).first()
                snapshot = db.get(BookingEventSnapshot, booking.id)
                if source is None or snapshot is None or fields_changed(
                        schedule.event_dict(source), snapshot.event_json):
                    raise ApiError(409, 'Исходное мероприятие изменилось или было отменено')
                if source.id in replaced_ids:
                    raise ApiError(409, 'Выберите одну правку для каждого мероприятия')
                replaced_ids.add(source.id)

            selected.append((booking, item, source))

    if len(selected) != len(items):
        raise ApiError(409, 'Заявка больше не доступна для публикации')

    events_list = [schedule.event_dict(event) for event in db.query(Event).all()
                   if event.id not in replaced_ids]
    prepared = []
    for booking, item, source in selected:
        if source is not None:
            prepared.append((booking, item, source, week_start(source.date), None))
            source.date = schedule.parse_date(item['placement']['date'])
            source.room_id = item['placement']['roomId']
            source.title = booking.title
            source.start_time = item['placement']['startTime']
            source.end_time = item['placement']['endTime']
        else:
            import uuid
            event = Event(
                id=str(uuid.uuid4()), date=schedule.parse_date(item['placement']['date']),
                room_id=item['placement']['roomId'], title=booking.title,
                start_time=item['placement']['startTime'], end_time=item['placement']['endTime'],
                owner_id=owner_id_of(booking), responsible=owner_name(db, booking),
            )
            db.add(event)
            prepared.append((booking, item, None, None, event))

    occupied = list(events_list)
    for booking, item, source, source_week, event in prepared:
        target = event if event is not None else source
        data = schedule.event_dict(target)
        if any(slots_overlap(other, data) for other in occupied):
            raise ApiError(409, 'Время публикации пересекается с другим мероприятием')
        occupied.append(data)

    # FK bookings.event_id -> events: новые мероприятия должны существовать в БД
    # до обновления заявок (иначе FK violation на UPDATE bookings).
    db.flush()

    affected_weeks = {week_start(date)}
    for booking, item, source, source_week, event in prepared:
        if source is not None:
            affected_weeks.add(source_week)
            schedule.cancel_event_booking(db, source)
        target = event if event is not None else source
        booking.date = schedule.parse_date(item['placement']['date'])
        booking.room_id = item['placement']['roomId']
        booking.start_time = item['placement']['startTime']
        booking.end_time = item['placement']['endTime']
        booking.status = 'confirmed'
        booking.event_id = target.id
        db.query(BookingEventSnapshot).filter(BookingEventSnapshot.booking_id == booking.id).delete()

    result = {'publishedCount': len(selected), 'affectedWeeks': sorted(affected_weeks)}
    db.add(UserPublication(user_id=organizer.id, request_id=request_id, body_json=body, result_json=result))
    db.commit()
    return result


def owner_id_of(booking: Booking) -> str:
    return booking.user_id


def owner_name(db: Session, booking: Booking) -> str:
    return db.get(User, booking.user_id).name