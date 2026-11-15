"""Типы дат, ограничения, индексы, FK-поведение.

Время остаётся TEXT: PostgreSQL INTERVAL не поддерживает 24:00, поэтому
интервал выражен CHECK-регуляркой (HH:mm, конец 24:00, start < end) и
представлением (start, end) как интервал в Pydantic-схемах (этап P1-3).

Revision ID: 0002
Revises: initial
Create Date: 2026-12-21
"""
import re

from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = 'initial'

_TIME_CHECK = ("{col} ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' OR {col} = '24:00'")


def upgrade() -> None:
    # Даты: ISO-строка -> DATE.
    op.alter_column('events', 'date', type_=sa.Date(),
                    postgresql_using="date::date", existing_type=sa.String())
    op.alter_column('bookings', 'date', type_=sa.Date(),
                    postgresql_using="date::date", existing_type=sa.String())

    # Сессии: ISO-строка -> timestamptz.
    op.alter_column('sessions', 'created_at', type_=sa.DateTime(timezone=True),
                    postgresql_using="created_at::timestamptz", existing_type=sa.String())

    # Ограничения ролей и статусов.
    op.create_check_constraint('users_role_check', 'users',
                               "role IN ('user', 'organizer', 'admin')")
    op.create_check_constraint('bookings_status_check', 'bookings',
                               "status IN ('pending', 'confirmed', 'rejected', 'cancelled')")

    # Ограничения времени: HH:mm (или 24:00), start < end.
    for table in ('events', 'bookings'):
        op.create_check_constraint(f'{table}_start_time_check', table,
                                   _TIME_CHECK.format(col='start_time'))
        op.create_check_constraint(f'{table}_end_time_check', table,
                                   _TIME_CHECK.format(col='end_time'))
        op.create_check_constraint(f'{table}_time_order_check', table, 'start_time < end_time')

    # Индексы под фильтры.
    op.create_index('ix_bookings_date_room', 'bookings', ['date', 'room_id'])
    op.create_index('ix_bookings_user', 'bookings', ['user_id'])
    op.create_index('ix_bookings_status', 'bookings', ['status'])
    op.create_index('ix_events_date_room', 'events', ['date', 'room_id'])
    op.create_index('ix_sessions_user', 'sessions', ['user_id'])

    # FK: users -> CASCADE (история заявок удалит пользователя целиком),
    # events -> SET NULL (отменённое событие не рвёт ссылки; снапшот хранит копию),
    # rooms -> RESTRICT (занятая аудитория защищена на уровне БД и API-409).
    def rebuild_fk(table, column, target, ondelete):
        # В initial FK на event_id/replaces_event_id не было — drop только если есть.
        existing = {fk['name'] for fk in
                    sa.inspect(op.get_bind()).get_foreign_keys(table)}
        if f'{table}_{column}_fkey' in existing:
            op.drop_constraint(f'{table}_{column}_fkey', table, type_='foreignkey')
        op.create_foreign_key(f'{table}_{column}_fkey', table, target, [column], ['id'],
                              ondelete=ondelete)

    rebuild_fk('sessions', 'user_id', 'users', 'CASCADE')
    rebuild_fk('user_submissions', 'user_id', 'users', 'CASCADE')
    rebuild_fk('user_publications', 'user_id', 'users', 'CASCADE')
    rebuild_fk('organizer_event_creations', 'organizer_id', 'users', 'CASCADE')
    rebuild_fk('organizer_event_moves', 'organizer_id', 'users', 'CASCADE')
    rebuild_fk('bookings', 'user_id', 'users', 'CASCADE')
    rebuild_fk('events', 'owner_id', 'users', 'SET NULL')
    rebuild_fk('bookings', 'event_id', 'events', 'SET NULL')
    rebuild_fk('bookings', 'room_id', 'rooms', 'RESTRICT')
    rebuild_fk('events', 'room_id', 'rooms', 'RESTRICT')


def downgrade() -> None:
    for table, column in [('bookings', 'event_id'),
                          ('sessions', 'user_id'), ('user_submissions', 'user_id'),
                          ('user_publications', 'user_id'),
                          ('organizer_event_creations', 'organizer_id'),
                          ('organizer_event_moves', 'organizer_id'),
                          ('bookings', 'user_id'), ('events', 'owner_id'),
                          ('bookings', 'room_id'), ('events', 'room_id')]:
        # Зависимые таблицы удаляются раньше ссылающихся: bookings до events/users/rooms.
        op.drop_constraint(f'{table}_{column}_fkey', table, type_='foreignkey')
        op.create_foreign_key(f'{table}_{column}_fkey', table,
                              {'users': 'users', 'events': 'events', 'rooms': 'rooms'}[
                                  {'user_id': 'users', 'organizer_id': 'users', 'owner_id': 'users',
                                   'event_id': 'events', 'replaces_event_id': 'events',
                                   'room_id': 'rooms'}[column]],
                              [column], ['id'])

    for index in ('ix_sessions_user', 'ix_events_date_room', 'ix_bookings_status',
                  'ix_bookings_user', 'ix_bookings_date_room'):
        op.drop_index(index)

    for name, table in [('bookings_time_order_check', 'bookings'),
                        ('bookings_end_time_check', 'bookings'),
                        ('bookings_start_time_check', 'bookings'),
                        ('events_time_order_check', 'events'),
                        ('events_end_time_check', 'events'),
                        ('events_start_time_check', 'events'),
                        ('bookings_status_check', 'bookings'),
                        ('users_role_check', 'users')]:
        op.drop_constraint(name, table, type_='check')

    op.alter_column('sessions', 'created_at', type_=sa.String(),
                    postgresql_using="created_at::text", existing_type=sa.DateTime(timezone=True))
    op.alter_column('bookings', 'date', type_=sa.String(),
                    postgresql_using="date::text", existing_type=sa.Date())
    op.alter_column('events', 'date', type_=sa.String(),
                    postgresql_using="date::text", existing_type=sa.Date())