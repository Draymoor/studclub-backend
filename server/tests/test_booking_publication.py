from .conftest import DEMO_DATE, TOMORROW, login, publication_item, week_start

ROUTE = '/api/organizer/bookings/publish'
WEEK_QUERY = f'?weekStart={week_start(DEMO_DATE)}'

STUDY = publication_item({'id': 'study-group', 'date': DEMO_DATE, 'roomId': 'a102',
                          'title': 'Подготовка к экзамену', 'startTime': '16:00', 'endTime': '17:30'})
PRESENTATION = publication_item({'id': 'presentation', 'date': DEMO_DATE, 'roomId': 'b202',
                                 'title': 'Подготовка к выступлению', 'startTime': '18:00',
                                 'endTime': '19:00'})
NEXT_DAY = publication_item({'id': 'late-project', 'date': TOMORROW,
                             'roomId': 'b201', 'title': 'Работа над проектом',
                             'startTime': '22:00', 'endTime': '24:00'})
MOVED_STUDY = {**STUDY, 'placement': {**STUDY['placement'], 'roomId': 'b201',
                                      'startTime': '22:30', 'endTime': '24:00'}}
INPUT = {'requestId': 'publish-test', 'items': [MOVED_STUDY, PRESENTATION]}
REQUEST = {'method': 'POST', 'url': ROUTE, 'payload': INPUT}


async def _read_state(server, cookies):
    schedule = await server.get('/api/schedule' + WEEK_QUERY)
    incoming = await server.get('/api/organizer/bookings' + WEEK_QUERY, cookies=cookies)
    count = await server.get('/api/organizer/bookings/count', cookies=cookies)
    assert schedule.status_code == 200
    assert incoming.status_code == 200
    assert count.status_code == 200
    return {
        'events': schedule.json()['events'],
        'pending': incoming.json(),
        'count': count.json()['count'],
    }


async def test_only_organizer_can_publish(server):
    guest = await server.post(ROUTE, json=INPUT)
    assert guest.status_code == 401

    for name in ['admin', 'admin']:
        cookies = await login(server, name)
        forbidden = await server.post(ROUTE, cookies=cookies, json=INPUT)
        assert forbidden.status_code == 403, name


async def test_publishing_links_bookings_to_events(server):
    anna = await login(server, 'admin')
    ivan = await login(server, 'admin')
    before = await _read_state(server, ivan)

    published = await server.post(ROUTE, cookies=ivan, json=INPUT)
    assert published.status_code == 200
    assert published.json() == {'publishedCount': 2, 'affectedWeeks': [week_start(DEMO_DATE)]}

    other_session = await login(server, 'admin')
    retry = await server.post(ROUTE, cookies=other_session, json=INPUT)
    assert retry.status_code == 200
    assert retry.json() == published.json()

    after = await _read_state(server, other_session)
    assert after['count'] == before['count'] - 2
    assert after['pending'] == [booking for booking in before['pending']
                                if not any(item['id'] == booking['id'] for item in INPUT['items'])]
    added = [event for event in after['events']
             if not any(original['id'] == event['id'] for original in before['events'])]
    assert len(after['events']) == len(before['events']) + 2
    assert len({event['id'] for event in added}) == 2

    for item, owner_id, responsible, cookies in [
        (MOVED_STUDY, 'admin', 'Draymoor', anna), (PRESENTATION, 'admin', 'Draymoor', other_session),
    ]:
        detail = await server.get(f'/api/me/bookings/{item["id"]}', cookies=cookies)
        assert detail.status_code == 200
        booking = detail.json()['booking']
        event = next((event for event in added if event['id'] == booking['eventId']), None)
        assert event
        assert event['id'] != item['id']
        fields = {'title': item['original']['title'], **item['placement']}
        assert event == {**fields, 'id': event['id'], 'ownerId': owner_id, 'responsible': responsible}
        assert booking == {**fields, 'id': item['id'], 'status': 'confirmed', 'eventId': event['id']}

    for payload in [{**INPUT, 'items': [STUDY, PRESENTATION]}, {**INPUT, 'requestId': 'new-publication'}]:
        invalid_retry = await server.post(ROUTE, cookies=other_session, json=payload)
        assert invalid_retry.status_code == 409
    unchanged = await _read_state(server, other_session)
    assert unchanged == after


async def test_invalid_input_and_stale_snapshots_leave_batch_pending(server):
    cookies = await login(server, 'admin')
    before = await _read_state(server, cookies)
    for payload in [
        {}, {**INPUT, 'requestId': ' '}, {**INPUT, 'items': []}, {**INPUT, 'items': [STUDY, STUDY]},
        {**INPUT, 'items': [STUDY, NEXT_DAY]}, {**INPUT, 'items': [{'id': STUDY['id'], 'original': STUDY['original']}]},
        {**INPUT, 'items': [{'id': STUDY['id'], 'placement': STUDY['placement']}]},
        *[{'requestId': 'publish-test', 'items': [{**STUDY, 'placement': {**STUDY['placement'], **change}}]}
          for change in [{'roomId': 'missing'}, {'date': NEXT_DAY['original']['date']},
                         {'endTime': '16:10'}, {'endTime': '24:01'}]],
    ]:
        response = await server.post(ROUTE, cookies=cookies, json=payload)
        assert response.status_code == 400, payload

    for changes in [
        {'title': 'Другое название'}, {'roomId': 'a101'}, {'date': NEXT_DAY['original']['date']},
        {'startTime': '18:15'}, {'endTime': '19:30'},
    ]:
        original = {**PRESENTATION['original'], **changes}
        placement = {**PRESENTATION['placement'], 'date': original['date']}
        payload = {'requestId': 'publish-test',
                   'items': [{'id': PRESENTATION['id'], 'original': original, 'placement': placement}]}
        response = await server.post(ROUTE, cookies=cookies, json=payload)
        assert response.status_code == 409, changes

    for stale in [
        {**PRESENTATION, 'id': 'missing'},
        {**PRESENTATION, 'original': {**PRESENTATION['original'], 'title': 'Прежнее название'}},
    ]:
        response = await server.post(ROUTE, cookies=cookies,
                                     json={'requestId': 'publish-test', 'items': [MOVED_STUDY, stale]})
        assert response.status_code == 409

    unchanged = await _read_state(server, cookies)
    assert unchanged == before
    corrected = await server.post(ROUTE, cookies=cookies, json=INPUT)
    assert corrected.status_code == 200


async def test_public_and_batch_overlaps_reject_all_but_adjacent_publish(server):
    anna = await login(server, 'admin')
    cookies = await login(server, 'admin')
    slots = [['10:30', '11:30'], ['11:30', '12:00'], ['11:00', '11:45'], ['09:30', '10:00']]
    slots = [{'date': DEMO_DATE, 'roomId': 'a101', 'startTime': start, 'endTime': end}
             for start, end in slots]
    created = await server.post('/api/me/bookings', cookies=anna,
                                json={'requestId': 'slots', 'title': 'Встреча', 'slots': slots})
    assert created.status_code == 201
    first, adjacent, overlaps_first, overlaps_seminar = [publication_item(booking)
                                                         for booking in created.json()['bookings']]
    before = await _read_state(server, cookies)
    for items in [
        [first, {**adjacent, 'placement': overlaps_seminar['placement']}],
        [first, {**adjacent, 'placement': overlaps_first['placement']}],
        [{**first, 'placement': adjacent['placement']}, adjacent],
    ]:
        response = await server.post(ROUTE, cookies=cookies, json={'requestId': 'publish-test', 'items': items})
        assert response.status_code == 409
    unchanged = await _read_state(server, cookies)
    assert unchanged == before

    moved = {**overlaps_seminar, 'placement': adjacent['placement']}
    accepted = await server.post(ROUTE, cookies=cookies,
                                 json={'requestId': 'publish-test', 'items': [first, moved]})
    assert accepted.status_code == 200
    assert accepted.json() == {'publishedCount': 2, 'affectedWeeks': [week_start(DEMO_DATE)]}

    after = await _read_state(server, cookies)
    assert after['pending'] == [booking for booking in before['pending']
                                if booking['id'] != first['id'] and booking['id'] != moved['id']]

    later = await server.post(ROUTE, cookies=cookies,
                              json={'requestId': 'later', 'items': [overlaps_first]})
    assert later.status_code == 409

    new_booking = await server.post('/api/me/bookings', cookies=anna,
                                    json={'requestId': 'later-booking', 'title': 'Проверка',
                                          'slots': [slots[0]]})
    assert new_booking.status_code == 201
    conflicts = new_booking.json()['conflicts']
    assert len(conflicts) == 1
    assert [event['title'] for event in conflicts[0]['events']] == ['Встреча']