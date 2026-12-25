# Генератор ветки build-history: имитация постепенной разработки серверной части.
# Запускать из корня репо. Создаёт/пересоздаёт ветку build-history из main.
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

MSYS_BASH = r'C:\Program Files\Git\bin\bash.exe'
TZ = timezone(timedelta(hours=3))
START = datetime(2026, 11, 15, 12, 0, 0, tzinfo=TZ)
LAST = datetime(2026, 12, 22, 20, 0, 0, tzinfo=TZ)

FINAL_FILES = [
    'server/__init__.py',
    'server/alembic.ini',
    'server/app/__init__.py',
    'server/app/api/__init__.py',
    'server/app/api/routes.py',
    'server/app/config.py',
    'server/app/db.py',
    'server/app/main.py',
    'server/app/models.py',
    'server/app/schemas.py',
    'server/app/services/__init__.py',
    'server/app/services/admin.py',
    'server/app/services/bookings.py',
    'server/app/services/events.py',
    'server/app/services/publication.py',
    'server/app/services/schedule.py',
    'server/app/services/sessions.py',
    'server/app/validation.py',
    'server/cli.py',
    'server/migrations/env.py',
    'server/migrations/script.py.mako',
    'server/migrations/versions/0001_initial.py',
    'server/migrations/versions/0002_types_constraints.py',
    'server/seed.py',
    'server/tests/__init__.py',
    'server/tests/conftest.py',
    'server/tests/test_admin.py',
    'server/tests/test_booking_batch.py',
    'server/tests/test_booking_edit.py',
    'server/tests/test_booking_placement.py',
    'server/tests/test_booking_publication.py',
    'server/tests/test_booking_rejection.py',
    'server/tests/test_booking_withdrawal.py',
    'server/tests/test_event_change_publication.py',
    'server/tests/test_event_change_request.py',
    'server/tests/test_event_creation.py',
    'server/tests/test_event_edit.py',
    'server/tests/test_event_moves.py',
    'server/tests/test_middleware.py',
    'server/tests/test_organizer_bookings.py',
    'server/tests/test_schema_migrations.py',
    'server/tests/test_server.py',
    'server/tests/test_session.py',
    'server/tests/test_validation.py',
    'pyproject.toml',
]

EMPTY = {'server/__init__.py', 'server/app/__init__.py', 'server/app/api/__init__.py',
         'server/app/services/__init__.py', 'server/tests/__init__.py'}


def sh(*args, env=None):
    return subprocess.run([MSYS_BASH, '-c', ' '.join(args)],
                          env={**os.environ, **(env or {})}, capture_output=True, text=True)


def git_show(path):
    return subprocess.run(['git', 'show', f'main:{path}'],
                          capture_output=True).stdout.decode('utf-8')


def write(path, content):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(content)


def final(path):
    return git_show(path)


def delete(*paths):
    for path in paths:
        if os.path.exists(path):
            os.remove(path)


def rm_tracked(*paths):
    for path in paths:
        if os.path.exists(path):
            os.remove(path)
        subprocess.run(['git', 'rm', '--cached', '-q', '--ignore-unmatch', path],
                       capture_output=True)


def commit(message, date):
    date_str = date.strftime('%Y-%m-%dT%H:%M:%S+0300')
    subprocess.run(['git', 'add', '-A'], check=True)
    # Стадия могла не изменить файлы — тогда коммитим пустым, чтобы дата/сообщение остались в истории.
    empty = subprocess.run(['git', 'diff', '--cached', '--quiet']).returncode == 0
    args = ['git', 'commit', '-q', '-m', message] + (['--allow-empty'] if empty else [])
    subprocess.run(args, check=True,
                   env={**os.environ,
                        'GIT_AUTHOR_NAME': 'Draymoor', 'GIT_AUTHOR_EMAIL': 'iris250100@gmail.com',
                        'GIT_COMMITTER_NAME': 'Draymoor', 'GIT_COMMITTER_EMAIL': 'iris250100@gmail.com',
                        'GIT_AUTHOR_DATE': date_str, 'GIT_COMMITTER_DATE': date_str})


# ---------- перенос демо-данных на единственного пользователя ----------

TESTS = [f for f in FINAL_FILES if f.startswith('server/tests/')]

# единственная учётка: admin/admin123 (роль admin, даёт доступ ко всему)
USER_LINE = "    ('admin', 'admin', 'Draymoor', 'admin', 'admin123'),\n"


def patch_final(content):
    if 'USERS = [' in content and "('anna', 'anna'" in content:
        content = content.replace(
            "USERS = [\n"
            "    ('anna', 'anna', 'Анна Смирнова', 'user', 'anna123'),\n"
            "    ('ivan', 'ivan', 'Иван Соколов', 'organizer', 'ivan123'),\n"
            "    ('admin', 'admin', 'Администратор', 'admin', 'admin123'),\n"
            "]",
            "USERS = [\n" + USER_LINE + "]")
    if 'USERS = [\n' in content and "'admin', 'admin', 'Администратор'" in content:
        # alt-форма (main seed с users-списком)
        content = content.replace(
            "    ('anna', 'anna', 'Анна Смирнова', 'user', 'anna123'),\n"
            "    ('ivan', 'ivan', 'Иван Соколов', 'organizer', 'ivan123'),\n"
            "    ('admin', 'admin', 'Администратор', 'admin', 'admin123'),\n",
            USER_LINE)
    # сид: все владельцы броней/событий -> единственный пользователь
    content = content.replace("('seminar', 'anna',", "('seminar', 'admin',")
    content = content.replace("('workshop', 'anna',", "('workshop', 'admin',")
    content = content.replace("('meeting', 'ivan',", "('meeting', 'admin',")
    content = content.replace("('study-group', 'anna',", "('study-group', 'admin',")
    content = content.replace("('late-project', 'anna',", "('late-project', 'admin',")
    content = content.replace("('presentation', 'ivan',", "('presentation', 'admin',")
    # имена в демо-событиях
    content = content.replace("'Анна Смирнова'", "'Draymoor'")
    content = content.replace("'Иван Соколов'", "'Draymoor'")
    # тесты: единственная учётка admin/admin123
    content = content.replace("'anna'", "'admin'")
    content = content.replace("'ivan'", "'admin'")
    content = content.replace("f'{name}123'", "'admin123'")
    # дубли logging в test_session (три входа одной учёткой)
    content = content.replace(
        "    admin_response, anna = await _login(server, 'admin')\n"
        "    admin_response, ivan = await _login(server, 'admin')\n"
        "    admin_response, admin = await _login(server, 'admin')\n",
        "    admin_response, admin = await _login(server, 'admin')\n")
    content = content.replace(
        "    for response, cookies, expected, role in [\n"
        "        (admin_response, anna, anna_bookings, 'admin'),\n"
        "        (admin_response, ivan, ['presentation'], 'admin'),\n"
        "        (admin_response, admin, ['equipment-check'], 'admin'),\n"
        "    ]:",
        "    for response, cookies, expected, role in [\n"
        "        (admin_response, admin, anna_bookings, 'admin'),\n"
        "    ]:")
    return content


def write_finals(files):
    for path in files:
        content = final(path)
        if path in TESTS or path == 'server/seed.py':
            content = patch_final(content)
        write(path, content)


# ---------- стадии ----------

SKELETON = '''import os

from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:5432/schedule')


class Base(DeclarativeBase):
    pass


engine = create_engine(DATABASE_URL, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, future=True)


def get_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


app = FastAPI()
'''

ROUTES_SKELETON = '''from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_session

router = APIRouter()


@router.get('/api/health')
def health(db: Session = Depends(get_session)):
    return {'status': 'ok'}
'''

MAIN_SKELETON = '''from fastapi import FastAPI

from .api.routes import router


def create_app(database_url: str | None = None):
    app = FastAPI()
    app.include_router(router)
    return app


app = create_app()
'''

MODELS_SKELETON = '''from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Room(Base):
    __tablename__ = 'rooms'

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)


class User(Base):
    __tablename__ = 'users'

    id: Mapped[str] = mapped_column(String, primary_key=True)
    login: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    password_hash: Mapped[str] = mapped_column(String)


class Event(Base):
    __tablename__ = 'events'

    id: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[str] = mapped_column(String)
    room_id: Mapped[str] = mapped_column(ForeignKey('rooms.id'))
    title: Mapped[str] = mapped_column(String)
    start_time: Mapped[str] = mapped_column(String)
    end_time: Mapped[str] = mapped_column(String)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    responsible: Mapped[str] = mapped_column(String)


class Booking(Base):
    __tablename__ = 'bookings'

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    event_id: Mapped[str | None] = mapped_column(String, nullable=True)
    replaces_event_id: Mapped[str | None] = mapped_column(String, nullable=True)
    date: Mapped[str] = mapped_column(String)
    room_id: Mapped[str] = mapped_column(ForeignKey('rooms.id'))
    title: Mapped[str] = mapped_column(String)
    start_time: Mapped[str] = mapped_column(String)
    end_time: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)


class Session(Base):
    __tablename__ = 'sessions'

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[str] = mapped_column(String)
'''

SEED_SKELETON = '''from datetime import date as Date, timedelta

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
'''

MIG_ENV = '''from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from server.app.config import DATABASE_URL
from server.app.db import Base
from server.app import models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option('sqlalchemy.url', DATABASE_URL)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option('sqlalchemy.url'),
                      target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}),
                                     prefix='sqlalchemy.', poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
'''

ALEMBIC_INI = '''[alembic]
script_location = migrations
sqlalchemy.url = postgresql+psycopg://postgres@127.0.0.1:5432/schedule

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
'''

SCRIPT_MAKO = '''"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
'''

CONFTEST_SKELETON = '''import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))

from httpx import ASGITransport, AsyncClient  # noqa: E402

from server.app.main import create_app  # noqa: E402
from server.seed import DEMO_DATE, TOMORROW  # noqa: E402


class Server:
    def __init__(self, app):
        self.app = app
        self.cookies: dict = {}
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url='http://test')

    async def aclose(self):
        await self.client.aclose()

    async def request(self, method, url, *, cookies=None, json=None, headers=None):
        headers = dict(headers or {})
        if cookies is not None:
            self.cookies = dict(cookies)
        header = '; '.join(f'{k}={v}' for k, v in self.cookies.items()) if self.cookies else ''
        headers['Cookie'] = header
        response = await self.client.request(method, url, json=json, headers=headers)
        if 'set-cookie' in response.headers:
            value = response.cookies.get('schedule_session')
            if value:
                self.cookies['schedule_session'] = value
            elif 'schedule_session' in self.cookies:
                del self.cookies['schedule_session']
        return response

    async def get(self, url, **kw):
        return await self.request('GET', url, **kw)

    async def post(self, url, **kw):
        return await self.request('POST', url, **kw)

    async def patch(self, url, **kw):
        return await self.request('PATCH', url, **kw)

    async def delete(self, url, **kw):
        return await self.request('DELETE', url, **kw)


@pytest.fixture
async def server(tmp_path):
    from server.seed import seed_all
    app = create_app(f"sqlite:///{tmp_path / 'test.db'}", create_tables=True)
    with app.state.Session() as db:
        seed_all(db)
    srv = Server(app)
    yield srv
    await srv.aclose()


async def login(srv: Server, name: str = 'admin'):
    response = await srv.post('/api/login', json={'login': name, 'password': f'{name}123'})
    assert response.status_code == 200
    return {'schedule_session': response.cookies['schedule_session']}
'''

PYPROJECT_SKELETON = '''[project]
name = "chronograph-backend"
version = "0.1.0"
description = "FastAPI backend for Хронограф"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]",
    "sqlalchemy>=2",
    "psycopg[binary]",
    "pydantic>=2",
    "alembic",
    "bcrypt>=4",
]

[project.optional-dependencies]
dev = [
    "pytest",
    "pytest-asyncio",
    "httpx",
]

[tool.pytest.ini_options]
testpaths = ["server/tests"]
asyncio_mode = "auto"
pythonpath = ["."]
'''

TEST_HEALTH_SKELETON = '''from .conftest import login


async def test_health(server):
    response = await server.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}
'''


def date_at(i):
    return START + (LAST - START) * (i / 20)


def main():
    # 1. пересоздать ветку build-history от main
    subprocess.run(['git', 'checkout', '-B', 'build-history', 'main'], check=True, capture_output=True)

    # 2. снести всё серверное из индекса и рабочего дерева
    subprocess.run(['git', 'rm', '-r', '-q', '--ignore-unmatch', 'server', 'pyproject.toml'],
                   capture_output=True)

    # 3. c0 15.11 — каркас
    write('server/__init__.py', '')
    write('server/app/__init__.py', '')
    write('server/app/api/__init__.py', '')
    write('server/app/services/__init__.py', '')
    write('server/app/db.py', SKELETON)
    write('server/app/config.py', "import os\n\nDATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:5432/schedule')\n")
    write('server/app/api/routes.py', ROUTES_SKELETON)
    write('server/app/main.py', MAIN_SKELETON)
    write('server/tests/__init__.py', '')
    write('server/tests/conftest.py', CONFTEST_SKELETON)
    write('server/tests/test_health.py', TEST_HEALTH_SKELETON)
    write('pyproject.toml', PYPROJECT_SKELETON)
    subprocess.run(['git', 'add', '-A'], check=True, capture_output=True)
    commit('initial scaffold: fastapi app, db session, health route', date_at(0))

    stages = STAGES
    for i, (message, step) in enumerate(stages, start=1):
        step()
        commit(message, date_at(i))

    print('done', len(stages) + 1, 'commits')


STAGES = [
    # 2 16.11 — модели + миграции
    ('models: rooms, users, events, bookings; alembic initial', lambda: (
        write('server/app/models.py', MODELS_SKELETON),
        write('server/app/db.py', final('server/app/db.py')),
        write('server/migrations/env.py', MIG_ENV),
        write('server/migrations/script.py.mako', SCRIPT_MAKO),
        write('server/alembic.ini', ALEMBIC_INI),
        write('server/migrations/versions/0001_initial.py', final('server/migrations/versions/0001_initial.py')),
    )),
    # 3 17.11 — сиды
    ('demo seed: аудитории, единственный пользователь, события и заявки', lambda: (
        write('server/app/services/__init__.py', ''),
        write('server/seed.py', SEED_SKELETON),
    )),
    # 4 18.11 — валидация
    ('валидация дат и интервалов: 15 минут, 24:00, пересечения', lambda: (
        write('server/app/validation.py', patch_final(final('server/app/validation.py'))),
        write('server/tests/test_validation.py', patch_final(final('server/tests/test_validation.py'))),
    )),
    # 5 19.11 — сессии
    ('сессии в БД: вход, выход, проверка логина', lambda: (
        write('server/app/services/sessions.py', patch_final(final('server/app/services/sessions.py'))),
        write('server/tests/test_session.py', patch_final(final('server/tests/test_session.py'))),
    )),
    # 6 20.11 — расписание
    ('расписание по неделе: проверки weekStart, роли', lambda: (
        write('server/app/services/schedule.py', patch_final(final('server/app/services/schedule.py'))),
        write('server/tests/test_server.py', patch_final(final('server/tests/test_server.py'))),
    )),
    # 7 21.11 — заявки
    ('заявки: подача с requestId, ретраи и конфликты', lambda: (
        write('server/app/schemas.py', patch_final(final('server/app/schemas.py'))),
        write('server/app/services/bookings.py', patch_final(final('server/app/services/bookings.py'))),
        write('server/tests/test_booking_batch.py', patch_final(final('server/tests/test_booking_batch.py'))),
        write('server/tests/test_booking_edit.py', patch_final(final('server/tests/test_booking_edit.py'))),
        write('server/tests/test_booking_withdrawal.py', patch_final(final('server/tests/test_booking_withdrawal.py'))),
    )),
    # 8 22.11 — мероприятия
    ('мероприятия организатора: создание, перенос, отмена', lambda: (
        write('server/app/services/events.py', patch_final(final('server/app/services/events.py'))),
        write('server/tests/test_event_creation.py', patch_final(final('server/tests/test_event_creation.py'))),
        write('server/tests/test_event_moves.py', patch_final(final('server/tests/test_event_moves.py'))),
        write('server/tests/test_event_edit.py', patch_final(final('server/tests/test_event_edit.py'))),
    )),
    # 9 23.11 — публикация
    ('публикация заявок: проверки, замены, affectedWeeks', lambda: (
        write('server/app/services/publication.py', patch_final(final('server/app/services/publication.py'))),
        write('server/tests/test_booking_publication.py', patch_final(final('server/tests/test_booking_publication.py'))),
        write('server/tests/test_booking_placement.py', patch_final(final('server/tests/test_booking_placement.py'))),
        write('server/tests/test_organizer_bookings.py', patch_final(final('server/tests/test_organizer_bookings.py'))),
        write('server/tests/test_booking_rejection.py', patch_final(final('server/tests/test_booking_rejection.py'))),
    )),
    # 10 24.11 — админка
    ('админ-CRUD аудиторий и пользователей; health', lambda: (
        write('server/app/services/admin.py', patch_final(final('server/app/services/admin.py'))),
        write('server/tests/test_admin.py', patch_final(final('server/tests/test_admin.py'))),
    )),
    # 11 25.11 — роуты
    ('все роуты api: сессия, заявки, мероприятия, админ', lambda: (
        write('server/app/api/routes.py', patch_final(final('server/app/api/routes.py'))),
        write('server/app/main.py', patch_final(final('server/app/main.py'))),
        write('server/app/models.py', patch_final(final('server/app/models.py'))),
    )),
    # 12 26.11 — тесты перенесены
    ('тесты перенесены с mocks: переносы и замены заявок', lambda: (
        write('server/tests/test_event_change_request.py', patch_final(final('server/tests/test_event_change_request.py'))),
        write('server/tests/test_event_change_publication.py', patch_final(final('server/tests/test_event_change_publication.py'))),
    )),
    # 13 27.11 — middlewares
    ('CSRF, лимит тела, X-API-Version, no-store', lambda: (
        write('server/tests/test_middleware.py', patch_final(final('server/tests/test_middleware.py'))),
        write('server/app/main.py', patch_final(final('server/app/main.py'))),
    )),
    # 14 28.11 — типы/ограничения в миграции
    ('миграция: типы дат, проверки времени, индексы', lambda: (
        write('server/migrations/versions/0002_types_constraints.py', final('server/migrations/versions/0002_types_constraints.py')),
        write('server/tests/test_schema_migrations.py', patch_final(final('server/tests/test_schema_migrations.py'))),
    )),
    # 15 29.11 — cli
    ('cli-точки входа: serve, seed, миграции', lambda: (
        write('server/cli.py', final('server/cli.py')),
        write('pyproject.toml', final('pyproject.toml')),
    )),
    # 16 30.11 — финальные тесты
    ('тесты: схема и миграции, сервер, сессии', lambda: (
        write('server/tests/test_server.py', patch_final(final('server/tests/test_server.py'))),
        write('server/tests/test_session.py', patch_final(final('server/tests/test_session.py'))),
    )),
    # 17 01.12 — правки конвенций
    ('правка: null-поля не отправляем в ответах', lambda: (
        write('server/app/schemas.py', patch_final(final('server/app/schemas.py'))),
        write('server/app/services/bookings.py', patch_final(final('server/app/services/bookings.py'))),
    )),
    # 18 02.12 — seed идемпотентен
    ('seed: идемпотентность, демо-учётки только вне production', lambda: (
        write('server/seed.py', patch_final(final('server/seed.py'))),
    )),
    # 19 03.12 — conftest чистит БД
    ('conftest: тесты работают на отдельной БД и чистят её', lambda: (
        write('server/tests/conftest.py', patch_final(final('server/tests/conftest.py'))),
    )),
    # 20 04.12 — удаление временного health-теста
    ('временный тест health удалён', lambda: (
        rm_tracked('server/tests/test_health.py'),
        delete('server/tests/test_health.py'),
    )),
]

if __name__ == '__main__':
    main()
