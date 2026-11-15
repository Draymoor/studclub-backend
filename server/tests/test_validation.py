from server.app.validation import (fields_changed, local_date, slots_overlap,
                                   time_minutes, validate_slot, week_start)


def test_local_date_accepts_only_real_dates():
    assert local_date('2027-02-29') is None  # не високосный
    assert local_date('2027-02-30') is None
    assert local_date('2026-13-01') is None
    assert local_date('2026-2-02') is None
    assert local_date('2027-2-29') is None
    assert local_date('2027-02-29T00:00') is None
    assert local_date(None) is None
    assert local_date(123) is None
    assert str(local_date('2016-02-29')) == '2016-02-29'  # високосный


def test_time_minutes():
    assert time_minutes('24:00') == 1440
    assert time_minutes('00:00') == 0
    assert time_minutes('23:59') == 1439
    assert time_minutes('24:01') is None
    assert time_minutes('23:60') is None
    assert time_minutes('24:60') is None
    assert time_minutes('1:00') is None
    assert time_minutes('24:0') is None
    assert time_minutes('') is None
    assert time_minutes('2400') is None
    assert time_minutes('24:00 ') is None
    assert time_minutes('23: 00') is None
    assert time_minutes(None) is None
    assert time_minutes(5) is None


def test_week_start():
    assert week_start('2026-11-29') == '2026-11-23'  # воскресенье
    assert week_start('2026-12-07') == '2026-12-07'
    assert week_start('2027-01-04') == '2027-01-04'  # понедельник
    assert week_start('2026-02-30') is None
    assert week_start('2027-02-29') is None
    assert week_start(None) is None


def test_slots_overlap():
    base = {'date': '2026-12-01', 'roomId': 'a101', 'startTime': '10:00', 'endTime': '11:00'}
    assert slots_overlap(base, {**base, 'startTime': '10:30', 'endTime': '12:00'})  # вложенные
    assert slots_overlap(base, {**base, 'date': '2026-12-02', 'startTime': '00:00',
                                'endTime': '24:00'}) is False  # другой день
    assert slots_overlap(base, {**base, 'roomId': 'b201'}) is False  # другая аудитория
    assert slots_overlap(base, {**base, 'startTime': '11:00', 'endTime': '12:00'}) is False  # смежные
    assert slots_overlap(base, {**base, 'startTime': '09:00', 'endTime': '12:00'})  # обратное вложение
    assert slots_overlap({**base, 'startTime': '00:00', 'endTime': '24:00'}, base)  # весь день


def test_fields_changed():
    current = {'title': 'A', 'roomId': 'a101', 'date': '2026-12-01',
               'startTime': '10:00', 'endTime': '11:00'}
    assert fields_changed(current, dict(current)) is False
    for key, value in [('title', 'B'), ('roomId', 'b201'), ('date', '2026-12-02'),
                       ('startTime', '10:30'), ('endTime', '11:30')]:
        assert fields_changed(current, {**current, key: value}) is True, key
    assert fields_changed(current, {**current, 'title': None}) is True
    assert fields_changed(current, {**current, 'title': ''}) is True


def test_validate_slot_messages():
    _, error = validate_slot({}, need_title=True)
    assert error == 'Укажите название мероприятия'
    _, error = validate_slot({'title': 'x'}, need_title=True)
    assert error == 'Выберите аудиторию'
    _, error = validate_slot({'title': 'x', 'roomId': 'a101'}, need_title=True)
    assert error == 'Укажите дату мероприятия'
    _, error = validate_slot({'title': 'x', 'roomId': 'a101', 'date': '2026-12-01'}, need_title=True)
    assert error == 'Введите время от 00:00 до 23:59'
    _, error = validate_slot({'title': 'x', 'roomId': 'a101', 'date': '2026-12-01',
                              'startTime': '10:00'}, need_title=True)
    assert error == 'Введите время от 00:00 до 24:00'
    _, error = validate_slot({'title': 'x', 'roomId': 'a101', 'date': '2026-12-01',
                              'startTime': '10:00', 'endTime': '10:00'}, need_title=True)
    assert error == 'Окончание должно быть позже начала'
    _, error = validate_slot({'title': 'x', 'roomId': 'a101', 'date': '2026-12-01',
                              'startTime': '10:00', 'endTime': '10:10'}, need_title=True)
    assert error == 'Минимальная длительность — 15 минут'
    clean, error = validate_slot({'title': ' x ', 'roomId': 'a101', 'date': '2026-12-01',
                                  'startTime': '10:00', 'endTime': '10:15'}, need_title=True)
    assert error is None and clean == {'title': 'x', 'roomId': 'a101', 'date': '2026-12-01',
                                       'startTime': '10:00', 'endTime': '10:15'}