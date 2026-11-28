import pytest

from .conftest import DEMO_DATE, Server, login, publication_item, shift_date, week_start

ROUTE = '/api/organizer/events'
LECTURE = {'id': 'lecture', 'date': DEMO_DATE, 'roomId': 'a102', 'title': 'Введение в программирование',
           'startTime': '09:30', 'endTime': '11:00', 'ownerId': None, 'responsible': 'Михаил Петров'}
WEEK_QUERY = f'?weekStart={week_start(DEMO_DATE)}'


def fields(event):
    return {key: event[key] for key in ('title', 'date', 'roomId', 'startTime', 'endTime')}


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def _publish_study_group(server):
    anna = await login(server)
    ivan = await login(server, 'admin')
    booking_url = '/api/me/bookings/study-group'
    booking = (await _read(server, booking_url, anna))['booking']
    item = publication_item(booking)
    published = await server.post('/api/organizer/bookings/publish', cookies=ivan,
                                  json={'requestId': 'publish-study-group', 'items': [item]})
    assert published.status_code == 200
    confirmed = (await _read(server, booking_url, anna))['booking']
    events = (await _read(server, '/api/schedule' + WEEK_QUERY))['events']
    event = next(item for item in events if item['id'] == confirmed['eventId'])
    assert event
    request = {'method': 'PATCH', 'url': f'{ROUTE}/{event["id"]}', 'cookies': ivan}
    return {'server': server, 'request': request, 'event': event, 'original': item['original'],
            'confirmed': confirmed, 'admin': anna, 'bookingUrl': booking_url}


async def test_editing_requires_organizer_and_existing_event(server):
    original = fields(LECTURE)
    payload = {'original': original, 'changes': {**original, 'title': 'Новое название'}}
    guest = await server.patch(f'{ROUTE}/{LECTURE["id"]}', json=payload)
    assert guest.status_code == 401

    for name in ['admin', 'admin']:
        cookies = await login(server, name)
        denied = await server.patch(f'{ROUTE}/{LECTURE["id"]}', cookies=cookies, json=payload)
        assert denied.status_code == 403, name
    cookies = await login(server, 'admin')
    missing = await server.patch(f'{ROUTE}/missing', cookies=cookies, json=payload)
    assert missing.status_code == 404
    for bad_changes in [{'original': {'title': original['title']}, 'changes': {**original, 'title': 'X'}},
                        {'original': original, 'changes': {'title': ''}}]:
        invalid = await server.patch(f'{ROUTE}/{LECTURE["id"]}', cookies=cookies, json=bad_changes)
        assert invalid.status_code == 400, bad_changes


async def test_standalone_event_can_be_renamed_moved_or_over_pending(server):
    cookies = await login(server, 'admin')
    request = {'method': 'PATCH', 'url': f'{ROUTE}/{LECTURE["id"]}', 'cookies': cookies}
    original = fields(LECTURE)
    for change in [
        {'title': 'Открытая лекция'},
        {'roomId': 'a101', 'startTime': '10:30', 'endTime': '12:00'},
        {'roomId': 'a102', 'startTime': '16:00', 'endTime': '17:30'},
    ]:
        changes = {**original, **change}
        response = await server.patch(request['url'], cookies=cookies,
                                      json={'original': original, 'changes': changes})
        assert response.status_code == 200
        assert response.json() == {**LECTURE, **changes}
        original = changes
    schedule = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert [event for event in schedule['events'] if event['id'] == LECTURE['id']] == \
        [{**LECTURE, **original}]


async def test_invalid_stale_and_overlapping_edits_preserve_event(server):
    state = await _publish_study_group(server)
    server_, request = state['server'], state['request']
    original, anna, booking_url, confirmed = state['original'], state['admin'], state['bookingUrl'], state['confirmed']
    before = await _read(server_, '/api/schedule' + WEEK_QUERY)
    changes = {**original, 'title': 'Практическое занятие'}
    for payload in [
        {'original': original}, {'changes': changes}, {'original': {'title': 'Снимок'}, 'changes': changes},
        *[{'original': original, 'changes': {**changes, **change}} for change in
          [{'title': ' '}, {'roomId': 'missing'}, {'date': '2027-02-29'}, {'endTime': '16:10'}, {'endTime': '24:01'}]],
    ]:
        result = await server_.patch(request['url'], cookies=request['cookies'], json=payload)
        assert result.status_code == 400, payload

    for change in [
        {'title': 'Встреча'}, {'date': shift_date(original['date'], 1)}, {'roomId': 'b201'},
        {'startTime': '16:15'}, {'endTime': '17:45'},
    ]:
        stale = await server_.patch(request['url'], cookies=request['cookies'],
                                    json={'original': {**original, **change}, 'changes': changes})
        assert stale.status_code == 409, change
    conflict = await server_.patch(request['url'], cookies=request['cookies'],
                                   json={'original': original,
                                         'changes': {**changes, 'startTime': '10:45', 'endTime': '11:15'}})
    assert conflict.status_code == 409

    after = await _read(server_, '/api/schedule' + WEEK_QUERY)
    detail = await _read(server_, booking_url, anna)
    assert after == before
    assert detail['booking'] == confirmed


async def test_concurrent_moves_keep_one_event_at_winning_interval(server):
    state = await _publish_study_group(server)
    server_, request = state['server'], state['request']
    original, event, confirmed, anna = state['original'], state['event'], state['confirmed'], state['admin']
    date = shift_date(original['date'], 7)
    changes = {'title': 'Вечерняя практика', 'date': date, 'roomId': 'b202',
               'startTime': '23:45', 'endTime': '24:00'}
    alternatives = [changes, {**changes, 'roomId': 'b201'}]
    results = []
    for alternative in alternatives:
        results.append(await server_.patch(request['url'], cookies=request['cookies'],
                                           json={'original': original, 'changes': alternative}))
    assert sorted(result.status_code for result in results) == [200, 409]
    winner = next(index for index, result in enumerate(results) if result.status_code == 200)
    updated_event = {**event, **alternatives[winner]}
    updated_booking = {**confirmed, **alternatives[winner]}
    assert results[winner].json() == updated_event

    new_week_query = f'?weekStart={week_start(date)}'
    for query in [WEEK_QUERY, new_week_query]:
        schedule = await _read(server_, '/api/schedule' + query)
        bookings = await _read(server_, '/api/me/bookings' + query, anna)
        assert [item for item in schedule['events'] if item['id'] == event['id']] == \
            ([updated_event] if query == new_week_query else [])
        assert [item for item in bookings if item['id'] == confirmed['id']] == \
            ([updated_booking] if query == new_week_query else [])


async def test_only_organizer_can_cancel_standalone_event(server):
    request = {'method': 'POST', 'url': f'{ROUTE}/{LECTURE["id"]}/cancel',
               'payload': {'original': fields(LECTURE)}}
    guest = await server.post(request['url'], json=request['payload'])
    assert guest.status_code == 401
    for name in ['admin', 'admin']:
        cookies = await login(server, name)
        forbidden = await server.post(request['url'], cookies=cookies, json=request['payload'])
        assert forbidden.status_code == 403, name

    cookies = await login(server, 'admin')
    before = await _read(server, '/api/schedule' + WEEK_QUERY)
    cancelled = await server.post(request['url'], cookies=cookies, json=request['payload'])
    assert cancelled.status_code == 200
    assert cancelled.json() == {'id': LECTURE['id']}

    missing = await server.post(request['url'], cookies=cookies, json=request['payload'])
    assert missing.status_code == 404
    after = await _read(server, '/api/schedule' + WEEK_QUERY)
    assert after['events'] == [item for item in before['events'] if item['id'] != LECTURE['id']]


async def test_cancellation_rejects_invalid_and_outdated_snapshots(server):
    state = await _publish_study_group(server)
    server_, request = state['server'], state['request']
    event, original, confirmed, anna, booking_url = state['event'], state['original'], state['confirmed'], state['admin'], state['bookingUrl']
    cancel = {'method': 'POST', 'url': request['url'] + '/cancel', 'cookies': request['cookies']}

    invalid = await server_.post(cancel['url'], cookies=cancel['cookies'],
                                 json={'original': {'title': original['title']}})
    assert invalid.status_code == 400

    changes = {**original, 'title': 'Встреча перед экзаменом'}
    edit = await server_.patch(request['url'], cookies=request['cookies'],
                               json={'original': original, 'changes': changes})
    assert edit.status_code == 200
    stale = await server_.post(cancel['url'], cookies=cancel['cookies'], json={'original': original})
    assert stale.status_code == 409

    schedule = await _read(server_, '/api/schedule' + WEEK_QUERY)
    detail = await _read(server_, booking_url, anna)
    assert next(item for item in schedule['events'] if item['id'] == event['id']) == {**event, **changes}
    assert detail['booking'] == {**confirmed, **changes}


async def test_competing_cancellations_release_slot_once(server):
    state = await _publish_study_group(server)
    server_, request = state['server'], state['request']
    event, original, confirmed, anna, booking_url = state['event'], state['original'], state['confirmed'], state['admin'], state['bookingUrl']
    cancel = {'method': 'POST', 'url': request['url'] + '/cancel', 'cookies': request['cookies'],
              'payload': {'original': original}}
    results = [await server_.post(cancel['url'], cookies=cancel['cookies'], json=cancel['payload'])
               for _ in range(2)]
    assert sorted(result.status_code for result in results) == [200, 404]

    schedule = await _read(server_, '/api/schedule' + WEEK_QUERY)
    assert not any(item['id'] == event['id'] for item in schedule['events'])
    expected = {'id': confirmed['id'], **original, 'status': 'cancelled'}
    detail = await _read(server_, booking_url, anna)
    listing = await _read(server_, '/api/me/bookings', anna)
    week = await _read(server_, '/api/me/bookings' + WEEK_QUERY, anna)
    assert detail['booking'] == expected
    assert [item for item in listing['bookings'] if item['id'] == confirmed['id']] == [expected]
    assert [item for item in week if item['id'] == confirmed['id']] == [expected]

    reused = await server_.patch(f'{ROUTE}/{LECTURE["id"]}', cookies=request['cookies'],
                                 json={'original': fields(LECTURE), 'changes': original})
    assert reused.status_code == 200