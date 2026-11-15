import pytest

from .conftest import DEMO_DATE, Server, login, publication_item, shift_date, week_start

ID = 'study-group'
ROUTE = '/api/organizer/bookings'
OWNER_URL = f'/api/me/bookings/{ID}'
ORIGINAL = {'title': 'Подготовка к экзамену', 'date': DEMO_DATE, 'roomId': 'a102',
            'startTime': '16:00', 'endTime': '17:30'}
PLACEMENT = {'date': shift_date(week_start(DEMO_DATE), 7), 'roomId': 'b201',
             'startTime': '22:30', 'endTime': '24:00'}
REQUEST = {'method': 'PATCH', 'url': f'{ROUTE}/{ID}/placement',
           'payload': {'original': ORIGINAL, 'placement': PLACEMENT}}


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def _inject(server, request, **overrides):
    payload = overrides.get('payload', request['payload'])
    url = overrides.get('url', request['url'])
    method = request['method']
    return await server.request(method, url, cookies=overrides.get('cookies'), json=payload)


async def test_only_organizer_can_move_pending_booking(server):
    guest = await _inject(server, REQUEST)
    assert guest.status_code == 401
    for name in ['anna', 'admin']:
        cookies = await login(server, name)
        forbidden = await _inject(server, REQUEST, cookies=cookies)
        assert forbidden.status_code == 403, name

    cookies = await login(server, 'ivan')
    missing = await _inject(server, REQUEST, cookies=cookies, url=f'{ROUTE}/missing/placement')
    assert missing.status_code == 404

    item = publication_item({'id': ID, **ORIGINAL})
    published = await server.post(f'{ROUTE}/publish', cookies=cookies,
                                  json={'requestId': 'accept', 'items': [item]})
    assert published.status_code == 200
    reviewed = await _inject(server, REQUEST, cookies=cookies)
    assert reviewed.status_code == 409


async def test_moving_across_weeks_updates_lists_and_preserves_schedule(server):
    anna = await login(server, 'anna')
    ivan = await login(server, 'ivan')
    weeks = [week_start(ORIGINAL['date']), week_start(PLACEMENT['date'])]

    async def read_shared_state():
        return [await _read(server, f'{ROUTE}/count', ivan)] + \
            [await _read(server, f'/api/schedule?weekStart={week}') for week in weeks]

    before = await read_shared_state()
    moved = {'id': ID, 'title': ORIGINAL['title'], **PLACEMENT, 'status': 'pending'}
    incoming = {**moved, 'applicantName': 'Анна Смирнова'}
    response = await _inject(server, REQUEST, cookies=ivan,
                             payload={'original': ORIGINAL,
                                      'placement': {**PLACEMENT, 'title': 'Новое название'}})
    assert response.status_code == 200
    assert response.json() == incoming

    repeated = await _inject(server, REQUEST, cookies=ivan)
    assert repeated.status_code == 409
    for week in weeks:
        query = f'?weekStart={week}'
        owned = await _read(server, '/api/me/bookings' + query, anna)
        pending = await _read(server, ROUTE + query, ivan)
        assert [item for item in owned if item['id'] == ID] == ([moved] if week == PLACEMENT['date'] else [])
        assert [item for item in pending if item['id'] == ID] == ([incoming] if week == PLACEMENT['date'] else [])
    after = await read_shared_state()
    assert after == before


async def test_invalid_input_and_stale_snapshots_leave_booking_intact(server):
    cookies = await login(server, 'ivan')
    anna = await login(server, 'anna')
    before = await _read(server, OWNER_URL, anna)
    for payload in [
        {'original': ORIGINAL}, {'placement': PLACEMENT},
        {'original': {**ORIGINAL, 'title': ''}, 'placement': PLACEMENT},
        *[{'original': ORIGINAL, 'placement': {**PLACEMENT, **change}} for change in
          [{'roomId': 'unknown'}, {'date': '2027-02-29'}, {'startTime': '23:50'}, {'endTime': '24:01'}]],
    ]:
        response = await _inject(server, REQUEST, cookies=cookies, payload=payload)
        assert response.status_code == 400, payload
    for change in [{'title': 'Встреча'}, {'date': PLACEMENT['date']}, {'roomId': 'a101'},
                   {'startTime': '16:30'}, {'endTime': '17:45'}]:
        response = await _inject(server, REQUEST, cookies=cookies,
                                 payload={'original': {**ORIGINAL, **change}, 'placement': PLACEMENT})
        assert response.status_code == 409, change

    unchanged = await _read(server, OWNER_URL, anna)
    assert unchanged == before

    renamed = {**ORIGINAL, 'title': 'Другое название'}
    updated = await server.patch(OWNER_URL, cookies=anna, json=renamed)
    assert updated.status_code == 200
    stale = await _inject(server, REQUEST, cookies=cookies)
    assert stale.status_code == 409
    after = await _read(server, OWNER_URL, anna)
    assert after['booking'] == {**before['booking'], **renamed}


async def test_two_competing_placements_preserve_winner(server):
    cookies = await login(server, 'ivan')
    anna = await login(server, 'anna')
    options = [PLACEMENT, {**PLACEMENT, 'roomId': 'b202'}]
    results = []
    for slot in options:
        results.append(await _inject(server, REQUEST, cookies=cookies,
                                     payload={'original': ORIGINAL, 'placement': slot}))
    assert sorted(result.status_code for result in results) == [200, 409]
    winner = next(index for index, result in enumerate(results) if result.status_code == 200)
    detail = await _read(server, OWNER_URL, anna)
    assert detail['booking'] == {'id': ID, 'title': ORIGINAL['title'], **options[winner], 'status': 'pending'}


async def test_moving_onto_public_event_blocks_publication(server):
    cookies = await login(server, 'ivan')
    overlap = {'date': DEMO_DATE, 'roomId': 'a101', 'startTime': '09:30', 'endTime': '10:00'}
    saved = await _inject(server, REQUEST, cookies=cookies,
                          payload={'original': ORIGINAL, 'placement': overlap})
    assert saved.status_code == 200
    item = {'id': ID, 'title': ORIGINAL['title'], **overlap}
    assert saved.json() == {**item, 'status': 'pending', 'applicantName': 'Анна Смирнова'}
    published = await server.post(f'{ROUTE}/publish', cookies=cookies,
                                  json={'requestId': 'overlap', 'items': [publication_item(item)]})
    assert published.status_code == 409