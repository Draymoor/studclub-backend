from sqlalchemy import inspect

from server.app import models  # noqa: F401
from server.app.db import Base
from server.app.main import create_app
from .conftest import TEST_DATABASE_URL


def test_orm_matches_migrated_schema(migrated_app):
    inspector = inspect(migrated_app.state.engine)
    live = set(inspector.get_table_names()) - {'alembic_version'}
    assert live == set(Base.metadata.tables), 'набор таблиц расходится с ORM'

    for name, table in Base.metadata.tables.items():
        live_columns = {c['name'] for c in inspector.get_columns(name)}
        assert live_columns == set(table.columns.keys()), f'{name}: колонки расходятся'

        live_indexes = {i['name'] for i in inspector.get_indexes(name)}
        model_indexes = {idx.name for idx in table.indexes}
        assert model_indexes <= live_indexes, f'{name}: индексы расходятся'

        live_checks = {c['name'] for c in inspector.get_check_constraints(name)}
        model_checks = {ck.name for ck in table.constraints if ck.name and ck.name.endswith('_check')}
        assert model_checks <= live_checks, f'{name}: CHECK-ограничения расходятся'


def test_migration_cycle(migrated_app):
    from alembic import command
    from alembic.config import Config
    import os
    ini = os.path.join(os.path.dirname(__file__), '..', 'alembic.ini')
    cfg = Config(ini)
    cfg.set_main_option('script_location', os.path.join(os.path.dirname(__file__), '..', 'migrations'))

    command.downgrade(cfg, 'base')
    inspector = inspect(create_app(TEST_DATABASE_URL, create_tables=False).state.engine)
    assert set(inspector.get_table_names()) <= {'alembic_version'}

    command.upgrade(cfg, 'head')
    inspector = inspect(create_app(TEST_DATABASE_URL, create_tables=False).state.engine)
    assert set(inspector.get_table_names()) - {'alembic_version'} == set(Base.metadata.tables)