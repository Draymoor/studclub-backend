from .conftest import DEMO_DATE, login, week_start

ROUTE = '/api/organizer/events'
REQUEST = {'method': 'POST', 'url': ROUTE}
WEEK_QUERY = f'?weekStart={week_start(DEMO_DATE)}'
FIELDS = {'title': 'Вечерний семинар', 'date': DEMO_DATE, 'roomId': 'b201',
          'startTime': '23:45', 'endTime': '24:00'}
INPUT = {**FIELDS, 'requestId': 'create-seminar'}


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def test_only_organizer_can_create_public_event(server):
    guest = await server.post(ROUTE, json=INPUT)
    assert guest.status_code == 401

    for name in ['anna', 'admin']:
        cookies = await login(server, name)
        denied = await server.post(ROUTE, cookies=cookies, json=INPUT)
        assert denied.status_code == 403, name

    cookies = await login(server, 'ivan')
    created = await server.post(ROUTE, cookies=cookies, json=INPUT)
    assert created.status_code == 201
    event = created.json()
    assert event['id']
    assert event == {**FIELDS, 'id': event['id'], 'ownerId': 'ivan', 'responsible': 'Иван Соколов'}

    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert [item for item in schedule['events'] if item['id'] == event['id']] == [event]


async def test_assigning_event_over_pending_request_preserves_queues(server):
    organizer = await login(server, 'ivan')
    owner = await login(server)
    bookings = await _read(server, '/api/me/bookings', owner)
    organizer_bookings = await _read(server, '/api/me/bookings', organizer)
    queue_url = '/api/organizer/bookings' + WEEK_QUERY
    queue = await _read(server, queue_url, organizer)
    slot = {**FIELDS, 'roomId': 'a102', 'startTime': '16:00', 'endTime': '17:30'}
    response = await server.post(ROUTE, cookies=organizer,
                                 json={**slot, 'requestId': 'assign', 'responsibleId': 'anna'})
    assert response.status_code == 201
    event = response.json()
    assert event == {**slot, 'id': event['id'], 'ownerId': 'anna', 'responsible': 'Анна Смирнова'}

    assert await _read(server, '/api/me/bookings', owner) == bookings
    assert await _read(server, '/api/me/bookings', organizer) == organizer_bookings
    assert await _read(server, queue_url, organizer) == queue


async def test_invalid_data_and_occupied_slots_preserve_schedule(server):
    cookies = await login(server, 'ivan')
    url = '/api/schedule' + WEEK_QUERY
    before = await _read(server, url)
    for invalid in [
        {'requestId': ' '}, {'title': ''}, {'date': '2027-02-29'}, {'roomId': 'unknown'},
        {'responsibleId': 'unknown'}, {'responsibleId': 123}, {'responsibleId': None},
        {'startTime': '24:00'}, {'endTime': '24:01'}, {'startTime': '23:46'},
    ]:
        result = await server.post(ROUTE, cookies=cookies, json={**INPUT, **invalid})
        assert result.status_code == 400, invalid
    occupied = await server.post(ROUTE, cookies=cookies,
                                 json={**INPUT, 'roomId': 'a101', 'startTime': '10:15', 'endTime': '11:00'})
    assert occupied.status_code == 409
    after = await _read(server, url)
    assert after == before

    adjacent = await server.post(ROUTE, cookies=cookies,
                                 json={**INPUT, 'roomId': 'a101', 'startTime': '10:30', 'endTime': '12:00'})
    assert adjacent.status_code == 201


async def test_retries_return_original_event_without_undoing_changes(server):
    cookies = await login(server, 'ivan')
    create = {'cookies': cookies, 'json': INPUT}
    first = await server.post(ROUTE, cookies=cookies, json=INPUT)
    repeated = await server.post(ROUTE, cookies=cookies, json=INPUT)
    assert first.status_code == 201
    assert repeated.status_code == 201
    event = first.json()
    assert repeated.json() == event

    event_url = f'{ROUTE}/{event["id"]}'
    changes = {**FIELDS, 'title': 'Обновлённый семинар'}
    edit = await server.patch(event_url, cookies=cookies, json={'original': FIELDS, 'changes': changes})
    assert edit.status_code == 200
    retry = await server.post(ROUTE, cookies=cookies, json=INPUT)
    assert retry.status_code == 201
    assert retry.json() == event
    conflict = await server.post(ROUTE, cookies=cookies, json={**INPUT, 'title': 'Другое мероприятие'})
    assert conflict.status_code == 409

    cancel = await server.post(event_url + '/cancel', cookies=cookies, json={'original': changes})
    assert cancel.status_code == 200
    new_session = await login(server, 'ivan')
    after_cancel = await server.post(ROUTE, cookies=new_session, json=INPUT)
    assert after_cancel.status_code == 201
    assert after_cancel.json() == event
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert all(item['id'] != event['id'] and item['title'] != event['title'] for item in schedule['events'])