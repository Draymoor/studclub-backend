# Сессии в БД.
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..config import (LOGIN_LOGIN_MAX_LEN, LOGIN_MAX_ATTEMPTS,
                      LOGIN_PASSWORD_MAX_BYTES, LOGIN_RATE_WINDOW_SECONDS,
                      SESSION_TTL_MINUTES)
from ..models import Session as SessionRow, User
from ..validation import ApiError

SESSION_COOKIE = 'schedule_session'

# Счётчик неудачных попыток входа на IP: окно + максимум, иначе 429.
_login_attempts: dict[str, list[float]] = defaultdict(list)
_login_lock = threading.Lock()


def check_login_rate(ip: str) -> None:
    now = time.monotonic()
    with _login_lock:
        attempts = [t for t in _login_attempts[ip] if now - t < LOGIN_RATE_WINDOW_SECONDS]
        if len(attempts) >= LOGIN_MAX_ATTEMPTS:
            _login_attempts[ip] = attempts
            raise ApiError(429, 'Слишком много попыток входа, повторите позже')
        _login_attempts[ip] = attempts


def record_failed_login(ip: str) -> None:
    with _login_lock:
        _login_attempts[ip].append(time.monotonic())


def clear_failed_logins(ip: str) -> None:
    with _login_lock:
        _login_attempts.pop(ip, None)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _expiry(cutoff: datetime) -> datetime:
    return cutoff - timedelta(minutes=SESSION_TTL_MINUTES)


def purge_expired(db: Session) -> None:
    # Очистка просроченных сессий: вызывается на входе и выходе.
    db.query(SessionRow).filter(SessionRow.created_at < _expiry(_now())).delete(
        synchronize_session=False)


def current_user(request, db) -> User | None:
    session_id = request.cookies.get(SESSION_COOKIE)
    if not session_id:
        return None
    row = db.get(SessionRow, session_id)
    if row is None:
        return None
    if row.created_at < _expiry(_now()):
        db.query(SessionRow).filter(SessionRow.id == session_id).delete(
            synchronize_session=False)
        db.commit()
        return None
    user = db.get(User, row.user_id)
    if user is None or user.blocked:
        return None
    return user


def login(db: Session, user: User) -> str:
    session_id = str(uuid.uuid4())
    purge_expired(db)
    db.query(SessionRow).filter(SessionRow.user_id == user.id).delete(
        synchronize_session=False)
    db.add(SessionRow(id=session_id, user_id=user.id, created_at=_now()))
    db.commit()
    return session_id


def logout(db: Session, session_id: str | None) -> None:
    purge_expired(db)
    if session_id:
        db.query(SessionRow).filter(SessionRow.id == session_id).delete(
            synchronize_session=False)
        db.commit()


def check_login_schema(body) -> None:
    # Пустые/отсутствующие поля логина или пароля — 400;
    # логин не длиннее LOGIN_LOGIN_MAX_LEN, пароль не длиннее bcrypt-лимита (72 байта).
    if body is None:
        raise ApiError(400, 'Body must be an object')
    for field in ('login', 'password'):
        value = body.get(field)
        if not isinstance(value, str) or value == '':
            raise ApiError(400, f'body/{field} must be defined')
    if len(body['login']) > LOGIN_LOGIN_MAX_LEN:
        raise ApiError(400, 'body/login слишком длинный')
    if len(body['password'].encode()) > LOGIN_PASSWORD_MAX_BYTES:
        raise ApiError(400, 'body/password слишком длинный')