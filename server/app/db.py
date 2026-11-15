# Движок и сессии создаются лениво: импорт модуля не должен открывать БД.
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None


def make_engine(database_url: str):
    return create_engine(database_url, future=True)


def get_engine(database_url: str | None = None):
    # Первый вызов фиксирует url (config.DATABASE_URL или явный аргумент).
    global _engine
    if _engine is None:
        _engine = make_engine(database_url or DATABASE_URL)
    return _engine


def get_sessionmaker(database_url: str | None = None):
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(database_url), autoflush=False, future=True)
    return _SessionLocal


def get_session():
    db = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()