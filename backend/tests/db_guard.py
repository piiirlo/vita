"""No test may touch a real database (Part 18 round 2). Imported first by conftest.py, before
anything of the app, it:

1. points every database setting at a test database (names ending in `_test`): the metadata
   database (DATABASE_URL -> vita_test), the Uploads database (vita_uploads_test) and the demo
   user database (SAMPLEDB_DB -> sampledb_test, seeded by conftest from sampledb/init);
2. wraps psycopg's and pymysql's connect: a connection to a database that exists on our
   servers and isn't a test database is refused, and the run fails at the end (pytest exit
   status 1) even if a test caught the error. Names that don't exist (tests of "no such
   database") and the `postgres` maintenance database (CREATE / DROP DATABASE) are allowed.
"""

import os
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy.engine import make_url

TEST_SUFFIX = "_test"
MAINTENANCE = {"postgres"}

TEST_METADATA_DB = "vita_test"
TEST_UPLOADS_DB = "vita_uploads_test"
TEST_SAMPLE_DB = "sampledb_test"

violations: list[str] = []
_forbidden: set[str] = set()


def is_test_name(name: str) -> bool:
    return name.endswith(TEST_SUFFIX)


def check(dbname: Any, where: str) -> None:
    name = str(dbname) if dbname else ""
    if not name or is_test_name(name) or name in MAINTENANCE or name not in _forbidden:
        return
    message = f"a test connected to the real database {name!r} ({where})"
    violations.append(message)
    raise RuntimeError(f"Refused: {message}. Tests may only use databases ending in _test.")


def _server_databases(conninfo: str) -> set[str]:
    try:
        with _original_connect(conninfo, connect_timeout=3) as conn:
            rows = conn.execute(
                "SELECT datname FROM pg_database WHERE NOT datistemplate"
            ).fetchall()
        return {r[0] for r in rows}
    except psycopg.Error:
        return set()


def _real_names() -> set[str]:
    """What the app would use outside tests, plus every database on our two servers."""
    url = make_url(os.environ["DATABASE_URL"])
    names = {url.database or "", os.environ.get("VITA_UPLOADS_DB", "vita_uploads"), "vita_uploads"}
    names.add(os.environ.get("SAMPLEDB_DB", "sampledb"))
    names |= _server_databases(
        psycopg.conninfo.make_conninfo(
            host=url.host or "localhost", port=url.port or 5432, dbname="postgres",
            user=url.username or "", password=url.password or "",
        )
    )  # fmt: skip
    if os.environ.get("SAMPLEDB_USER"):
        names |= _server_databases(
            psycopg.conninfo.make_conninfo(
                host="sampledb", port=5432, dbname="postgres", user=os.environ["SAMPLEDB_USER"],
                password=os.environ.get("SAMPLEDB_PASSWORD", ""),
            )
        )  # fmt: skip
    return {n for n in names if n and not is_test_name(n) and n not in MAINTENANCE}


def _point_settings_at_test_databases() -> None:
    url = make_url(os.environ["DATABASE_URL"]).set(database=TEST_METADATA_DB)
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["VITA_UPLOADS_DB"] = TEST_UPLOADS_DB
    os.environ["SAMPLEDB_DB"] = TEST_SAMPLE_DB


# ---------- the wrappers ----------

_original_connect = psycopg.Connection.connect


def _guarded_connect(conninfo: str = "", **kwargs: Any) -> Any:
    name = kwargs.get("dbname") or kwargs.get("database")
    if not name and conninfo:
        name = conninfo_to_dict(conninfo).get("dbname")
    check(name, "psycopg")
    return _original_connect(conninfo, **kwargs)


def install() -> None:
    _forbidden.update(_real_names())
    _point_settings_at_test_databases()
    psycopg.Connection.connect = _guarded_connect  # type: ignore[method-assign]
    psycopg.connect = _guarded_connect
    try:
        import pymysql
    except ImportError:
        return
    original_mysql = pymysql.connect

    def guarded_mysql(*args: Any, **kwargs: Any) -> Any:
        check(kwargs.get("database") or kwargs.get("db"), "pymysql")
        return original_mysql(*args, **kwargs)

    pymysql.connect = guarded_mysql
    pymysql.Connect = guarded_mysql
