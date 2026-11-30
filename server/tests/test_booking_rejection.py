from .conftest import DEMO_DATE, login, publication_item, shift_date, week_start

ID = 'study-group'
ROUTE = '/api/organizer/bookings'
ORIGINAL = {'title': 'Подготовка к экзамену', 'date': DEMO_DATE, 'roomId': 'a102',
            'startTime': '16:00', 'endTime': '17:30'}
REQUEST = {'method': 'POST', 'url': f'{ROUTE}/{ID}/reject', 'payload': {'original': ORIGINAL}}
WEEK_QUERY = f'?weekStart={week_start(DEMO_DATE)}'


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def test_only_organizer_can_reject_booking(server):
    guest = await server.post(REQUEST['url'], json=REQUEST['payload'])
    assert guest.status_code == 401

    for name in ['admin', 'admin']:
        cookies = await login(server, name)
        forbidden = await server.post(REQUEST['url'], cookies=cookies, json=REQUEST['payload'])
        assert forbidden.status_code == 403, name

    cookies = await login(server, 'admin')
    missing = await server.post(f'{ROUTE}/missing/reject', cookies=cookies, json=REQUEST['payload'])
    assert missing.status_code == 404


async def test_rejection_removes_pending_and_keeps_in_owner_list(server):
    anna = await login(server, 'admin')
    ivan = await login(server, 'admin')
    before = await _read(server, ROUTE + WEEK_QUERY, ivan)
    count = await _read(server, ROUTE + '/count', ivan)
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)

    response = await server.post(REQUEST['url'], cookies=ivan, json=REQUEST['payload'])
    assert response.status_code == 200
    rejected = response.json()
    assert rejected['id'] == ID
    assert rejected['status'] == 'rejected'

    repeated = await server.post(REQUEST['url'], cookies=ivan, json=REQUEST['payload'])
    assert repeated.status_code == 409

    owned = await _read(server, '/api/me/bookings', anna)
    assert next(booking for booking in owned['bookings'] if booking['id'] == ID) == \
        {**ORIGINAL, 'id': ID, 'status': 'rejected'}
    after = await _read(server, ROUTE + WEEK_QUERY, ivan)
    assert after == [booking for booking in before if booking['id'] != ID]
    remaining = await _read(server, ROUTE + '/count', ivan)
    assert remaining['count'] == count['count'] - 1
    current_schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert current_schedule == schedule


async def test_invalid_and_stale_snapshots_leave_booking_pending(server):
    cookies = await login(server, 'admin')
    anna = await login(server, 'admin')
    for payload in [{}, {'original': {'title': ORIGINAL['title']}},
                    {'original': {**ORIGINAL, 'endTime': '24:01'}}]:
        response = await server.post(REQUEST['url'], cookies=cookies, json=payload)
        assert response.status_code == 400, payload

    for change in [{'title': 'Другой семинар'}, {'date': shift_date(DEMO_DATE, 1)},
                   {'roomId': 'a101'}, {'startTime': '16:15'}, {'endTime': '18:00'}]:
        response = await server.post(REQUEST['url'], cookies=cookies,
                                     json={'original': {**ORIGINAL, **change}})
        assert response.status_code == 409, change
    detail = await _read(server, f'/api/me/bookings/{ID}', anna)
    assert detail['booking'] == {**ORIGINAL, 'id': ID, 'status': 'pending'}


async def test_published_booking_survives_stale_rejection(server):
    cookies = await login(server, 'admin')
    anna = await login(server, 'admin')
    item = publication_item({'id': ID, **ORIGINAL})
    published = await server.post(f'{ROUTE}/publish', cookies=cookies,
                                  json={'requestId': 'publish-first', 'items': [item]})
    assert published.status_code == 200

    detail_url = f'/api/me/bookings/{ID}'
    before = await _read(server, detail_url, anna)
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    response = await server.post(REQUEST['url'], cookies=cookies, json=REQUEST['payload'])
    assert response.status_code == 409
    after = await _read(server, detail_url, anna)
    assert after == before
    current_schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert current_schedule == schedule