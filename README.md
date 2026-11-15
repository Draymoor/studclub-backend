# Хронограф — серверная часть (FastAPI + PostgreSQL)

Серверная часть расписания студклуба: FastAPI + PostgreSQL, контракт 18 маршрутов
`/api/...` (тела ответов, коды и тексты ошибок — как в исходном mock-сервере).

## Запуск (Python 3.12)

```bash
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"

cd server
PYTHONPATH=.. ../.venv/Scripts/python -m alembic upgrade head
PYTHONPATH=.. ../.venv/Scripts/python seed.py   # демо-данные
cd ..
.venv/Scripts/python -m uvicorn server.app.main:app --port 3001
```

После `pip install -e .` доступны CLI-команды (из корня проекта, url берётся из `DATABASE_URL`):

```bash
.venv/Scripts/schedule-db-upgrade     # alembic upgrade head
.venv/Scripts/schedule-db-downgrade   # alembic downgrade base
.venv/Scripts/schedule-db-revision    # alembic revision --autogenerate
.venv/Scripts/schedule-serve          # uvicorn server.app.main:app
.venv/Scripts/schedule-seed           # демо-данные
```

Переменные окружения:

- `DATABASE_URL` — строка подключения SQLAlchemy. По умолчанию
  `postgresql+psycopg://postgres@127.0.0.1:5432/schedule`.
- `DATABASE_TEST_URL` — строка для тестов (по умолчанию та же `DATABASE_URL`).

## Тесты

```bash
.venv/Scripts/python -m pytest server/tests -q
```

Каждый тест получает чистую базу (полная очистка таблиц + сид), поэтому тесты
не зависят от порядка запуска и состояния внешней БД.

## Структура

```
server/
  app/
    main.py            # create_app(): FastAPI + middleware (Cache-Control, CSRF, version-guard)
    config.py          # DATABASE_URL из env
    db.py              # engine, Session, Base
    models.py          # SQLAlchemy-модели
    validation.py      # правила интервалов (15 мин, 24:00, YYYY-MM-DD)
    api/routes.py      # HTTP-роуты (тонкие: валидация → сервис)
    services/          # sessions, schedule, bookings, events, publication, admin
  migrations/          # Alembic (ревизия initial)
  seed.py              # демо-данные
  tests/               # pytest (перенос mock-тестов + admin/health)
```

## Дополнительные маршруты

- `GET /api/health` — `{status:"ok", database:"connected"}`; при недоступной БД — 503.
- `GET/POST /api/rooms`, `PATCH/DELETE /api/rooms/:id` — CRUD аудиторий (роль `admin`;
  удаление занятой аудитории — 409).
- `GET/POST /api/users`, `PATCH/DELETE /api/users/:id` — CRUD пользователей (роль `admin`;
  удаление последнего активного администратора — 409; `blocked` блокирует вход — 401).
- `GET /api/events/:id` — публичное мероприятие, 404 если нет.

## Поведение

- Сессии хранятся в БД (таблица `sessions`), cookie `schedule_session` HttpOnly, SameSite=Lax.
- Все ответы содержат `Cache-Control: no-store`.
- POST/PATCH/PUT/DELETE с чужим `Origin` — 403; `X-API-Version`, отличный от `1.0`, — 400.
- Идемпотентные ретраи по `requestId`: при совпадении тела — прежний результат, иначе 409.