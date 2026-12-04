# Создание приложения.
import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker

from . import models  # noqa: F401
from .api.routes import router
from .config import CORS_ORIGINS, DATABASE_URL, MAX_BODY_BYTES
from .db import Base, get_session as default_get_session, make_engine


def create_app(database_url: str | None = None, seed: bool = False,
               demo_date: str | None = None, tomorrow: str | None = None, *,
               create_tables: bool = True):
    url = database_url or DATABASE_URL
    engine = make_engine(url)
    if create_tables:
        Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, future=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # bcrypt блокирует event loop
        if seed:
            await asyncio.to_thread(_seed, Session, demo_date, tomorrow)
        yield
        engine.dispose()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS,
                       allow_credentials=True, allow_methods=['*'], allow_headers=['*'])

    @app.middleware('http')
    async def request_limits(request: Request, call_next):
        request.state.json_body = None
        if request.method in ('POST', 'PATCH', 'PUT', 'DELETE'):
            # Поточное чтение с жёстким порогом: превышение обрывается до полной загрузки в память.
            chunks: list[bytes] = []
            total = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_BODY_BYTES:
                    return JSONResponse({'message': 'Тело запроса слишком большое'}, status_code=413)
                chunks.append(chunk)
            raw = b''.join(chunks)
            # CSRF: изменяющий запрос с чужого Origin запрещён; Origin отсутствует - разрешён (curl, сервер-сервер).
            origin = request.headers.get('origin')
            if origin is not None and origin not in CORS_ORIGINS:
                return JSONResponse({'message': 'Origin не разрешён'}, status_code=403)
            content_type = request.headers.get('content-type', '').split(';')[0].strip()
            if raw and content_type not in ('', 'application/json'):
                return JSONResponse({'message': 'Ожидается application/json'}, status_code=415)
            if raw:
                try:
                    request.state.json_body = json.loads(raw)
                except (ValueError, UnicodeDecodeError):
                    return JSONResponse({'message': 'Некорректный JSON в теле запроса'}, status_code=400)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(HTTPException)
    async def http_exception(request: Request, exc: HTTPException):
        return JSONResponse({'message': exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        # Pydantic-проверка формы тела и query: в том же формате, что и ApiError: {"message": detail}.
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = first.get('loc', ())
        # Ошибки query-параметров обрабатываются в _check_week_query (единый контракт 400/401).
        if loc and loc[0] == 'query':
            raise HTTPException(status_code=400, detail='Некорректные параметры запроса')
        detail = first.get('msg', 'Некорректные данные запроса')
        return JSONResponse({'message': detail}, status_code=400)

    def get_db_session():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[default_get_session] = get_db_session
    app.include_router(router)

    app.state.engine = engine
    app.state.Session = Session
    return app


def _seed(Session, demo_date, tomorrow):
    from server.seed import seed_all
    with Session() as db:
        seed_all(db, demo_date, tomorrow)


app = create_app()

