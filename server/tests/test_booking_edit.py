from .conftest import DEMO_DATE, TEST_DATABASE_URL, Server, login, shift_date, week_start

BOOKING_ID = 'study-group'
URL = f'/api/me/bookings/{BOOKING_ID}'
INPUT = {
    'title': 'Встреча группы',
    'roomId': 'b201',
    'date': shift_date(DEMO_DATE, 7),
    'startTime': '23:45',
    'endTime': '24:00',
}


async def _rooms(server):
    return (await server.get('/api/schedule?weekStart=' + week_start(DEMO_DATE))).json()['rooms']


async def test_only_owner_can_load_and_change_booking(server):
    other_user = await login(server, 'admin')
    rooms = await _rooms(server)
    for method in ['GET', 'PATCH']:
        payload = INPUT if method == 'PATCH' else None
        guest = await server.request(method, URL, cookies={}, json=payload)
        fresh = Server(server.app)  # отдельный клиент: cookie- jar не должен протекать между «браузерами»
        try:
            foreign = await fresh.request(method, URL, cookies=other_user, json=payload)
            missing = await fresh.request(method, '/api/me/bookings/missing', cookies=other_user, json=payload)
        finally:
            await fresh.aclose()
        assert guest.status_code == 401
        assert foreign.status_code == 404
        assert missing.status_code == 404
        assert foreign.json() == missing.json()

    cookies = await login(server)
    detail = await server.get(URL, cookies=cookies)
    assert detail.status_code == 200
    booking = detail.json()['booking']
    assert booking == {'id': BOOKING_ID, 'date': DEMO_DATE, 'roomId': 'a102',
                       'title': 'Подготовка к экзамену', 'startTime': '16:00',
                       'endTime': '17:30', 'status': 'pending'}
    assert detail.json()['rooms'] == rooms


async def test_invalid_edits_leave_stored_booking_unchanged(server):
    cookies = await login(server)
    before = await server.get(URL, cookies=cookies)
    invalid = [
        {},
        {**INPUT, 'title': '   '},
        {**INPUT, 'roomId': 'unknown'},
        {**INPUT, 'date': '2027-02-29'},
        {**INPUT, 'date': '2028-2-29'},
        {**INPUT, 'startTime': '00:00', 'endTime': '00:14'},
        {**INPUT, 'startTime': '00:15', 'endTime': '00:15'},
        {**INPUT, 'startTime': '00:16', 'endTime': '00:15'},
        {**INPUT, 'startTime': '24:00'},
        {**INPUT, 'startTime': '9:00'},
        {**INPUT, 'startTime': '00:60'},
        {**INPUT, 'endTime': '24:01'},
    ]
    for payload in invalid:
        response = await server.patch(URL, cookies=cookies, json=payload)
        assert response.status_code == 400, payload
    after = await server.get(URL, cookies=cookies)
    assert after.json() == before.json()

    payload = {**INPUT, 'date': '2028-02-29', 'startTime': '00:00', 'endTime': '00:15'}
    leap_day = await server.patch(URL, cookies=cookies, json=payload)
    assert leap_day.status_code == 200


async def test_moving_booking_updates_weeks_and_repeat_save_single_entry(server):
    cookies = await login(server)
    before = await server.get(URL, cookies=cookies)
    booking = before.json()['booking']
    updated = {**booking, **INPUT}
    for _ in range(2):
        saved = await server.patch(URL, cookies=cookies, json=INPUT)
        assert saved.status_code == 200
        assert saved.json() == updated

    detail = await server.get(URL, cookies=cookies)
    assert detail.json() == {'rooms': before.json()['rooms'], 'booking': updated}
    for date, expected in [[DEMO_DATE, []], [INPUT['date'], [updated]]]:
        weekly = await server.get(f'/api/me/bookings?weekStart={week_start(date)}', cookies=cookies)
        assert weekly.status_code == 200
        assert [item for item in weekly.json() if item['id'] == BOOKING_ID] == expected


async def test_confirmed_booking_is_readable_but_not_editable(fresh_app):
    from .conftest import Server
    from server.seed import seed_all
    app = fresh_app
    with app.state.Session() as db:
        seed_all(db)
        from server.app.models import Booking
        booking = db.get(Booking, BOOKING_ID)
        booking.status = 'confirmed'
        db.commit()
    srv = Server(app)

    cookies = await login(srv)
    detail = await srv.get(URL, cookies=cookies)
    assert detail.status_code == 200
    assert detail.json()['booking']['status'] == 'confirmed'
    save = await srv.patch(URL, cookies=cookies, json=INPUT)
    assert save.status_code == 409
    unchanged = await srv.get(URL, cookies=cookies)
    assert unchanged.json() == detail.json()