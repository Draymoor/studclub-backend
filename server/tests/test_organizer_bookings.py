import pytest

from .conftest import DEMO_DATE, TEST_DATABASE_URL, Server, login, shift_date, week_start

ROUTE = '/api/organizer/bookings'
MONDAY = shift_date(week_start(DEMO_DATE), 14)
WEEK_URL = f'{ROUTE}?weekStart={MONDAY}'
COUNT_URL = f'{ROUTE}/count'


@pytest.fixture
async def seeded_server(fresh_app):
    from server.seed import seed_all
    app = fresh_app
    with app.state.Session() as db:
        seed_all(db)
    srv = Server(app)
    yield srv
    await srv.aclose()


async def test_only_organizer_reads_queue_and_count(seeded_server):
    for url in [WEEK_URL, COUNT_URL]:
        guest = await seeded_server.get(url, cookies={})
        assert guest.status_code == 401, url

        for name in ['anna', 'admin']:
            cookies = await login(seeded_server, name)
            response = await seeded_server.get(url, cookies=cookies)
            assert response.status_code == 403, f'{name} {url}'


async def test_count_includes_all_owners_and_weeks(seeded_server):
    with seeded_server.app.state.Session() as db:
        from server.app.models import Booking
        for booking in db.query(Booking).all():
            booking.status = 'confirmed'
        db.commit()

    anna = await login(seeded_server, 'anna')
    ivan = await login(seeded_server, 'ivan')
    empty = await seeded_server.get(COUNT_URL, cookies=ivan)
    assert empty.status_code == 200
    assert empty.json() == {'count': 0}

    for cookies, date in [(anna, shift_date(DEMO_DATE, -7)), (ivan, shift_date(DEMO_DATE, 7))]:
        created = await seeded_server.post('/api/me/bookings', cookies=cookies, json={
            'requestId': date,
            'title': 'Семинар',
            'slots': [{'date': date, 'roomId': 'a101', 'startTime': '10:00', 'endTime': '11:00'}],
        })
        assert created.status_code == 201

    count = await seeded_server.get(COUNT_URL, cookies=ivan)
    assert count.status_code == 200
    assert count.json() == {'count': 2}


async def test_week_requires_real_monday_and_can_be_empty(seeded_server):
    cookies = await login(seeded_server, 'ivan')
    for query in ['', '?weekStart=invalid', '?weekStart=2026-02-30', f'?weekStart={shift_date(MONDAY, 1)}']:
        response = await seeded_server.get(ROUTE + query, cookies=cookies)
        assert response.status_code == 400, ROUTE + query

    empty = await seeded_server.get(WEEK_URL, cookies=cookies)
    assert empty.status_code == 200
    assert empty.json() == []


async def test_ivan_sees_pending_slots_with_applicant(seeded_server):
    monday_bookings = [
        {'id': 'ivan-monday', 'date': MONDAY, 'roomId': 'b201', 'title': 'Подготовка к выступлению',
         'startTime': '18:00', 'endTime': '19:00', 'status': 'pending'},
        {'id': 'ivan-next', 'date': shift_date(MONDAY, 7), 'roomId': 'b201',
         'title': 'Подготовка к выступлению', 'startTime': '18:00', 'endTime': '19:00',
         'status': 'pending'},
    ]
    with seeded_server.app.state.Session() as db:
        from server.app.models import Booking
        for booking in db.query(Booking).all():
            booking.status = 'confirmed'
        for data in monday_bookings:
            db.add(Booking(id=data['id'], user_id='ivan', date=data['date'], room_id=data['roomId'],
                           title=data['title'], start_time=data['startTime'], end_time=data['endTime'],
                           status='pending'))
        db.commit()

    anna_cookies = await login(seeded_server, 'anna')
    created = await seeded_server.post('/api/me/bookings', cookies=anna_cookies, json={
        'requestId': 'two-slots',
        'title': 'Семинар',
        'slots': [
            {'date': MONDAY, 'roomId': 'a101', 'startTime': '10:00', 'endTime': '11:00'},
            {'date': shift_date(MONDAY, 6), 'roomId': 'b201', 'startTime': '22:30', 'endTime': '24:00'},
        ],
    })
    assert created.status_code == 201
    bookings = created.json()['bookings']
    assert len({booking['id'] for booking in bookings}) == 2

    cookies = await login(seeded_server, 'ivan')
    week = await seeded_server.get(WEEK_URL, cookies=cookies)
    assert week.status_code == 200
    requests = week.json()
    expected = [
        *[{**booking, 'applicantName': 'Анна Смирнова'} for booking in bookings],
        {**monday_bookings[0], 'applicantName': 'Иван Соколов'},
    ]
    assert len(requests) == len(expected)
    for booking in expected:
        assert next((item for item in requests if item['id'] == booking['id']), None) == booking

    next_monday = shift_date(MONDAY, 7)
    next_week = await seeded_server.get(f'{ROUTE}?weekStart={next_monday}', cookies=cookies)
    assert next_week.status_code == 200
    assert next_week.json() == [{**monday_bookings[1], 'applicantName': 'Иван Соколов'}]


async def test_empty_week_returns_empty_list(seeded_server):
    with seeded_server.app.state.Session() as db:
        from server.app.models import Booking
        for booking in db.query(Booking).all():
            booking.status = 'confirmed'
        db.commit()

    cookies = await login(seeded_server, 'ivan')
    response = await seeded_server.get(f'{ROUTE}?weekStart=2027-03-01', cookies=cookies)
    assert response.status_code == 200
    assert response.json() == []
    count = await seeded_server.get(COUNT_URL, cookies=cookies)
    assert count.status_code == 200
    assert count.json()['count'] == 0