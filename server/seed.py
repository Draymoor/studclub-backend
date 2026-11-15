# Демо-данные.
import os
from datetime import date as Date, timedelta

from sqlalchemy.orm import Session

from server.app.models import Booking, Event, Room, User
from server.app.services.admin import hash_password

DEMO_DATE = Date.today().isoformat()
TOMORROW = (Date.today() + timedelta(days=1)).isoformat()

# Демо-учётки создаются только в локальном/тестовом окружении; APP_ENV=production - без них.
DEMO_USERS_ENABLED = os.environ.get('APP_ENV', 'development').lower() != 'production'

ROOMS = [
    ('a101', 'А-101'),
    ('a102', 'А-102'),
    ('b201', 'Б-201'),
    ('b202', 'Б-202'),
]

USERS = [
    ('anna', 'anna', 'Анна Смирнова', 'user', 'anna123'),
    ('ivan', 'ivan', 'Иван Соколов', 'organizer', 'ivan123'),
    ('admin', 'admin', 'Администратор', 'admin', 'admin123'),
]


def seed_all(db: Session, demo_date: str | None = None, tomorrow: str | None = None) -> None:
    # Идемпотентно: существующие записи не дублируются; все вставки - в одной транзакции,
    # при ошибке откатывается ничего не засеянно.
    demo_date = demo_date or DEMO_DATE
    tomorrow = tomorrow or TOMORROW
    try:
        for room_id, name in ROOMS:
            db.merge(Room(id=room_id, name=name))
        if DEMO_USERS_ENABLED:
            for user_id, login, name, role, password in USERS:
                if db.get(User, user_id) is None:
                    db.add(User(id=user_id, login=login, name=name, role=role,
                                password_hash=hash_password(password), blocked=False))
        db.flush()

        events = [
            ('seminar', 'anna', demo_date, 'a101', 'Научный семинар', '09:00', '10:30', 'Анна Смирнова'),
            ('lecture', None, demo_date, 'a102', 'Введение в программирование', '09:30', '11:00', 'Михаил Петров'),
            ('projects', None, demo_date, 'b201', 'Защита проектов', '11:00', '13:00', 'Елена Волкова'),
            ('workshop', 'anna', demo_date, 'a101', 'Практикум по анализу данных', '12:00', '13:30', 'Анна Смирнова'),
            ('meeting', 'ivan', demo_date, 'b202', 'Встреча студенческого совета', '14:00', '15:30', 'Иван Соколов'),
            ('consultation', None, tomorrow, 'a102', 'Консультация по курсовым работам', '10:00', '11:30', 'Михаил Петров'),
        ]
        for event_id, owner_id, date, room_id, title, start, end, responsible in events:
            if db.get(Event, event_id) is None:
                db.add(Event(id=event_id, date=date, room_id=room_id, title=title,
                             start_time=start, end_time=end, owner_id=owner_id, responsible=responsible))

        bookings = [
            ('study-group', 'anna', demo_date, 'a102', 'Подготовка к экзамену', '16:00', '17:30'),
            ('late-project', 'anna', tomorrow, 'b201', 'Работа над проектом', '22:00', '24:00'),
            ('presentation', 'ivan', demo_date, 'b202', 'Подготовка к выступлению', '18:00', '19:00'),
            ('equipment-check', 'admin', demo_date, 'b201', 'Проверка оборудования', '20:00', '21:00'),
        ]
        for booking_id, user_id, date, room_id, title, start, end in bookings:
            if db.get(Booking, booking_id) is None:
                db.add(Booking(id=booking_id, user_id=user_id, event_id=None, replaces_event_id=None,
                               date=date, room_id=room_id, title=title, start_time=start,
                               end_time=end, status='pending'))
        db.commit()
    except Exception:
        db.rollback()
        raise


if __name__ == '__main__':
    from server.app.db import SessionLocal
    with SessionLocal() as db:
        seed_all(db)
    print('seeded')