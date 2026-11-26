import pytest

from .conftest import DEMO_DATE, login, publication_item, week_start

OWNER_BOOKING = {'id': 'study-group', 'date': DEMO_DATE, 'roomId': 'a102',
                 'title': 'Подготовка к экзамену', 'startTime': '16:00',
                 'endTime': '17:30', 'status': 'pending'}
ORIGINAL = {key: OWNER_BOOKING[key] for key in ('title', 'date', 'roomId', 'startTime', 'endTime')}
DETAIL_URL = f'/api/me/bookings/{OWNER_BOOKING["id"]}'
WITHDRAW = {'method': 'POST', 'url': DETAIL_URL + '/withdraw', 'payload': {'original': ORIGINAL}}
INCOMING = '/api/organizer/bookings'
WEEK_QUERY = f'?weekStart={week_start(DEMO_DATE)}'


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def test_only_owner_can_withdraw(server):
    guest = await server.post(WITHDRAW['url'], json=WITHDRAW['payload'])
    assert guest.status_code == 401

    organizer = await login(server, 'admin')
    foreign = await server.post(WITHDRAW['url'], cookies=organizer, json=WITHDRAW['payload'])
    missing = await server.post('/api/me/bookings/missing/withdraw', cookies=organizer,
                                json=WITHDRAW['payload'])
    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json() == missing.json()

    anna = await login(server)
    detail = await _read(server, DETAIL_URL, anna)
    assert detail['booking'] == OWNER_BOOKING


async def test_withdrawal_removes_pending_from_review(server):
    anna = await login(server)
    organizer = await login(server, 'admin')
    before = await _read(server, INCOMING + WEEK_QUERY, organizer)
    count = await _read(server, INCOMING + '/count', organizer)

    cancelled = {**OWNER_BOOKING, 'status': 'cancelled'}
    result = await server.post(WITHDRAW['url'], cookies=anna, json=WITHDRAW['payload'])
    assert result.status_code == 200
    assert result.json() == cancelled
    repeated = await server.post(WITHDRAW['url'], cookies=anna, json=WITHDRAW['payload'])
    assert repeated.status_code == 409

    history = await _read(server, '/api/me/bookings', anna)
    assert next(item for item in history['bookings'] if item['id'] == OWNER_BOOKING['id']) == cancelled
    remaining = await _read(server, INCOMING + WEEK_QUERY, organizer)
    assert remaining == [item for item in before if item['id'] != OWNER_BOOKING['id']]
    after = await _read(server, INCOMING + '/count', organizer)
    assert after['count'] == count['count'] - 1


async def test_invalid_and_outdated_snapshots_leave_pending(server):
    cookies = await login(server)
    invalid = await server.post(WITHDRAW['url'], cookies=cookies, json={})
    assert invalid.status_code == 400

    stale = await server.post(WITHDRAW['url'], cookies=cookies,
                              json={'original': {**ORIGINAL, 'roomId': 'b201'}})
    assert stale.status_code == 409
    detail = await _read(server, DETAIL_URL, cookies)
    assert detail['booking'] == OWNER_BOOKING


@pytest.mark.parametrize('status', ['confirmed', 'rejected'])
async def test_withdrawal_preserves_decided_booking(server, status):
    anna = await login(server)
    cookies = await login(server, 'admin')
    if status == 'confirmed':
        decision = {'url': INCOMING + '/publish',
                    'payload': {'requestId': 'publish-first',
                                'items': [publication_item(OWNER_BOOKING)]}}
    else:
        decision = {'url': f'{INCOMING}/{OWNER_BOOKING["id"]}/reject', 'payload': {'original': ORIGINAL}}
    reviewed = await server.post(decision['url'], cookies=cookies, json=decision['payload'])
    assert reviewed.status_code == 200

    before = await _read(server, DETAIL_URL, anna)
    assert before['booking']['status'] == status
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    result = await server.post(WITHDRAW['url'], cookies=anna, json=WITHDRAW['payload'])
    assert result.status_code == 409

    after = await _read(server, DETAIL_URL, anna)
    assert after == before
    current_schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert current_schedule == schedule