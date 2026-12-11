# CLI-точки входа ([project.scripts]).
import os
import subprocess
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))


def _run(args: list[str]) -> int:
    return subprocess.call(args)


def db_upgrade() -> None:
    sys.exit(_run([sys.executable, '-m', 'alembic', '-c', os.path.join(_ROOT, 'alembic.ini'),
                   'upgrade', 'head']))


def db_downgrade() -> None:
    sys.exit(_run([sys.executable, '-m', 'alembic', '-c', os.path.join(_ROOT, 'alembic.ini'),
                   'downgrade', 'base']))


def db_revision() -> None:
    sys.exit(_run([sys.executable, '-m', 'alembic', '-c', os.path.join(_ROOT, 'alembic.ini'),
                   'revision', 'automatic']))


def serve() -> None:
    sys.exit(_run([sys.executable, '-m', 'uvicorn', 'server.app.main:app']))


def seed() -> None:
    from server.seed import seed_all
    from server.app.db import get_sessionmaker
    with get_sessionmaker()() as db:
        seed_all(db)
    print('seeded')