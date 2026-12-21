# Перенос mocks/server.test.ts (демо-данные на Sunday, January 3 in Moscow).
import pytest

from .conftest import TEST_DATABASE_URL, Server, login

WEEK_PREVIOUS = '2026-12-28'
WEEK_NEXT = '2027-01-04'
WEEK_LATER = '2027-01-11'


@pytest.fixture
async def frozen_server(fresh_app):
    # Сид с demoDate = 2027-01-03 (Sunday), как в server.test.ts.
    from server.seed import seed_all
    app = fresh_app
    with app.state.Session() as db:
        seed_all(db, '2027-01-03', '2027-01-04')
    srv = Server(app)
    yield srv
    await srv.aclose()


async def test_schedule_is_public_and_week_includes_sunday(frozen_server):
    url = f'/api/schedule?weekStart={WEEK_PREVIOUS}'
    response = await frozen_server.get(url)
    cookies = await login(frozen_server)
    signed_in = await frozen_server.get(url, cookies=cookies)

    assert response.status_code == 200
    assert signed_in.status_code == 200
    schedule = response.json()
    assert signed_in.json() == schedule
    assert sorted(schedule.keys()) == ['events', 'rooms']
    assert len(schedule['rooms']) == 4
    assert len(schedule['events']) == 5
    assert all(event['date'] == '2027-01-03' for event in schedule['events'])
    assert all(any(room['id'] == event['roomId'] for room in schedule['rooms']) for event in schedule['events'])


async def test_following_monday_belongs_to_new_week(frozen_server):
    cookies = await login(frozen_server)
    previous = await frozen_server.get(f'/api/me/bookings?weekStart={WEEK_PREVIOUS}', cookies=cookies)
    next_week = await frozen_server.get(f'/api/me/bookings?weekStart={WEEK_NEXT}', cookies=cookies)
    schedule = await frozen_server.get(f'/api/schedule?weekStart={WEEK_NEXT}')

    assert previous.status_code == 200
    assert next_week.status_code == 200
    assert schedule.status_code == 200
    monday_events = schedule.json()['events']
    sunday_bookings = previous.json()
    monday_bookings = next_week.json()
    assert [event['id'] for event in monday_events] == ['consultation']
    assert monday_events[0]['date'] == '2027-01-04'
    assert [booking['id'] for booking in sunday_bookings] == ['study-group']
    assert [booking['id'] for booking in monday_bookings] == ['late-project']
    assert monday_bookings[0]['date'] == '2027-01-04'
    assert monday_bookings[0]['endTime'] == '24:00'


async def test_empty_week_returns_rooms_and_empty_lists(frozen_server):
    cookies = await login(frozen_server)
    schedule = await frozen_server.get(f'/api/schedule?weekStart={WEEK_LATER}')
    bookings = await frozen_server.get(f'/api/me/bookings?weekStart={WEEK_LATER}', cookies=cookies)

    assert schedule.status_code == 200
    assert bookings.status_code == 200
    assert len(schedule.json()['rooms']) == 4
    assert schedule.json()['events'] == []
    assert bookings.json() == []


async def test_weekly_filters_accept_only_real_monday(frozen_server):
    cookies = await login(frozen_server)
    invalid = [
        '?date=2026-11-30', '?weekStart=2026-11-30&extra=1', '?weekStart=', '?weekStart=invalid',
        '?weekStart=2026-2-02', '?weekStart=2026-02-30', '?weekStart=2026-13-01', '?weekStart=2026-11-29',
        '?weekStart=2026-11-30T00:00:00', '?weekStart=2026-11-30&weekStart=2026-12-07',
    ]
    for path in ['/api/schedule', '/api/me/bookings']:
        for query in invalid:
            url = path + query
            response = await frozen_server.get(url, cookies=cookies)
            assert response.status_code == 400, url

        leap_day = await frozen_server.get(path + '?weekStart=2016-02-29', cookies=cookies)
        assert leap_day.status_code == 200

    missing_week = await frozen_server.get('/api/schedule')
    assert missing_week.status_code == 400