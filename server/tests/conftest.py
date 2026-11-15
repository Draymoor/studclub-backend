# Фикстуры pytest: приложение на тестовой БД (DATABASE_TEST_URL) + сид; httpx-клиент с сессиями.
import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..')))

from httpx import ASGITransport, AsyncClient  # noqa: E402

TEST_DATABASE_URL = os.environ.get('DATABASE_TEST_URL')
if not TEST_DATABASE_URL:
    pytest.exit('DATABASE_TEST_URL обязателен: тесты полностью чистят БД', returncode=2)
if TEST_DATABASE_URL == os.environ.get(
        'DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:5432/schedule'):
    pytest.exit('DATABASE_TEST_URL не должен совпадать с DATABASE_URL', returncode=2)

from server.app.main import create_app  # noqa: E402
from server.seed import DEMO_DATE, TOMORROW  # noqa: E402


@pytest.fixture
def migrated_app():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as conn:
        conn.execute(text('DROP SCHEMA public CASCADE'))
        conn.execute(text('CREATE SCHEMA public'))
    engine.dispose()
    ini = os.path.join(os.path.dirname(__file__), '..', 'alembic.ini')
    cfg = Config(ini)
    cfg.set_main_option('script_location', os.path.join(os.path.dirname(__file__), '..', 'migrations'))
    command.upgrade(cfg, 'head')
    app = create_app(TEST_DATABASE_URL, create_tables=False)
    yield app
    app.state.engine.dispose()


def week_start(value: str) -> str:
    from datetime import date
    d = date.fromisoformat(value)
    return date.fromordinal(d.toordinal() - d.weekday()).isoformat()


def shift_date(value: str, days: int) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(value) + timedelta(days=days)).isoformat()


def clear_database(app):
    # Полная очистка таблиц: сид в fixtures каждого теста создаёт данные заново.
    if app.state.engine.url.database is None:  # SQLite in-memory: таблицы уже чистые
        return
    import server.app.models as models
    with app.state.Session() as db:
        db.query(models.OrganizerEventMove).delete()
        db.query(models.OrganizerEventCreation).delete()
        db.query(models.UserPublication).delete()
        db.query(models.UserSubmission).delete()
        db.query(models.BookingEventSnapshot).delete()
        db.query(models.Booking).delete()
        db.query(models.Event).delete()
        db.query(models.Session).delete()
        db.query(models.User).delete()
        db.query(models.Room).delete()
        db.commit()


class Server:
    def __init__(self, app):
        self.app = app
        self.cookies: dict = {}  # «браузер»: cookies живут на клиенте, не в аргументе запроса
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url='http://test')

    async def aclose(self):
        # ASGITransport не запускает lifespan сам — завершаем вручную (engine.dispose)
        await self.client.aclose()

    @staticmethod
    def _cookie_header(cookies):
        if not cookies:
            return None
        return '; '.join(f'{key}={value}' for key, value in cookies.items())

    async def request(self, method, url, *, cookies=None, json=None, headers=None):
        headers = dict(headers or {})
        if cookies is not None:
            self.cookies = dict(cookies)
        header = self._cookie_header(self.cookies)
        headers['Cookie'] = header or ''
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

    async def aclose(self):
        await self.client.aclose()


@pytest.fixture
async def server(tmp_path):
    from server.seed import seed_all
    app = create_app(TEST_DATABASE_URL, create_tables=True)
    clear_database(app)
    with app.state.Session() as db:
        seed_all(db)
    srv = Server(app)
    yield srv
    await srv.aclose()


@pytest.fixture
async def fresh_app(tmp_path):
    # Чистый app без сидов (для тестов с собственным сидом): таблицы созданы, БД очищена.
    app = create_app(TEST_DATABASE_URL, create_tables=True)
    clear_database(app)
    yield app
    app.state.engine.dispose()


@pytest.fixture
async def fresh_restarted_app(tmp_path):
    # «Новый процесс»: БД полностью очищена и засеяна заново.
    from server.seed import seed_all
    app = create_app(TEST_DATABASE_URL, create_tables=True)
    clear_database(app)
    with app.state.Session() as db:
        seed_all(db)
    yield app
    app.state.engine.dispose()


async def login(srv: Server, name: str = 'anna'):
    response = await srv.post('/api/login', json={'login': name, 'password': f'{name}123'})
    assert response.status_code == 200
    return {'schedule_session': response.cookies['schedule_session']}


def publication_item(item: dict) -> dict:
    placement = {key: item[key] for key in ('roomId', 'date', 'startTime', 'endTime')}
    return {'id': item['id'], 'original': {'title': item['title'], **placement}, 'placement': placement}