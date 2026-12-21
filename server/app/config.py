import os

DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:5432/schedule')
DATABASE_TEST_URL = os.environ.get('DATABASE_TEST_URL', DATABASE_URL)

CORS_ORIGINS = [origin.strip() for origin in os.environ.get(
    'CORS_ORIGINS',
    'http://localhost:5173,http://127.0.0.1:5173').split(',') if origin.strip()]

COOKIE_SECURE = os.environ.get('COOKIE_SECURE', 'false').lower() == 'true'

MAX_BODY_BYTES = int(os.environ.get('MAX_BODY_BYTES', str(1024 * 1024)))