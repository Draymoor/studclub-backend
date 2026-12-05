import pytest

from .conftest import DEMO_DATE, login, publication_item, week_start

BOOKINGS_URL = '/api/me/bookings'
REVIEW_URL = '/api/organizer/bookings'
WEEK_QUERY = f'?weekStart={week_start(DEMO_DATE)}'
SLOT = {'roomId': 'a101', 'date': DEMO_DATE, 'startTime': '09:15', 'endTime': '12:15'}
INPUT = {'requestId': 'change-seminar', 'replacesEventId': 'seminar', 'title': 'Открытый семинар',
         'slots': [SLOT]}
SUBMIT = {'method': 'POST', 'url': BOOKINGS_URL, 'payload': INPUT}


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def test_change_request_enters_review_and_reports_conflicts(server):
    anna = await login(server)
    ivan = await login(server, 'admin')
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)

    response = await server.post(BOOKINGS_URL, cookies=anna, json=INPUT)
    assert response.status_code == 201
    bookings = response.json()['bookings']
    conflicts = response.json()['conflicts']
    assert len(bookings) == 1
    change = bookings[0]
    assert change['id'] != INPUT['replacesEventId']
    assert change['replacesEventId'] == INPUT['replacesEventId']
    assert change['status'] == 'pending'
    assert 'eventId' not in change
    assert publication_item(change)['original'] == {**SLOT, 'title': INPUT['title']}
    assert conflicts == [{'bookingId': change['id'],
                          'events': [event for event in schedule['events'] if event['id'] == 'workshop']}]

    own = await _read(server, BOOKINGS_URL, anna)
    assert next(item for item in own['bookings'] if item['id'] == change['id']) == change
    review = await _read(server, REVIEW_URL + WEEK_QUERY, ivan)
    assert next(item for item in review if item['id'] == change['id'])['replacesEventId'] == INPUT['replacesEventId']
    assert await _read(server, '/api/schedule' + WEEK_QUERY) == schedule


async def test_change_request_requires_session_and_ownership(server):
    guest = await server.post(BOOKINGS_URL, json=INPUT)
    assert guest.status_code == 401

    cookies = await login(server)
    before = await _read(server, BOOKINGS_URL, cookies)
    for replaces_event_id in ['meeting', 'lecture', 'missing']:
        response = await server.post(BOOKINGS_URL, cookies=cookies,
                                     json={**INPUT, 'replacesEventId': replaces_event_id})
        assert response.status_code == 404, replaces_event_id
    assert await _read(server, BOOKINGS_URL, cookies) == before


async def test_change_request_requires_one_slot_and_nonempty_id(server):
    cookies = await login(server)
    before = await _read(server, BOOKINGS_URL, cookies)
    for invalid in [
        {'replacesEventId': ''}, {'replacesEventId': ' '}, {'replacesEventId': None}, {'replacesEventId': 123},
        {'slots': []}, {'slots': [SLOT, {**SLOT, 'roomId': 'a102'}]},
        {'slots': [None]}, {'slots': ['строка']},
    ]:
        response = await server.post(BOOKINGS_URL, cookies=cookies, json={**INPUT, **invalid})
        assert response.status_code == 400, invalid
    assert await _read(server, BOOKINGS_URL, cookies) == before


@pytest.mark.parametrize('action', ['withdraw', 'reject'])
async def test_decision_closes_request_and_preserves_event(server, action):
    anna = await login(server)
    ivan = await login(server, 'admin')
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)

    created = await server.post(BOOKINGS_URL, cookies=anna, json=INPUT)
    assert created.status_code == 201
    change = created.json()['bookings'][0]
    original = publication_item(change)['original']
    route = BOOKINGS_URL if action == 'withdraw' else REVIEW_URL
    cookies = anna if action == 'withdraw' else ivan
    decision = await server.post(f'{route}/{change["id"]}/{action}', cookies=cookies,
                                 json={'original': original})
    assert decision.status_code == 200

    retry = await server.post(BOOKINGS_URL, cookies=anna, json=INPUT)
    assert retry.status_code == 201
    assert retry.json() == created.json()
    changed_target = await server.post(BOOKINGS_URL, cookies=anna,
                                       json={**INPUT, 'replacesEventId': 'workshop'})
    assert changed_target.status_code == 409

    history = await _read(server, BOOKINGS_URL, anna)
    status = 'cancelled' if action == 'withdraw' else 'rejected'
    assert [item for item in history['bookings'] if item.get('replacesEventId') == INPUT['replacesEventId']] == \
        [{**change, 'status': status}]
    review = await _read(server, REVIEW_URL + WEEK_QUERY, ivan)
    assert all(item['id'] != change['id'] for item in review)
    assert await _read(server, '/api/schedule' + WEEK_QUERY) == schedule