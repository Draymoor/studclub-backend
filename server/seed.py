from datetime import date as Date, timedelta

from sqlalchemy.orm import Session

from server.app.models import Booking, Event, Room, User
from server.app.services.admin import hash_password

DEMO_DATE = Date.today().isoformat()
TOMORROW = (Date.today() + timedelta(days=1)).isoformat()

ROOMS = [
    ('a101', 'А-101'),
    ('a102', 'А-102'),
    ('b201', 'Б-201'),
    ('b202', 'Б-202'),
]

USERS = [
    ('admin', 'admin', 'Draymoor', 'admin', 'admin123'),
]


def seed_all(db: Session, demo_date: str | None = None, tomorrow: str | None = None) -> None:
    demo_date = demo_date or DEMO_DATE
    tomorrow = tomorrow or TOMORROW
    for room_id, name in ROOMS:
        db.add(Room(id=room_id, name=name))
    for user_id, login, name, role, password in USERS:
        db.add(User(id=user_id, login=login, name=name, role=role,
                    password_hash=hash_password(password)))
    db.commit()


if __name__ == '__main__':
    from server.app.db import SessionLocal
    with SessionLocal() as db:
        seed_all(db)
    print('seeded')
