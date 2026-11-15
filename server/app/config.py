import os

DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:5432/schedule')
# Обязательная для тестов; БД не должна совпадать с основной.
DATABASE_TEST_URL = os.environ.get('DATABASE_TEST_URL')

CORS_ORIGINS = [origin.strip() for origin in os.environ.get(
    'CORS_ORIGINS',
    'http://localhost:5173,http://127.0.0.1:5173').split(',') if origin.strip()]

COOKIE_SECURE = os.environ.get('COOKIE_SECURE', 'false').lower() == 'true'

MAX_BODY_BYTES = int(os.environ.get('MAX_BODY_BYTES', str(1024 * 1024)))

# Срок жизни сессии (минуты); просроченные записи удаляются при входе/выходе.
SESSION_TTL_MINUTES = int(os.environ.get('SESSION_TTL_MINUTES', '1440'))

# Ограничения входа: bcrypt принимает не более 72 байт; счётчик неудачных попыток
# на IP в окне LOGIN_RATE_WINDOW_SECONDS.
LOGIN_PASSWORD_MAX_BYTES = 72
LOGIN_LOGIN_MAX_LEN = 64
LOGIN_MAX_ATTEMPTS = int(os.environ.get('LOGIN_MAX_ATTEMPTS', '10'))
LOGIN_RATE_WINDOW_SECONDS = int(os.environ.get('LOGIN_RATE_WINDOW_SECONDS', '300'))