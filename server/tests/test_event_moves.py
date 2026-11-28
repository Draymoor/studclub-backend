from .conftest import DEMO_DATE, login, publication_item, shift_date, week_start

REQUEST = {'method': 'POST', 'url': '/api/organizer/events/move'}
LECTURE = {'id': 'lecture', 'date': DEMO_DATE, 'roomId': 'a102', 'title': 'Введение в программирование',
           'startTime': '09:30', 'endTime': '11:00', 'ownerId': None, 'responsible': 'Михаил Петров'}
LECTURE_ITEM = publication_item(LECTURE)
CONSULTATION = {'id': 'consultation', 'date': shift_date(DEMO_DATE, 1), 'roomId': 'a102',
                'title': 'Консультация по курсовым работам', 'startTime': '10:00',
                'endTime': '11:30', 'ownerId': None, 'responsible': 'Михаил Петров'}
STUDY = publication_item({'id': 'study-group', 'date': DEMO_DATE, 'roomId': 'a102',
                          'title': 'Подготовка к экзамену', 'startTime': '16:00', 'endTime': '17:30'})
PRESENTATION = publication_item({'id': 'presentation', 'date': DEMO_DATE, 'roomId': 'b202',
                                 'title': 'Подготовка к выступлению', 'startTime': '18:00',
                                 'endTime': '19:00'})


async def _read(server, url, cookies=None):
    response = await server.get(url, cookies=cookies)
    assert response.status_code == 200, url
    return response.json()


async def _schedule(server, date=DEMO_DATE):
    return await _read(server, f'/api/schedule?weekStart={week_start(date)}')


async def _published_pair(server):
    anna = await login(server)
    ivan = await login(server, 'admin')
    items = [STUDY, {**PRESENTATION, 'placement': {**STUDY['placement'], 'roomId': 'b202'}}]
    published = await server.post('/api/organizer/bookings/publish', cookies=ivan,
                                  json={'requestId': 'publish', 'items': items})
    assert published.status_code == 200

    async def read_state():
        events = (await _schedule(server))['events']
        first = (await _read(server, f'/api/me/bookings/{STUDY["id"]}', anna))['booking']
        second = (await _read(server, f'/api/me/bookings/{PRESENTATION["id"]}', ivan))['booking']
        return {'events': events, 'first': first, 'second': second}

    before = await read_state()
    first = publication_item(next(event for event in before['events'] if event['id'] == before['first']['eventId']))
    second = publication_item(next(event for event in before['events'] if event['id'] == before['second']['eventId']))
    return {'server': server, 'admin': ivan, 'before': before, 'readState': read_state,
            'first': first, 'second': second}


async def test_only_organizer_can_submit_moves(server):
    item = {**LECTURE_ITEM, 'placement': {**LECTURE_ITEM['placement'], 'roomId': 'b202'}}
    payload = {'requestId': 'move', 'items': [item]}
    guest = await server.post(REQUEST['url'], json=payload)
    assert guest.status_code == 401
    for name in ['admin', 'admin']:
        cookies = await login(server, name)
        denied = await server.post(REQUEST['url'], cookies=cookies, json=payload)
        assert denied.status_code == 403, name

    before = await _schedule(server)
    cookies = await login(server, 'admin')
    for invalid in [
        {}, {**payload, 'requestId': ' '}, {**payload, 'items': []}, {**payload, 'items': [item, item]},
        {**payload, 'items': [{**item, 'id': ' '}], 'status_code': 400}, {**payload, 'items': ['строка']},
        {**payload, 'items': [{'id': 'unknown', 'original': item['original'], 'placement': item['placement']}],
         'status_code': 404},
        {**payload, 'items': [{'id': item['id'], 'original': item['original']}]},
        {**payload, 'items': [{'id': item['id'], 'placement': item['placement']}]},
        *[{'requestId': 'move', 'items': [{**item, 'placement': {**item['placement'], **change}}]}
          for change in [{'roomId': 'missing'}, {'date': '2027-02-29'}, {'startTime': '24:00'},
                         {'endTime': '09:40'}, {'endTime': '24:01'}]],
    ]:
        expected = invalid.pop('status_code', 400)
        response = await server.post(REQUEST['url'], cookies=cookies, json=invalid)
        assert response.status_code == expected, invalid

    after = await _schedule(server)
    assert after == before

async def test_events_swap_occupied_rooms(server):
    state = await _published_pair(server)
    ivan, before, read_state = state['admin'], state['before'], state['readState']
    first, second = state['first'], state['second']
    items = [{**first, 'placement': second['placement']}, {**second, 'placement': first['placement']}]
    response = await server.post(REQUEST['url'], cookies=ivan, json={'requestId': 'swap', 'items': items})
    assert response.status_code == 200
    assert response.json() == {'movedCount': 2}

    after = await read_state()
    for item in items:
        original = next(event for event in before['events'] if event['id'] == item['id'])
        assert [event for event in after['events'] if event['id'] == item['id']] == \
            [{**original, **item['placement']}]
    assert after['first'] == {**before['first'], **second['placement']}
    assert after['second'] == {**before['second'], **first['placement']}


async def test_missing_stale_or_conflicting_event_leaves_everything(server):
    state = await _published_pair(server)
    ivan, before, read_state = state['admin'], state['before'], state['readState']
    first, second = state['first'], state['second']
    move_first = {**first, 'placement': {**first['placement'], 'roomId': 'b201'}}
    conflicts = [
        {**second, 'placement': LECTURE_ITEM['placement']},
        {**second, 'placement': {**move_first['placement'], 'startTime': '17:15', 'endTime': '18:45'}},
        *[{'id': second['id'], 'original': {**second['original'], **change}, 'placement': second['placement']}
          for change in [{'title': 'Старое название'}, {'roomId': 'a101'},
                         {'date': shift_date(DEMO_DATE, 1)}, {'startTime': '16:15'}, {'endTime': '17:45'}]],
    ]
    for other in [{**second, 'id': 'missing'}, *conflicts]:
        payload = {'requestId': 'move', 'items': [move_first, other]}
        response = await server.post(REQUEST['url'], cookies=ivan, json=payload)
        assert response.status_code == (404 if other['id'] == 'missing' else 409), other
        actual = await read_state()
        assert actual == before

    corrected = await server.post(REQUEST['url'], cookies=ivan,
                                  json={'requestId': 'move', 'items': [move_first]})
    assert corrected.status_code == 200


async def test_batch_moves_standalone_events_across_weeks(server):
    cookies = await login(server, 'admin')
    later_date = shift_date(DEMO_DATE, 7)
    changes = {**publication_item(CONSULTATION)['original'], 'date': later_date}
    edited = await server.patch(f'/api/organizer/events/{CONSULTATION["id"]}', cookies=cookies,
                                json={'original': publication_item(CONSULTATION)['original'], 'changes': changes})
    assert edited.status_code == 200

    later_item = publication_item({**CONSULTATION, **changes})
    first_slot = {**LECTURE_ITEM['placement'], 'roomId': 'a101', 'startTime': '10:30', 'endTime': '12:00'}
    second_slot = {**later_item['placement'], 'startTime': '22:30', 'endTime': '24:00'}
    items = [{**LECTURE_ITEM, 'placement': first_slot}, {**later_item, 'placement': second_slot}]
    response = await server.post(REQUEST['url'], cookies=cookies, json={'requestId': 'weeks', 'items': items})
    assert response.status_code == 200
    assert response.json() == {'movedCount': 2}

    for event, slot in [(LECTURE, first_slot), (CONSULTATION, second_slot)]:
        week = await _schedule(server, slot['date'])
        assert [item for item in week['events'] if item['id'] == event['id']] == [{**event, **slot}]


async def test_pending_booking_allows_move_and_retries_preserve_change(server):
    cookies = await login(server, 'admin')
    placement = STUDY['placement']
    payload = {'requestId': 'first', 'items': [{**LECTURE_ITEM, 'placement': placement}]}
    results = [await server.post(REQUEST['url'], cookies=cookies, json=payload) for _ in range(2)]
    for result in results:
        assert result.status_code == 200
        assert result.json() == {'movedCount': 1}

    current = publication_item({**LECTURE, **placement})
    restored = await server.post(REQUEST['url'], cookies=cookies,
                                 json={'requestId': 'restore',
                                       'items': [{**current, 'placement': LECTURE_ITEM['placement']}]})
    assert restored.status_code == 200

    next_session = await login(server, 'admin')
    repeated = await server.post(REQUEST['url'], cookies=next_session, json=payload)
    assert repeated.status_code == 200
    assert repeated.json() == {'movedCount': 1}

    reused = await server.post(REQUEST['url'], cookies=next_session,
                               json={**payload, 'items': [{**LECTURE_ITEM,
                                                           'placement': {**placement, 'roomId': 'b201'}}]})
    assert reused.status_code == 409
    after = await _schedule(server)
    assert [event for event in after['events'] if event['id'] == LECTURE['id']] == [LECTURE]