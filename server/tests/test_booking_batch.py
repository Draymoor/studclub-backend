# Перенос mocks/booking-batch.test.ts.
import pytest

from .conftest import DEMO_DATE, TEST_DATABASE_URL, Server, login, shift_date, week_start
from server.app.models import Event

URL = '/api/me/bookings'
NEXT_WEEK = shift_date(DEMO_DATE, 7)
SLOT = {'roomId': 'a101', 'date': DEMO_DATE, 'startTime': '09:15', 'endTime': '12:15'}
INPUT = {
    'requestId': 'test-request',
    'title': 'Встреча кафедры',
    'slots': [
        SLOT,
        {**SLOT, 'startTime': '10:30', 'endTime': '12:00'},
        {**SLOT, 'roomId': 'b202'},
        {**SLOT, 'date': NEXT_WEEK},
    ],
}


async def test_all_dates_bookings_and_submission_require_session(server):
    guest_list = await server.get(URL)
    guest_post = await server.post(URL, json=INPUT)
    assert guest_list.status_code == 401
    assert guest_post.status_code == 401

    for name, expected in [('anna', 2), ('ivan', 1), ('admin', 1)]:
        cookies = await login(server, name)
        listing = await server.get(URL, cookies=cookies)
        assert listing.status_code == 200
        body = listing.json()
        assert len(body['bookings']) == expected
        assert len(body['rooms']) == 4


async def test_each_slot_is_editable_pending_booking_in_its_week(server):
    cookies = await login(server)
    created = await server.post(URL, cookies=cookies, json=INPUT)
    assert created.status_code == 201
    bookings = created.json()['bookings']
    conflicts = created.json()['conflicts']
    assert len(bookings) == len(INPUT['slots'])
    assert len({booking['id'] for booking in bookings}) == len(bookings)
    import re
    for index, booking in enumerate(bookings):
        assert re.match(r'^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$', booking['id'], re.I)
        assert booking == {**INPUT['slots'][index], 'title': INPUT['title'],
                           'id': booking['id'], 'status': 'pending'}
    assert len(conflicts) == 1
    assert conflicts[0]['bookingId'] == bookings[0]['id']
    assert sorted(event['id'] for event in conflicts[0]['events']) == ['seminar', 'workshop']

    all_dates = await server.get(URL, cookies=cookies)
    all_bookings = all_dates.json()['bookings']
    for date in [DEMO_DATE, NEXT_WEEK]:
        weekly = await server.get(f'{URL}?weekStart={week_start(date)}', cookies=cookies)
        added = [booking for booking in weekly.json() if booking['title'] == INPUT['title']]
        expected = [booking for booking in bookings if booking['date'] == date]
        assert sorted(added, key=lambda item: item['id']) == sorted(expected, key=lambda item: item['id'])
        for booking in added:
            assert next(item for item in all_bookings if item['id'] == booking['id']) == booking

    first_id = bookings[0]['id']
    edited = await server.patch(f'{URL}/{first_id}', cookies=cookies,
                                json={**SLOT, 'title': 'Новое название'})
    assert edited.status_code == 200
    other = await server.get(f'{URL}/{bookings[1]["id"]}', cookies=cookies)
    assert other.json()['booking'] == bookings[1]


async def test_invalid_submissions_leave_bookings_unchanged_and_request_id_reusable(server):
    cookies = await login(server)
    before = await server.get(URL, cookies=cookies)
    for payload in [
        {}, {**INPUT, 'requestId': ' '}, {**INPUT, 'title': ''}, {**INPUT, 'slots': []},
        {**INPUT, 'slots': [SLOT, {**SLOT, 'roomId': 'missing'}]},
        {**INPUT, 'slots': [SLOT, {**SLOT, 'date': '2027-02-29'}]},
        {**INPUT, 'slots': [SLOT, {**SLOT, 'startTime': '23:50', 'endTime': '24:00'}]},
    ]:
        response = await server.post(URL, cookies=cookies, json=payload)
        assert response.status_code == 400, payload
    unchanged = await server.get(URL, cookies=cookies)
    assert unchanged.json() == before.json()

    corrected = await server.post(URL, cookies=cookies, json=INPUT)
    assert corrected.status_code == 201


async def test_retries_return_original_result_scoped_to_user(server):
    cookies = await login(server)
    first = await server.post(URL, cookies=cookies, json=INPUT)
    concurrent_retry = await server.post(URL, cookies=cookies, json=INPUT)
    assert first.status_code == 201
    assert concurrent_retry.status_code == 201
    assert concurrent_retry.json() == first.json()

    bookings = first.json()['bookings']
    edited = await server.patch(f'{URL}/{bookings[0]["id"]}', cookies=cookies,
                                json={**SLOT, 'title': 'Редакция'})
    assert edited.status_code == 200
    retry = await server.post(URL, cookies=cookies,
                              json={'slots': INPUT['slots'], 'title': INPUT['title'],
                                    'requestId': INPUT['requestId']})
    assert retry.status_code == 201
    assert retry.json() == first.json()

    changed = await server.post(URL, cookies=cookies, json={**INPUT, 'slots': [SLOT]})
    assert changed.status_code == 409
    all_bookings = await server.get(URL, cookies=cookies)
    assert len(all_bookings.json()['bookings']) == 2 + len(bookings)

    other_user = await login(server, 'ivan')
    independent = await server.post(URL, cookies=other_user, json=INPUT)
    assert independent.status_code == 201
    assert independent.json()['bookings'][0]['id'] != bookings[0]['id']


async def test_retries_are_scoped_to_server_instance(server, tmp_path):
    # request-identifiers хранятся в памяти процесса: после «рестарта» (свежая
    # копия БД) повторный запрос с тем же requestId обрабатывается заново.
    from server.app.main import create_app
    from server.seed import seed_all
    from .conftest import Server, clear_database
    cookies = await login(server)
    first = await server.post(URL, cookies=cookies, json=INPUT)
    assert first.status_code == 201
    bookings = first.json()['bookings']

    restarted_app = create_app(TEST_DATABASE_URL, create_tables=True)
    clear_database(restarted_app)
    with restarted_app.state.Session() as db:
        seed_all(db)
    restarted = Server(restarted_app)
    new_session = await login(restarted)
    after_restart = await restarted.post(URL, cookies=new_session, json=INPUT)
    assert after_restart.status_code == 201
    assert after_restart.json()['bookings'][0]['id'] != bookings[0]['id']