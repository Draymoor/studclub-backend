# Админ-CRUD аудиторий и пользователей.
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Booking, Event, Room, Session as SessionRow, User
from ..validation import ApiError

LAST_ADMIN_MESSAGE = 'Нельзя удалить последнего активного администратора'


def rooms_list(db: Session) -> list[dict]:
    return [{'id': room.id, 'name': room.name} for room in db.query(Room).order_by(Room.id).all()]


def room_create(db: Session, body) -> dict:
    name = body.get('name') if isinstance(body, dict) else None
    if not isinstance(name, str) or not name.strip():
        raise ApiError(400, 'Укажите название аудитории')
    room = Room(id=str(uuid.uuid4()), name=name.strip())
    db.add(room)
    db.commit()
    return {'id': room.id, 'name': room.name}


def room_update(db: Session, room_id: str, body) -> dict:
    room = db.get(Room, room_id)
    if room is None:
        raise ApiError(404, 'Аудитория не найдена')
    name = body.get('name') if isinstance(body, dict) else None
    if not isinstance(name, str) or not name.strip():
        raise ApiError(400, 'Укажите название аудитории')
    room.name = name.strip()
    db.commit()
    return {'id': room.id, 'name': room.name}


def room_delete(db: Session, room_id: str) -> None:
    room = db.get(Room, room_id)
    if room is None:
        raise ApiError(404, 'Аудитория не найдена')
    if db.query(Event).filter(Event.room_id == room_id).count() or \
            db.query(Booking).filter(Booking.room_id == room_id).count():
        raise ApiError(409, 'Аудитория используется')
    db.delete(room)
    db.commit()


def _public(user: User) -> dict:
    return {'id': user.id, 'login': user.login, 'name': user.name, 'role': user.role,
            'blocked': user.blocked}


def users_list(db: Session) -> list[dict]:
    return [_public(user) for user in db.query(User).order_by(User.id).all()]


def hash_password(password: str) -> str:
    import bcrypt
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def user_create(db: Session, body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')
    for field in ('login', 'name', 'role', 'password'):
        value = body.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ApiError(400, f'Укажите {field}')
    if body['role'] not in ('admin', 'user', 'organizer'):
        raise ApiError(400, 'Неизвестная роль')
    if db.query(User).filter(User.login == body['login'].strip()).first():
        raise ApiError(409, 'Логин уже занят')
    user = User(id=str(uuid.uuid4()), login=body['login'].strip(), name=body['name'].strip(),
                role=body['role'], password_hash=hash_password(body['password']), blocked=False)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'Логин уже занят')
    return _public(user)


def user_update(db: Session, user_id: str, body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, 'Body must be an object')
    db.get(User, user_id, with_for_update=True)
    user = db.query(User).filter(User.id == user_id).populate_existing().one_or_none()
    if user is None:
        raise ApiError(404, 'Пользователь не найден')
    # Сначала проверка типов: blocked - только логическое значение.
    if 'blocked' in body and not isinstance(body['blocked'], bool):
        raise ApiError(400, 'blocked должен быть логическим значением')
    # Последний активный админ не блокируется; роль меняется только при другом активном админе.
    blocking = body.get('blocked') is True
    demoting = 'role' in body and body['role'] != user.role
    if user.role == 'admin' and not user.blocked:
        active_admins = db.query(User).filter(User.role == 'admin', User.blocked.is_(False)).count()
        if blocking and active_admins <= 1:
            raise ApiError(409, LAST_ADMIN_MESSAGE)
        if demoting and active_admins < 2:
            raise ApiError(409, LAST_ADMIN_MESSAGE)
    if 'role' in body:
        if body['role'] not in ('admin', 'user', 'organizer'):
            raise ApiError(400, 'Неизвестная роль')
        user.role = body['role']
    if 'blocked' in body:
        user.blocked = body['blocked']
        if user.blocked:
            # Блокировка отзывает все активные сессии пользователя.
            db.query(SessionRow).filter(SessionRow.user_id == user.id).delete(
                synchronize_session=False)
    db.commit()
    return _public(user)


def user_delete(db: Session, user_id: str) -> None:
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise ApiError(404, 'Пользователь не найден')
    if user.role == 'admin' and not user.blocked:
        active_admins = db.query(User).filter(User.role == 'admin', User.blocked.is_(False)).count()
        if active_admins <= 1:
            raise ApiError(409, LAST_ADMIN_MESSAGE)
    if db.query(Booking).filter(Booking.user_id == user_id).count() or \
            db.query(Event).filter(Event.owner_id == user_id).count():
        raise ApiError(409, 'У пользователя есть мероприятия или заявки')
    db.delete(user)
    db.commit()