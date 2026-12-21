# Перенос mocks/session.test.ts.
from .conftest import DEMO_DATE, TEST_DATABASE_URL, TOMORROW, Server, login, week_start

DEMO_WEEK = week_start(DEMO_DATE)
BOOKINGS_URL = f'/api/me/bookings?weekStart={DEMO_WEEK}'


async def _login(srv: Server, name: str = 'anna', cookies=None):
    response = await srv.post('/api/login', json={'login': name, 'password': f'{name}123'}, cookies=cookies)
    assert response.status_code == 200
    return response, {'schedule_session': response.cookies['schedule_session']}


async def test_login_sets_cookie_and_public_profile(server):
    response, cookies = await _login(server, 'anna')
    assert response.json() == {'user': {'id': 'anna', 'login': 'anna', 'name': 'Анна Смирнова', 'role': 'user'}}
    assert cookies['schedule_session'] != 'anna'
    set_cookie = str(response.headers['set-cookie'])
    assert 'HttpOnly' in set_cookie
    assert 'SameSite=lax' in set_cookie
    assert 'Path=/' in set_cookie
    assert 'Expires=' not in set_cookie and 'Max-Age=' not in set_cookie

    session = await server.get('/api/session', cookies=cookies)
    assert session.json() == response.json()
    assert session.headers['cache-control'] == 'no-store'


async def test_wrong_credentials_do_not_create_or_replace_session(server):
    _, cookies = await _login(server, 'anna')
    for credentials in [{'login': 'anna', 'password': 'wrong'}, {'login': 'unknown', 'password': 'anna123'}]:
        response = await server.post('/api/login', json=credentials, cookies=cookies)
        assert response.status_code == 401
        assert 'set-cookie' not in response.headers
    assert (await server.get('/api/session', cookies=cookies)).json()['user']['id'] == 'anna'


async def test_login_requires_non_empty_credentials(server):
    for payload in [{}, {'login': 'anna'}, {'password': 'anna123'},
                    {'login': '', 'password': 'anna123'}, {'login': 'anna', 'password': ''}]:
        response = await server.post('/api/login', json=payload)
        assert response.status_code == 400
        assert 'set-cookie' not in response.headers


async def test_separate_sessions_receive_only_own_bookings(server):
    anna_response, anna = await _login(server, 'anna')
    ivan_response, ivan = await _login(server, 'ivan')
    admin_response, admin = await _login(server, 'admin')
    anna_bookings = ['study-group', 'late-project'] if week_start(TOMORROW) == DEMO_WEEK else ['study-group']
    for response, cookies, expected, role in [
        (anna_response, anna, anna_bookings, 'user'),
        (ivan_response, ivan, ['presentation'], 'organizer'),
        (admin_response, admin, ['equipment-check'], 'admin'),
    ]:
        assert response.json()['user']['role'] == role
        profile = await server.get('/api/session', cookies=cookies)
        assert profile.json()['user']['role'] == role
        bookings = await server.get(BOOKINGS_URL, cookies=cookies)
        assert bookings.status_code == 200
        assert [booking['id'] for booking in bookings.json()] == expected
        assert bookings.headers['cache-control'] == 'no-store'


async def test_missing_unknown_and_user_id_cookies_are_guests(server):
    for cookies in [{}, {'schedule_session': 'invalid'}, {'schedule_session': 'anna'}]:
        assert (await server.get('/api/session', cookies=cookies)).json() == {'user': None}
        response = await server.get(BOOKINGS_URL, cookies=cookies)
        assert response.status_code == 401


async def test_logout_clears_cookie_and_revokes_session(server):
    _, cookies = await _login(server, 'anna')
    response = await server.post('/api/logout', cookies=cookies)
    assert response.status_code == 200
    assert response.json() == {'user': None}
    set_cookie = str(response.headers['set-cookie'])
    assert 'schedule_session=;' in set_cookie or 'schedule_session=""' in set_cookie
    assert (await server.get('/api/session', cookies=cookies)).json() == {'user': None}
    bookings = await server.get(BOOKINGS_URL, cookies=cookies)
    assert bookings.status_code == 401
    assert (await server.post('/api/logout')).status_code == 200


async def test_login_rotates_session_without_affecting_other_browsers(server):
    first_response, first = await _login(server, 'anna')
    other_response, other = await _login(server, 'anna')
    second_response, second = await _login(server, 'ivan', first)
    assert second['schedule_session'] != first['schedule_session']
    assert (await server.get('/api/session', cookies=first)).json() == {'user': None}
    assert (await server.get('/api/session', cookies=second)).json()['user']['id'] == 'ivan'
    assert (await server.get('/api/session', cookies=other)).json()['user']['id'] == 'anna'


async def test_new_instance_does_not_accept_previous_sessions(server, tmp_path):
    # Сессии хранятся в БД; чистая копия БД имитирует «новый процесс»: cookie
    # старой сессии указывают на удалённые строки, поэтому ответ — гость.
    from server.app.main import create_app
    from server.seed import seed_all
    from .conftest import Server, clear_database
    _, cookies = await _login(server, 'anna')
    assert (await server.get('/api/session', cookies=cookies)).json()['user']['id'] == 'anna'
    restarted_app = create_app(TEST_DATABASE_URL, create_tables=True)
    clear_database(restarted_app)
    with restarted_app.state.Session() as db:
        seed_all(db)
    restarted = Server(restarted_app)
    assert (await restarted.get('/api/session', cookies=cookies)).json() == {'user': None}