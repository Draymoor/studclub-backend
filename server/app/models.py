# Модели SQLAlchemy. Кастомный тип: ISO-строка YYYY-MM-DD в БД, datetime.date в Python.
from datetime import date as Date
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Date as SADate, ForeignKey, Index, JSON, String, TypeDecorator
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class ISODate(TypeDecorator):
    """DATE в PostgreSQL; на других диалектах — TEXT с ISO-строкой (тесты)."""

    impl = String
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == 'postgresql':
            return dialect.type_descriptor(SADate())
        return dialect.type_descriptor(String())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if dialect.name == 'postgresql':
            return value if isinstance(value, Date) else Date.fromisoformat(value)
        return value.isoformat() if isinstance(value, Date) else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, Date):
            return value
        return Date.fromisoformat(value)


class Room(Base):
    __tablename__ = 'rooms'

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)


class User(Base):
    __tablename__ = 'users'
    __table_args__ = (
        CheckConstraint("role IN ('user', 'organizer', 'admin')", name='users_role_check'),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    login: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    password_hash: Mapped[str] = mapped_column(String)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)


class Event(Base):
    __tablename__ = 'events'
    __table_args__ = (
        Index('ix_events_date_room', 'date', 'room_id'),
        CheckConstraint(
            "start_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' OR start_time = '24:00'",
            name='events_start_time_check'),
        CheckConstraint(
            "end_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' OR end_time = '24:00'",
            name='events_end_time_check'),
        # CHECK 'start < end' строкового сравнения достаточно: регулярки выше
        # гарантируют формат HH:mm, лексикографический порядок совпадает с хронологическим.
        CheckConstraint('start_time < end_time', name='events_time_order_check'),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[Date] = mapped_column(ISODate)
    room_id: Mapped[str] = mapped_column(ForeignKey('rooms.id', ondelete='RESTRICT'))
    title: Mapped[str] = mapped_column(String)
    start_time: Mapped[str] = mapped_column(String)
    end_time: Mapped[str] = mapped_column(String)
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    responsible: Mapped[str] = mapped_column(String)


class Booking(Base):
    __tablename__ = 'bookings'
    __table_args__ = (
        Index('ix_bookings_date_room', 'date', 'room_id'),
        Index('ix_bookings_user', 'user_id'),
        Index('ix_bookings_status', 'status'),
        CheckConstraint("status IN ('pending', 'confirmed', 'rejected', 'cancelled')",
                        name='bookings_status_check'),
        CheckConstraint(
            "start_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' OR start_time = '24:00'",
            name='bookings_start_time_check'),
        CheckConstraint(
            "end_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' OR end_time = '24:00'",
            name='bookings_end_time_check'),
        CheckConstraint('start_time < end_time', name='bookings_time_order_check'),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    event_id: Mapped[str | None] = mapped_column(
        ForeignKey('events.id', ondelete='SET NULL'), nullable=True)
    # Без FK: исходное событие может быть удалено, ссылка сохраняется для
    # staleness-проверки publish (snapshot + replacesEventId).
    replaces_event_id: Mapped[str | None] = mapped_column(String, nullable=True)
    date: Mapped[Date] = mapped_column(ISODate)
    room_id: Mapped[str] = mapped_column(ForeignKey('rooms.id', ondelete='RESTRICT'))
    title: Mapped[str] = mapped_column(String)
    start_time: Mapped[str] = mapped_column(String)
    end_time: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)


class UserSubmission(Base):
    __tablename__ = 'user_submissions'

    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    body_json: Mapped[dict] = mapped_column(JSON)
    result_json: Mapped[dict] = mapped_column(JSON)


class UserPublication(Base):
    __tablename__ = 'user_publications'

    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    body_json: Mapped[dict] = mapped_column(JSON)
    result_json: Mapped[dict] = mapped_column(JSON)


class OrganizerEventCreation(Base):
    __tablename__ = 'organizer_event_creations'

    organizer_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    body_json: Mapped[dict] = mapped_column(JSON)
    result_json: Mapped[dict] = mapped_column(JSON)


class OrganizerEventMove(Base):
    __tablename__ = 'organizer_event_moves'

    organizer_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    body_json: Mapped[dict] = mapped_column(JSON)


class Session(Base):
    __tablename__ = 'sessions'
    __table_args__ = (
        Index('ix_sessions_user', 'user_id'),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    created_at: Mapped[datetime] = mapped_column(postgresql.TIMESTAMP(timezone=True))


class BookingEventSnapshot(Base):
    __tablename__ = 'booking_event_snapshots'

    booking_id: Mapped[str] = mapped_column(ForeignKey('bookings.id', ondelete='CASCADE'), primary_key=True)
    event_json: Mapped[dict] = mapped_column(JSON)