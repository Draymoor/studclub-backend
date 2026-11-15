# Мероприятия организатора.
import uuid

from sqlalchemy.orm import Session

from ..models import Event, Room, User, OrganizerEventCreation, OrganizerEventMove
from ..validation import ApiError, fields_changed, slots_overlap, validate_slot, week_start
from . import schedule


def _room_ids(db: Session) -> set[str]:
    return {room.id for room in db.query(Room).all()}


def _parse_batch(db: Session, body, missing_id: str, empty_batch: str, *, need_id: bool = True):
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')
    request_id = body.get('requestId')
    if not isinstance(request_id, str) or not request_id.strip():
        raise ApiError(400, 'Укажите идентификатор запроса')
    items = body.get('items')
    if not isinstance(items, list) or not items:
        raise ApiError(400, empty_batch)

    room_ids = _room_ids(db)
    parsed = []
    for item in items:
        if not isinstance(item, dict):
            raise ApiError(400, missing_id)
        item_id = item.get('id')
        if not isinstance(item_id, str) or not item_id.strip():
            raise ApiError(400, missing_id)
        original, error = validate_slot(item.get('original'), need_title=True)
        if error:
            raise ApiError(400, error)
        placement, error = validate_slot(item.get('placement'), need_title=False)
        if error:
            raise ApiError(400, error)
        if original['roomId'] not in room_ids:
            raise ApiError(400, 'Аудитория не найдена')
        if placement['roomId'] not in room_ids:
            raise ApiError(400, 'Аудитория не найдена')
        parsed.append({'id': item_id.strip(), 'original': original, 'placement': placement})
    return request_id, parsed


def create(db: Session, organizer: User, body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')
    request_id = body.get('requestId')
    if not isinstance(request_id, str) or not request_id.strip():
        raise ApiError(400, 'Укажите идентификатор запроса')

    clean, error = validate_slot(body, need_title=True)
    if error:
        raise ApiError(400, error)
    room_ids = _room_ids(db)
    if clean['roomId'] not in room_ids:
        raise ApiError(400, 'Аудитория не найдена')

    responsible_id = body.get('responsibleId', organizer.id)
    if not isinstance(responsible_id, str) or not responsible_id.strip():
        raise ApiError(400, 'Укажите ответственного')

    schedule.acquire_lock(db)
    previous = db.get(OrganizerEventCreation, {'organizer_id': organizer.id, 'request_id': request_id})
    if previous is not None:
        if previous.body_json == body:
            return previous.result_json
        raise ApiError(409, 'Этот идентификатор уже использован для другого запроса')

    responsible = db.get(User, responsible_id)
    if responsible is None:
        raise ApiError(400, 'Ответственный не найден')
    if any(slots_overlap(schedule.event_dict(event), clean)
           for event in db.query(Event).all()):
        raise ApiError(409, 'Время пересекается с другим мероприятием в этой аудитории')

    event = Event(
        id=str(uuid.uuid4()), date=schedule.parse_date(clean['date']),
        room_id=clean['roomId'], title=clean['title'],
        start_time=clean['startTime'], end_time=clean['endTime'],
        owner_id=responsible.id, responsible=responsible.name,
    )
    db.add(event)
    db.flush()
    data = schedule.event_dict(event)
    db.add(OrganizerEventCreation(
        organizer_id=organizer.id, request_id=request_id, body_json=body, result_json=data))
    db.commit()
    return data


def edit(db: Session, event_id: str, body) -> dict:
    event = schedule.lock_row(db, Event, event_id)
    if event is None:
        raise ApiError(404, 'Мероприятие не найдено')
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')

    original, error = validate_slot(body.get('original'), need_title=True)
    if error:
        raise ApiError(400, error)
    changes, error = validate_slot(body.get('changes'), need_title=True)
    if error:
        raise ApiError(400, error)
    room_ids = _room_ids(db)
    if changes['roomId'] not in room_ids:
        raise ApiError(400, 'Аудитория не найдена')

    if fields_changed(schedule.event_dict(event), original):
        raise ApiError(409, 'Мероприятие изменилось. Обновите расписание.')
    if any(other.id != event.id and slots_overlap(schedule.event_dict(other), changes)
           for other in db.query(Event).all()):
        raise ApiError(409, 'Время пересекается с другим мероприятием в этой аудитории')

    schedule.apply_event_changes(db, event, changes)
    db.commit()
    return schedule.event_dict(event)


def move(db: Session, organizer: User, body) -> dict:
    request_id, items = _parse_batch(
        db, body, 'Укажите идентификатор мероприятия', 'Укажите хотя бы одно мероприятие')

    schedule.acquire_lock(db)
    previous = db.get(OrganizerEventMove, {'organizer_id': organizer.id, 'request_id': request_id})
    if previous is not None:
        if previous.body_json == body:
            return {'movedCount': len(items)}
        raise ApiError(409, 'Этот идентификатор уже использован для другого переноса')

    moving_ids = {item['id'] for item in items}
    if len(moving_ids) != len(items):
        raise ApiError(400, 'Мероприятие указано несколько раз')

    events = db.query(Event).all()
    occupied = [schedule.event_dict(event) for event in events if event.id not in moving_ids]
    events_by_id = {event.id: event for event in events}
    moves = []
    for item in items:
        event = events_by_id.get(item['id'])
        if event is None:
            raise ApiError(404, f'Мероприятие «{item["original"]["title"]}» не найдено')
        if fields_changed(schedule.event_dict(event), item['original']):
            raise ApiError(409, f'Мероприятие «{item["original"]["title"]}» изменилось. Обновите расписание.')
        conflict = next((other for other in occupied
                         if slots_overlap(other, item['placement'])), None)
        if conflict:
            raise ApiError(409, f'Новое время «{event.title}» пересекается с мероприятием «{conflict["title"]}»')
        occupied.append({**schedule.event_dict(event), **item['placement']})
        moves.append((event, item['placement']))

    for event, placement in moves:
        schedule.apply_event_changes(db, event, placement)
    db.add(OrganizerEventMove(
        organizer_id=organizer.id, request_id=request_id, body_json=body))
    db.commit()
    return {'movedCount': len(moves)}


def cancel(db: Session, event_id: str, body) -> dict:
    event = schedule.lock_row(db, Event, event_id)
    if event is None:
        raise ApiError(404, 'Мероприятие не найдено')
    if not isinstance(body, dict) or 'original' not in body:
        raise ApiError(400, 'original is required')
    original, error = validate_slot(body['original'], need_title=True)
    if error:
        raise ApiError(400, error)
    if fields_changed(schedule.event_dict(event), original):
        raise ApiError(409, 'Мероприятие изменилось. Обновите расписание.')

    schedule.cancel_event_booking(db, event)
    db.delete(event)
    db.commit()
    return {'id': event_id}