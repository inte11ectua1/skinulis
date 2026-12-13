"""The shared migrated DB must isolate committed rows and identity sequences."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("attempt", range(3))
def test_committed_rows_and_sequences_do_not_leak(
    database_url: URL, attempt: int
) -> None:
    assert database_url.database and database_url.database.startswith(
        "skinulis_t03_test_"
    )
    engine = create_engine(database_url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT count(*) FROM users")) == 0
            assert connection.scalar(text("SELECT count(*) FROM groups")) == 0
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == "0007_user_display_name"
            )
            # The same value and first ID must work after every committed predecessor.
            assert (
                connection.scalar(
                    text("INSERT INTO users (telegram_id) VALUES (999) RETURNING id")
                )
                == 1
            )
    finally:
        engine.dispose()
