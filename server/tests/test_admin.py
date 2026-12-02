from .conftest import Server, login


async def test_health_ok(server):
    response = await server.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok', 'database': 'connected'}


async def test_health_503_when_database_down(server, monkeypatch):
    from server.app.api import routes
    from sqlalchemy.exc import OperationalError

    def broken_execute(*args, **kwargs):
        raise OperationalError('SELECT 1', {}, None)

    monkeypatch.setattr(routes, 'health', routes.health)  # no-op, патчим сессию
    with server.app.state.Session() as db:
        monkeypatch.setattr(db, 'execute', broken_execute)
    from server.app.db import get_session as default_get_session

    def broken_session():
        class Broken:
            def execute(self, *args, **kwargs):
                raise OperationalError('SELECT 1', {}, None)
        yield Broken()

    server.app.dependency_overrides[default_get_session] = broken_session
    try:
        response = await server.get('/api/health')
        assert response.status_code == 503
        assert response.json() == {'message': 'База данных недоступна'}
    finally:
        from server.app.main import create_app  # noqa: F401
        server.app.dependency_overrides.pop(default_get_session, None)


async def test_admin_crud_rooms(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/rooms', cookies=cookies)
    assert listing.status_code == 200
    assert len(listing.json()) == 4

    created = await server.post('/api/rooms', cookies=cookies, json={'name': 'В-303'})
    assert created.status_code == 201
    room_id = created.json()['id']
    assert created.json()['name'] == 'В-303'

    updated = await server.patch(f'/api/rooms/{room_id}', cookies=cookies, json={'name': 'В-303а'})
    assert updated.status_code == 200
    assert updated.json()['name'] == 'В-303а'

    busy = await server.delete('/api/rooms/a101', cookies=cookies)
    assert busy.status_code == 409

    deleted = await server.delete(f'/api/rooms/{room_id}', cookies=cookies)
    assert deleted.status_code == 204


async def test_user_gets_403_on_rooms(server):
    cookies = await login(server, 'admin')
    denied = await server.post('/api/rooms', cookies=cookies, json={'name': 'X'})
    assert denied.status_code == 403


async def test_guest_gets_401_on_rooms(server):
    denied = await server.get('/api/rooms', cookies={})
    assert denied.status_code == 401


async def test_users_crud_and_last_admin_protection(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/users', cookies=cookies)
    assert listing.status_code == 200
    assert {user['login'] for user in listing.json()} == {'admin', 'admin', 'admin'}

    created = await server.post('/api/users', cookies=cookies,
                                json={'login': 'new', 'name': 'Новый', 'role': 'user', 'password': 'new123'})
    assert created.status_code == 201
    user_id = created.json()['id']
    assert 'password' not in created.json()

    updated = await server.patch(f'/api/users/{user_id}', cookies=cookies, json={'blocked': True})
    assert updated.status_code == 200
    assert updated.json()['blocked'] is True

    blocked_login = await server.post('/api/login', json={'login': 'new', 'password': 'new123'})
    assert blocked_login.status_code == 401

    admin = next(user for user in listing.json() if user['login'] == 'admin')
    refused = await server.delete(f'/api/users/{admin["id"]}', cookies=cookies)
    assert refused.status_code == 409

    deleted = await server.delete(f'/api/users/{user_id}', cookies=cookies)
    assert deleted.status_code == 204


async def test_event_detail_public(server):
    response = await server.get('/api/events/seminar')
    assert response.status_code == 200
    assert response.json()['id'] == 'seminar'
    missing = await server.get('/api/events/missing')
    assert missing.status_code == 404


async def test_csrf_blocks_foreign_origin(server):
    response = await server.post('/api/login', json={'login': 'admin', 'password': 'anna123'},
                                 headers={'Origin': 'http://evil.example'})
    assert response.status_code == 403
    assert response.json() == {'message': 'Origin не разрешён'}


async def test_version_guard(server):
    response = await server.get('/api/session', headers={'X-API-Version': '2.0'})
    assert response.status_code == 400
    assert response.json() == {'message': 'Несовпадение версий API'}
    ok = await server.get('/api/session', headers={'X-API-Version': '1.0'})
    assert ok.status_code == 200
    no_header = await server.get('/api/session')
    assert no_header.status_code == 200


async def test_unlisted_origin_rejected(server):
    response = await server.post('/api/login', json={'login': 'admin', 'password': 'anna123'},
                                 headers={'Origin': 'http://test'})
    assert response.status_code == 403
    no_origin = await server.post('/api/login', json={'login': 'admin', 'password': 'anna123'})
    assert no_origin.status_code == 200


async def test_guest_login_with_null_fields_rejected(server):
    for payload in [{'login': None, 'password': 'anna123'}, {'login': 'admin', 'password': None}]:
        response = await server.post('/api/login', json=payload)
        assert response.status_code == 400
        assert response.json()['message'].endswith('must be defined')


async def test_user_update_rejects_bad_role_and_non_bool_blocked(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/users', cookies=cookies)
    user_id = next(user['id'] for user in listing.json() if user['login'] == 'admin')

    bad_role = await server.patch(f'/api/users/{user_id}', cookies=cookies, json={'role': 'superuser'})
    assert bad_role.status_code == 400
    assert bad_role.json() == {'message': 'Неизвестная роль'}

    bad_blocked = await server.patch(f'/api/users/{user_id}', cookies=cookies, json={'blocked': 'yes'})
    assert bad_blocked.status_code == 400


async def test_room_update_requires_non_empty_name(server):
    cookies = await login(server, 'admin')
    created = await server.post('/api/rooms', cookies=cookies, json={'name': 'В-303'})
    room_id = created.json()['id']
    for name in ['', '   ']:
        response = await server.patch(f'/api/rooms/{room_id}', cookies=cookies, json={'name': name})
        assert response.status_code == 400


async def test_room_with_pending_booking_cannot_be_deleted(server):
    cookies = await login(server, 'admin')
    assert (await server.delete('/api/rooms/b202', cookies=cookies)).status_code == 409

    from server.seed import DEMO_DATE
    organizer = await login(server, 'admin')
    cancelled = await server.post('/api/organizer/events/meeting/cancel', cookies=organizer,
                                  json={'original': {'title': 'Встреча студенческого совета',
                                                     'date': DEMO_DATE, 'roomId': 'b202',
                                                     'startTime': '14:00', 'endTime': '15:30'}})
    assert cancelled.status_code == 200
    refused = await server.delete('/api/rooms/b202', cookies=cookies)
    assert refused.status_code == 409


async def test_blocked_admin_can_be_deleted_when_another_admin_active(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/users', cookies=cookies)
    users = {user['login']: user for user in listing.json()}

    created = await server.post('/api/users', cookies=cookies,
                                json={'login': 'second-admin', 'name': 'Второй', 'role': 'admin',
                                      'password': 'admin123'})
    assert created.status_code == 201
    blocked = await server.patch(f'/api/users/{created.json()["id"]}', cookies=cookies,
                                 json={'blocked': True})
    assert blocked.status_code == 200

    deleted = await server.delete(f'/api/users/{created.json()["id"]}', cookies=cookies)
    assert deleted.status_code == 204

    blocking = await server.patch(f'/api/users/{users["admin"]["id"]}', cookies=cookies,
                                  json={'blocked': True})
    assert blocking.status_code == 409
    assert blocking.json() == {'message': 'Нельзя удалить последнего активного администратора'}
    refused = await server.delete(f'/api/users/{users["admin"]["id"]}', cookies=cookies)
    assert refused.status_code == 409


async def test_last_active_admin_protection(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/users', cookies=cookies)
    admin = next(user for user in listing.json() if user['login'] == 'admin')
    message = {'message': 'Нельзя удалить последнего активного администратора'}

    blocked = await server.patch(f'/api/users/{admin["id"]}', cookies=cookies, json={'blocked': True})
    assert blocked.status_code == 409
    assert blocked.json() == message

    role = await server.patch(f'/api/users/{admin["id"]}', cookies=cookies, json={'role': 'user'})
    assert role.status_code == 409
    assert role.json() == message

    created = await server.post('/api/users', cookies=cookies,
                                json={'login': 'second', 'name': 'Второй', 'role': 'admin',
                                      'password': 'admin123'})
    assert created.status_code == 201
    demoted = await server.patch(f'/api/users/{admin["id"]}', cookies=cookies, json={'role': 'user'})
    assert demoted.status_code == 200
    assert demoted.json()['role'] == 'user'


async def test_block_revokes_active_sessions(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/users', cookies=cookies)
    anna = next(user for user in listing.json() if user['login'] == 'admin')

    anna_cookies = await login(server, 'admin')
    active = await server.get('/api/session', cookies=anna_cookies)
    assert active.status_code == 200
    assert active.json()['user']['login'] == 'admin'

    blocked = await server.patch(f'/api/users/{anna["id"]}', cookies=cookies, json={'blocked': True})
    assert blocked.status_code == 200

    lost = await server.get('/api/session', cookies=anna_cookies)
    assert lost.status_code == 200
    assert lost.json() == {'user': None}
    denied = await server.get('/api/me/bookings', cookies=anna_cookies)
    assert denied.status_code == 401


async def test_user_with_bookings_cannot_be_deleted(server):
    cookies = await login(server, 'admin')
    listing = await server.get('/api/users', cookies=cookies)
    anna = next(user for user in listing.json() if user['login'] == 'admin')
    response = await server.delete(f'/api/users/{anna["id"]}', cookies=cookies)
    assert response.status_code == 409