# HTTP-роуты.
from typing import Any
from urllib.parse import parse_qsl

import bcrypt
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import schemas
from ..db import get_session
from ..models import Event
from ..config import COOKIE_SECURE
from ..models import Booking, Room, User
from ..services import admin, bookings, events, publication, sessions
from ..services.schedule import booking_dict, event_dict, pending_count
from ..services.sessions import SESSION_COOKIE, logout
from ..validation import ApiError, local_date

def _out(model, status_code=200):
    # Ответы сериализуются без null-ключей: контракт API.
    if isinstance(model, list):
        return JSONResponse(
            [item.model_dump(exclude_none=True) for item in model], status_code=status_code)
    if isinstance(model, dict):
        return JSONResponse(model, status_code=status_code)
    return JSONResponse(model.model_dump(exclude_none=True), status_code=status_code)


router = APIRouter(
    responses={
        400: {'model': schemas.ErrorOut, 'description': 'Некорректный запрос'},
        401: {'model': schemas.ErrorOut, 'description': 'Не авторизован'},
        403: {'model': schemas.ErrorOut, 'description': 'Недостаточно прав'},
        404: {'model': schemas.ErrorOut, 'description': 'Не найдено'},
        409: {'model': schemas.ErrorOut, 'description': 'Конфликт состояния'},
    },
)


def _query(request: Request) -> list[tuple[str, str]]:
    return parse_qsl(request.url.query, keep_blank_values=True)


def _check_week_query(request: Request, required: bool):
    # Ровно один параметр weekStart: валидный понедельник либо 400.
    pairs = _query(request)
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ApiError(400, 'Unexpected query property weekStart')
    params = dict(pairs)
    if params and set(params) != {'weekStart'}:
        raise ApiError(400, 'Unexpected query property')
    value = params.get('weekStart')
    if value is None:
        if required:
            raise ApiError(400, 'weekStart is required')
        return None
    date = local_date(value)
    if date is None or date.weekday() != 0:
        raise ApiError(400, 'Укажите дату понедельника в формате YYYY-MM-DD')
    return value


def _body(request: Request, model):
    # Тело уже разобрано миддварью; сервисы получают dict, модель описывает форму.
    raw = getattr(request.state, 'json_body', None)
    if raw is None:
        return None
    try:
        model.model_validate(raw)  # некорректная форма отклоняется до сервиса
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        raise ApiError(400, first.get('msg', 'Некорректные данные запроса')) from exc
    return raw


def _slot(slot):
    # Slot -> dict без None-полей: форматы проверяют сервисы.
    if slot is None:
        return None
    return {key: value for key, value in slot.items() if value is not None}


def _original_changes(body, name):
    # Снимок события: original обязателен; changes - опционален (None -> ключ отсутствует).
    # Ключ 'original' присутствует всегда, чтобы сервис отдал 'original is required'.
    if body is None:
        return None
    result = {'original': _slot(body.get('original'))}
    extra = body.get(name)
    if extra is not None:
        result[name] = _slot(extra)
    return result


def _original_slot(body):
    # Снимок заявки: original обязателен (None -> ключ отсутствует -> 400 сервиса).
    if body is None:
        return None
    return _slot(body.get('original'))


def verify_api_version(request: Request) -> None:
    version = request.headers.get('x-api-version')
    if version is not None and version != '1.0':
        raise ApiError(400, 'Несовпадение версий API')


def _require_user(request: Request, db: Session) -> User:
    user = sessions.current_user(request, db)
    if not user:
        raise ApiError(401, 'Для доступа нужно войти')
    return user


def _require_organizer(request: Request, db: Session) -> User:
    user = sessions.current_user(request, db)
    if not user:
        raise ApiError(401, 'Для доступа нужно войти')
    if user.role != 'organizer':
        raise ApiError(403, 'Действие доступно только организатору')
    return user


def _require_admin(request: Request, db: Session) -> User:
    user = sessions.current_user(request, db)
    if not user:
        raise ApiError(401, 'Для доступа нужно войти')
    if user.role != 'admin':
        raise ApiError(403, 'Действие доступно только администратору')
    return user


def _session_response(user) -> schemas.SessionOut:
    return schemas.SessionOut(user=None if user is None else schemas.SessionUserOut(
        id=user.id, login=user.login, name=user.name, role=user.role))


@router.get('/api/session', response_model=schemas.SessionOut,
            dependencies=[Depends(verify_api_version)])
def get_session_route(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    return _out(_session_response(sessions.current_user(request, db)))


@router.post('/api/login', response_model=schemas.SessionOut,
             dependencies=[Depends(verify_api_version)])
def login_route(request: Request, response: Response,
                db: Session = Depends(get_session)) -> JSONResponse:
    body = _body(request, schemas.LoginIn)
    sessions.check_login_schema(body)
    client_ip = request.client.host if request.client else 'unknown'
    sessions.check_login_rate(client_ip)
    user = db.query(User).filter(User.login == body.get('login')).first()
    if user is None or user.blocked or not bcrypt.checkpw(
            (body.get('password') or '').encode(), user.password_hash.encode()):
        sessions.record_failed_login(client_ip)
        return JSONResponse({'message': 'Неверный логин или пароль'}, status_code=401)
    sessions.clear_failed_logins(client_ip)
    session_id = sessions.login(db, user)
    response = JSONResponse(_session_response(user).model_dump())
    response.set_cookie(SESSION_COOKIE, session_id, httponly=True, samesite='lax',
                        path='/', secure=COOKIE_SECURE)
    return response


@router.post('/api/logout', response_model=schemas.SessionOut,
             dependencies=[Depends(verify_api_version)])
def logout_route(request: Request, response: Response,
                 db: Session = Depends(get_session)) -> JSONResponse:
    logout(db, request.cookies.get(SESSION_COOKIE))
    response = JSONResponse(schemas.SessionOut(user=None).model_dump())
    response.set_cookie(SESSION_COOKIE, '', httponly=True, samesite='lax', path='/',
                        secure=COOKIE_SECURE)
    return response


@router.get('/api/schedule', response_model=schemas.ScheduleOut,
            dependencies=[Depends(verify_api_version)])
def schedule_route(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    week = _check_week_query(request, required=True)
    rooms = [{'id': room.id, 'name': room.name} for room in db.query(Room).order_by(Room.id).all()]
    events_list = [event_dict(event) for event in db.query(Event).order_by(Event.id).all()]
    return {'rooms': rooms, 'events': [event for event in events_list
                                       if _week_start(event['date']) == week]}


def _week_start(value) -> str:
    # value: ISO-строка из event_dict или date из ORM-атрибута.
    from datetime import date as Date
    if not isinstance(value, Date):
        value = local_date(value)
    return value.fromordinal(value.toordinal() - value.weekday()).isoformat()


# Контракт /api/me/bookings не меняется (решение пользователя): формы разные —
# список без weekStart: {bookings, rooms}; список с weekStart: список заявок.
@router.get('/api/me/bookings', response_model=schemas.UserBookingsOut,
            dependencies=[Depends(verify_api_version)])
def me_bookings_list(request: Request, week_start: str | None = None,
                     db: Session = Depends(get_session)) -> JSONResponse:
    user = _require_user(request, db)
    week = _check_week_query(request, required=False)
    bookings_list = db.query(Booking)\
        .filter(Booking.user_id == user.id)\
        .order_by(Booking.date, Booking.id).all()
    if week is None:
        rooms = [{'id': room.id, 'name': room.name} for room in db.query(Room).order_by(Room.id).all()]
        return JSONResponse({'bookings': [booking_dict(booking) for booking in bookings_list],
                             'rooms': rooms})
    return JSONResponse([booking_dict(booking) for booking in bookings_list
                         if _week_start(booking.date) == week])


@router.post('/api/me/bookings', status_code=201,
             response_model=schemas.BookingSubmitOut,
             dependencies=[Depends(verify_api_version)])
def me_bookings_submit(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    user = _require_user(request, db)
    body = _body(request, schemas.BookingSubmitIn)
    return _out(bookings.submit(db, user, body), status_code=201)


@router.get('/api/me/bookings/{booking_id}',
            response_model=schemas.BookingDetailOut,
            dependencies=[Depends(verify_api_version)])
def me_booking_detail(request: Request, booking_id: str,
                      db: Session = Depends(get_session)) -> JSONResponse:
    user = sessions.current_user(request, db)
    if not user:
        raise ApiError(401, 'Для доступа к заявке нужно войти')
    booking = db.get(Booking, booking_id)
    if booking is None or booking.user_id != user.id:
        raise ApiError(404, 'Заявка не найдена')
    rooms = [{'id': room.id, 'name': room.name} for room in db.query(Room).order_by(Room.id).all()]
    # Контракт: eventId/replacesEventId присутствуют только при непустом значении.
    # Pydantic сериализует вложенные модели через Rust, минуя Python model_dump,
    # поэтому сериализуем через JSON с exclude_none=True и парсим обратно.
    import json
    detail = schemas.BookingDetailOut(
        booking=schemas.BookingOut.model_validate(booking_dict(booking)),
        rooms=[schemas.RoomOut.model_validate(r) for r in rooms])
    return JSONResponse(json.loads(detail.model_dump_json(exclude_none=True)))


@router.patch('/api/me/bookings/{booking_id}', response_model=schemas.BookingOut,
              dependencies=[Depends(verify_api_version)])
def me_booking_edit(request: Request, booking_id: str, db: Session = Depends(get_session)) -> JSONResponse:
    user = sessions.current_user(request, db)
    if not user:
        raise ApiError(401, 'Для доступа к заявке нужно войти')
    body = _body(request, schemas.BookingEditIn)
    return _out(bookings.edit(db, user, booking_id, body))


@router.post('/api/me/bookings/{booking_id}/withdraw',
             response_model=schemas.BookingOut,
             dependencies=[Depends(verify_api_version)])
def me_booking_withdraw(request: Request, booking_id: str,
                        db: Session = Depends(get_session)) -> JSONResponse:
    user = sessions.current_user(request, db)
    if not user:
        raise ApiError(401, 'Для доступа к заявке нужно войти')
    body = _body(request, schemas.WithdrawIn)
    return _out(bookings.withdraw(
        db, user, booking_id, {'original': _slot(body.get('original'))} if body else None))


@router.post('/api/organizer/events', status_code=201, response_model=schemas.EventOut,
             dependencies=[Depends(verify_api_version)])
def organizer_event_create(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    body = _body(request, schemas.EventCreateIn)
    return _out(schemas.EventOut.model_validate(
        events.create(db, sessions.current_user(request, db), body)), status_code=201)


@router.post('/api/organizer/events/move', response_model=schemas.BatchOut,
             dependencies=[Depends(verify_api_version)])
def organizer_event_move(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    organizer = _require_organizer(request, db)
    body = _body(request, schemas.EventMoveIn)
    return _out(schemas.BatchOut.model_validate(events.move(db, organizer, body)))


@router.get('/api/events/{event_id}', response_model=schemas.EventOut,
            dependencies=[Depends(verify_api_version)])
def event_detail(event_id: str, db: Session = Depends(get_session)) -> JSONResponse:
    event = db.get(Event, event_id)
    if event is None:
        raise ApiError(404, 'Мероприятие не найдено')
    return _out(schemas.EventOut.model_validate(event_dict(event)))


@router.patch('/api/organizer/events/{event_id}', response_model=schemas.EventOut,
              dependencies=[Depends(verify_api_version)])
def organizer_event_edit(request: Request, event_id: str,
                         db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    body = _body(request, schemas.EventMoveIn)
    return _out(schemas.EventOut.model_validate(
        events.edit(db, event_id, body)))


@router.post('/api/organizer/events/{event_id}/cancel', response_model=schemas.IdOut,
             dependencies=[Depends(verify_api_version)])
def organizer_event_cancel(request: Request, event_id: str,
                           db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    body = _body(request, schemas.EventMoveIn)
    return _out(schemas.IdOut.model_validate(
        events.cancel(db, event_id, body)))


@router.get('/api/organizer/bookings', response_model=list[schemas.IncomingOut],
            dependencies=[Depends(verify_api_version)])
def organizer_bookings_list(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    week = _check_week_query(request, required=True)
    return _out([schemas.IncomingOut.model_validate(item)
                 for item in publication.incoming(db, week)])


@router.get('/api/organizer/bookings/count', response_model=schemas.CountOut,
            dependencies=[Depends(verify_api_version)])
def organizer_bookings_count(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    return _out(schemas.CountOut.model_validate({'count': pending_count(db)}))


@router.post('/api/organizer/bookings/publish', response_model=schemas.PublishOut,
             dependencies=[Depends(verify_api_version)])
def organizer_bookings_publish(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    organizer = _require_organizer(request, db)
    body = _body(request, schemas.BatchIn)
    return _out(schemas.PublishOut.model_validate(
        publication.publish(db, organizer, body)))


@router.patch('/api/organizer/bookings/{booking_id}/placement', response_model=schemas.IncomingOut,
              dependencies=[Depends(verify_api_version)])
def organizer_booking_placement(request: Request, booking_id: str,
                                db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    body = _body(request, schemas.PlacementIn)
    payload = None
    if body is not None:
        payload = {}
        if body.get('original') is not None:
            payload['original'] = _slot(body['original'])
        if body.get('placement') is not None:
            payload['placement'] = _slot(body['placement'])
    return _out(schemas.IncomingOut.model_validate(
        publication.placement(db, booking_id, payload)))


@router.post('/api/organizer/bookings/{booking_id}/reject', response_model=schemas.BookingOut,
             dependencies=[Depends(verify_api_version)])
def organizer_booking_reject(request: Request, booking_id: str,
                             db: Session = Depends(get_session)) -> JSONResponse:
    _require_organizer(request, db)
    body = _body(request, schemas.RejectIn)
    original = _slot(body.get('original')) if body else None
    return _out(schemas.BookingOut.model_validate(
        publication.reject(
            db, booking_id, {'original': original} if original is not None else None)))


@router.get('/api/rooms', response_model=list[schemas.RoomOut],
            dependencies=[Depends(verify_api_version)])
def rooms_list(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_admin(request, db)
    return _out([schemas.RoomOut.model_validate(room) for room in admin.rooms_list(db)])


@router.post('/api/rooms', status_code=201, response_model=schemas.RoomOut,
             dependencies=[Depends(verify_api_version)])
def room_create(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_admin(request, db)
    return _out(schemas.RoomOut.model_validate(
        admin.room_create(db, _body(request, schemas.RoomIn))), status_code=201)


@router.patch('/api/rooms/{room_id}', response_model=schemas.RoomOut,
              dependencies=[Depends(verify_api_version)])
def room_update(request: Request, room_id: str, db: Session = Depends(get_session)) -> JSONResponse:
    _require_admin(request, db)
    return _out(schemas.RoomOut.model_validate(
        admin.room_update(db, room_id, _body(request, schemas.RoomIn))))


@router.delete('/api/rooms/{room_id}', status_code=204,
               dependencies=[Depends(verify_api_version)])
def room_delete(request: Request, room_id: str, db: Session = Depends(get_session)) -> Response:
    _require_admin(request, db)
    admin.room_delete(db, room_id)
    return Response(status_code=204)


@router.get('/api/users', response_model=list[schemas.UserOut],
            dependencies=[Depends(verify_api_version)])
def users_list(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_admin(request, db)
    return _out([schemas.UserOut.model_validate(user) for user in admin.users_list(db)])


@router.post('/api/users', response_model=schemas.UserOut, status_code=201,
             dependencies=[Depends(verify_api_version)])
def user_create(request: Request, db: Session = Depends(get_session)) -> JSONResponse:
    _require_admin(request, db)
    return _out(schemas.UserOut.model_validate(
        admin.user_create(db, _body(request, schemas.UserIn))), status_code=201)


@router.patch('/api/users/{user_id}', response_model=schemas.UserOut,
              dependencies=[Depends(verify_api_version)])
def user_update(request: Request, user_id: str, db: Session = Depends(get_session)) -> JSONResponse:
    _require_admin(request, db)
    return _out(schemas.UserOut.model_validate(
        admin.user_update(db, user_id, _body(request, schemas.UserPatchIn))))


@router.delete('/api/users/{user_id}', status_code=204,
               dependencies=[Depends(verify_api_version)])
def user_delete(request: Request, user_id: str, db: Session = Depends(get_session)) -> Response:
    _require_admin(request, db)
    admin.user_delete(db, user_id)
    return Response(status_code=204)


@router.get('/api/health', response_model=schemas.HealthOut,
            dependencies=[Depends(verify_api_version)])
def health(db: Session = Depends(get_session)) -> JSONResponse:
    try:
        db.execute(text('SELECT 1'))
    except Exception:
        raise ApiError(503, 'База данных недоступна')
    return _out({'status': 'ok', 'database': 'connected'})