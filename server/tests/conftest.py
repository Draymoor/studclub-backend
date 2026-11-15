import os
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
