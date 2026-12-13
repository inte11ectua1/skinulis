"""Committed transaction isolation; only explicitly owned UUID test DBs are touched."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url

from app.core.migrate import main as migrate


@pytest.fixture(scope="session")
def admin_url() -> URL:
    configured = os.environ.get("TEST_DATABASE_URL")
    if not configured:
        pytest.fail("Integration tests require TEST_DATABASE_URL (see README)")
    url = make_url(configured)
    if (
        url.drivername != "postgresql+psycopg"
        or not url.database
        or not url.database.endswith("_test")
    ):
        pytest.fail("TEST_DATABASE_URL must use psycopg and a database ending in _test")
    return url


@contextmanager
def owned_database(admin_url: URL) -> Iterator[URL]:
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    name = "skinulis_t03_test_" + uuid4().hex
    created = False
    try:
        with admin.connect() as connection:
            version = int(
                connection.exec_driver_sql("SHOW server_version_num").scalar_one()
            )
            assert 170000 <= version < 180000, "Tests require PostgreSQL 17"
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
            created = True
        yield admin_url.set(database=name)
    finally:
        if created:
            # Never drop the operator's configured DB, only this generated UUID name.
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
        admin.dispose()


@pytest.fixture(scope="session")
def migrated_database_url(admin_url: URL) -> Iterator[URL]:
    with owned_database(admin_url) as url:
        with pytest.MonkeyPatch.context() as environment:
            environment.setenv(
                "DATABASE_URL", url.render_as_string(hide_password=False)
            )
            assert migrate() == 0
        yield url


@pytest.fixture
def database_url(
    admin_url: URL,
    migrated_database_url: URL,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[URL]:
    if {"schema_migration", "isolated_schema"} & request.keywords.keys():
        # Historical upgrade/downgrade and DDL probes still start with an empty DB.
        with owned_database(admin_url) as url:
            monkeypatch.setenv(
                "DATABASE_URL", url.render_as_string(hide_password=False)
            )
            if "isolated_schema" in request.keywords:
                assert migrate() == 0
            yield url
        return

    monkeypatch.setenv(
        "DATABASE_URL", migrated_database_url.render_as_string(hide_password=False)
    )
    try:
        yield migrated_database_url
    finally:
        # Real commits and independent concurrent connections remain available.
        # All dependent clients/engines have already torn down before this fixture.
        engine = create_engine(migrated_database_url, hide_parameters=True)
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
                names = (
                    connection.exec_driver_sql(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename <> 'alembic_version' ORDER BY tablename"
                    )
                    .scalars()
                    .all()
                )
                tables = ", ".join(
                    "public." + engine.dialect.identifier_preparer.quote(name)
                    for name in names
                )
                connection.exec_driver_sql(f"TRUNCATE TABLE {tables} RESTART IDENTITY")
        finally:
            engine.dispose()
