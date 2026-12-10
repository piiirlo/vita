"""Tests never touch a real database (tests/db_guard.py)."""

import os

import pytest
from sqlalchemy.engine import make_url

from app.config import settings
from app.uploads import bootstrap
from tests import db_guard


def test_every_database_setting_names_a_test_database() -> None:
    names = {
        make_url(settings.database_url).database,
        settings.vita_uploads_db,
        bootstrap.server().database,
        os.environ["SAMPLEDB_DB"],
    }
    assert names and all(n and n.endswith("_test") for n in names), names


def test_connecting_to_a_real_database_is_refused() -> None:
    real = make_url(os.environ["DATABASE_URL"]).set(database="x")  # any name of a real one
    forbidden = sorted(db_guard._forbidden)
    assert forbidden, "the guard found the real databases of the servers"
    before = len(db_guard.violations)
    with pytest.raises(RuntimeError, match="Tests may only use databases ending in _test"):
        db_guard._guarded_connect(
            host=real.host, user=real.username, password=real.password, dbname=forbidden[0]
        )
    # Recorded (that alone fails the run); this one was on purpose.
    assert len(db_guard.violations) == before + 1
    db_guard.violations.pop()


def test_test_and_missing_databases_are_fine() -> None:
    for name in ("vita_test", "sampledb_test", "postgres", "no_such_db"):
        db_guard.check(name, "test")  # no error
