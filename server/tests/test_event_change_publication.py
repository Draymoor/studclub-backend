from .conftest import DEMO_DATE, login, publication_item, shift_date, week_start
from server.seed import TOMORROW

SEMINAR = {'id': 'seminar', 'date': DEMO_DATE, 'roomId': 'a101', 'title': 'Научный семинар',
           'startTime': '09:00', 'endTime': '10:30', 'ownerId': 'anna', 'responsible': 'Анна Смирнова'}
STUDY = publication_item({'id': 'study-group', 'date': DEMO_DATE, 'roomId': 'a102',
                          'title': 'Подготовка к экзамену', 'startTime': '16:00', 'endTime': '17:30'})
SEMINAR_SLOT = publication_item(SEMINAR)['placement']
LECTURE = {'id': 'lecture', 'date': DEMO_DATE, 'roomId': 'a102', 'title': 'Введение в программирование',
           'startTime': '09:30', 'endTime': '11:00', 'ownerId': None, 'responsible': 'Михаил Петров'}


async def _setup(server):
    owner = await login(server)
    organizer = await login(server, 'ivan')

    async def propose(replaces_event_id, title, slot):
        response = await server.post('/api/me/bookings', cookies=owner, json={
            'requestId': title, 'replacesEventId': replaces_event_id, 'title': title, 'slots': [slot]})
        assert response.status_code == 201
        booking = response.json()['bookings'][0]
        assert booking
        return publication_item(booking)

    async def publish(request_id, items):
        return await server.post('/api/organizer/bookings/publish', cookies=organizer,
                                 json={'requestId': request_id, 'items': items})

    async def schedule(date=DEMO_DATE):
        response = await server.get(f'/api/schedule?weekStart={week_start(date)}')
        assert response.status_code == 200
        return response.json()['events']

    async def history():
        response = await server.get('/api/me/bookings', cookies=owner)
        assert response.status_code == 200
        return response.json()['bookings']

    return {'server': server, 'organizer': organizer, 'propose': propose, 'publish': publish,
            'schedule': schedule, 'history': history}


async def test_publishing_change_across_weeks_preserves_event_id(server):
    state = await _setup(server)
    publish, schedule, history = state['publish'], state['schedule'], state['history']
    published = await publish('first', [STUDY])
    assert published.status_code == 200
    before = await schedule()
    source = next(event for event in before if event['title'] == STUDY['original']['title'])

    date = shift_date(DEMO_DATE, 7)
    next_week_before = await schedule(date)
    change = await state['propose'](source['id'], 'Семинар на следующей неделе',
                                    {**STUDY['placement'], 'date': date})
    saved = await publish('move', [change])
    assert saved.status_code == 200
    assert saved.json() == {'publishedCount': 1,
                            'affectedWeeks': [week_start(source['date']), week_start(date)]}
    old_week = await schedule()
    new_week = await schedule(date)
    assert old_week == [event for event in before if event['id'] != source['id']]
    assert next(event for event in new_week if event['id'] == source['id']) == {**source, **change['original']}
    assert [event for event in new_week if event['id'] != source['id']] == next_week_before

    accepted = await history()
    previous = {'id': STUDY['id'], **STUDY['original'], 'status': 'cancelled'}
    assert next(item for item in accepted if item['id'] == STUDY['id']) == previous
    replacement = next(item for item in accepted if item['id'] == change['id'])
    assert replacement['status'] == 'confirmed'
    assert replacement['eventId'] == source['id']

    cancelled = await state['server'].post(f'/api/organizer/events/{source["id"]}/cancel',
                                           cookies=state['organizer'],
                                           json={'original': change['original']})
    assert cancelled.status_code == 200
    retry = await publish('move', [change])
    assert retry.status_code == 200
    assert retry.json() == saved.json()
    remaining = await schedule(date)
    assert remaining == next_week_before
    after = await history()
    assert next(item for item in after if item['id'] == STUDY['id']) == previous
    withdrawn = next(item for item in after if item['id'] == change['id'])
    assert withdrawn['status'] == 'cancelled'
    assert 'eventId' not in withdrawn


async def test_publication_checks_final_slots_and_rejects_competing_replacements(server):
    state = await _setup(server)
    propose, publish, schedule, history = state['propose'], state['publish'], state['schedule'], state['history']
    move = await propose(SEMINAR['id'], 'Поздний семинар',
                         {**SEMINAR_SLOT, 'startTime': '15:00', 'endTime': '16:00'})
    rename = await propose(SEMINAR['id'], 'Утренний семинар', SEMINAR_SLOT)
    before = await schedule()
    pending = await history()
    lecture = publication_item(LECTURE)

    for items in [
        [STUDY, move, rename],
        [STUDY, {**move, 'placement': lecture['placement']}],
        [STUDY, {**move, 'placement': STUDY['placement']}],
    ]:
        conflict = await publish('batch', items)
        assert conflict.status_code == 409
        assert await schedule() == before
        assert await history() == pending

    saved = await publish('batch', [{**STUDY, 'placement': SEMINAR_SLOT}, move])
    assert saved.status_code == 200
    assert saved.json() == {'publishedCount': 2, 'affectedWeeks': [week_start(DEMO_DATE)]}
    updated = await schedule()
    assert next(event for event in updated if event['id'] == SEMINAR['id']) == {**SEMINAR, **move['original']}
    occupying = next(event for event in updated if event['title'] == STUDY['original']['title'])
    assert occupying
    assert publication_item(occupying)['placement'] == SEMINAR_SLOT

    in_place = await propose(SEMINAR['id'], 'Новое название', move['placement'])
    renamed = await publish('rename', [in_place])
    assert renamed.status_code == 200
    final_events = await schedule()
    assert [event for event in final_events if event['id'] == SEMINAR['id']] == \
        [{**SEMINAR, **in_place['original']}]


async def test_edited_or_removed_source_blocks_whole_batch(server):
    state = await _setup(server)
    propose, publish, schedule, history = state['propose'], state['publish'], state['schedule'], state['history']
    change = await propose(SEMINAR['id'], 'Переименованный семинар', SEMINAR_SLOT)
    original = publication_item(SEMINAR)['original']
    changes = {**original, 'startTime': '08:30'}
    url = f'/api/organizer/events/{SEMINAR["id"]}'
    pending = await history()

    for action in [
        {'method': 'PATCH', 'url': url, 'payload': {'original': original, 'changes': changes}},
        {'method': 'POST', 'url': url + '/cancel', 'payload': {'original': changes}},
    ]:
        modified = await state['server'].request(action['method'], action['url'],
                                                cookies=state['organizer'], json=action['payload'])
        assert modified.status_code == 200
        before = await schedule()
        conflict = await publish('stale', [STUDY, change])
        assert conflict.status_code == 409
        assert await schedule() == before
        assert await history() == pending