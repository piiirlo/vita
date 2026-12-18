# ruff: noqa: E402  (the guard must run before anything of the app is imported)
from tests import db_guard

# Every database setting now names a test database, and connecting to a real one fails the run.
db_guard.install()

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

import app.auth as auth_module
import app.main as app_main
import app.query.cancel as query_cancel
from alembic import command
from app.auth import hash_password
from app.config import settings
from app.db import get_db
from app.main import app
from app.models import User

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DB_NAME = db_guard.TEST_METADATA_DB
SAMPLEDB_SEED = Path(os.environ.get("VITA_SAMPLEDB_SEED", "/sampledb-init/01_sales.sql"))


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    """A separate `vita_test` database next to the real one, migrated to head."""
    base_url = make_url(settings.database_url)  # already vita_test (db_guard)

    admin = create_engine(base_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DB_NAME}
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    admin.dispose()

    test_url = base_url.set(database=TEST_DB_NAME)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option(
        "sqlalchemy.url", test_url.render_as_string(hide_password=False).replace("%", "%%")
    )
    command.upgrade(cfg, "head")

    engine = create_engine(test_url)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(test_engine: Engine) -> sessionmaker[Session]:
    with test_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE chart_palettes, render_tokens, schedule_runs, schedules, app_settings, activity_log, dashboard_shares, projects, project_members, uploads, chart_cache, running_queries, login_failures, sessions, users, dashboard_charts, dashboards, charts, dataset_metrics, dataset_columns, datasets, saved_queries, query_history, connections RESTART IDENTITY"
            )
        )
    return sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True, scope="session")
def no_uploads_on_startup() -> Iterator[None]:
    """Startup doesn't create the Uploads database / connection in tests (every test starts
    with no connections); upload tests use the `uploads_db` fixture (tests/test_uploads.py)."""
    original = settings.vita_uploads_on_startup, settings.vita_uploads_db
    settings.vita_uploads_on_startup = False
    # Every test, not only the upload tests, talks to the test Uploads database: deleting a
    # project in any test drops that project's schema (Part 18), and project ids start at 1
    # in tests too. Pointed at the real one, a test would drop real uploaded tables.
    settings.vita_uploads_db = db_guard.TEST_UPLOADS_DB
    yield
    settings.vita_uploads_on_startup, settings.vita_uploads_db = original


@pytest.fixture(autouse=True, scope="session")
def fast_password_hashing() -> Iterator[None]:
    """Real argon2, but with tiny cost parameters so tests stay fast."""
    original = auth_module._hasher
    auth_module._hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
    yield
    auth_module._hasher = original


TEST_USERNAME = "tester"
TEST_PASSWORD = "correct horse battery"


@pytest.fixture
def anon_client(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A client that is not logged in. A test user (TEST_USERNAME / TEST_PASSWORD) exists."""

    def override_get_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    with session_factory() as db:
        db.add(
            User(
                username=TEST_USERNAME,
                name="Tester",
                password_hash=hash_password(TEST_PASSWORD),
                is_admin=True,
            )
        )
        db.commit()
    # Startup (admin user from env vars) must use the test database too.
    monkeypatch.setattr(app_main, "SessionLocal", session_factory)
    # Running queries (Part 17) are tracked in their own sessions, outside the request's.
    monkeypatch.setattr(query_cancel, "SessionLocal", session_factory)
    app.dependency_overrides[get_db] = override_get_db
    # "localhost": the session cookie isn't Secure, so it is sent back over http.
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    """A client logged in as the test user."""
    response = anon_client.post(
        "/api/auth/login", json={"username": TEST_USERNAME, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return anon_client


@pytest.fixture
def sampledb_payload() -> Callable[..., dict[str, Any]]:
    """Connection payload for the seeded demo DB (the `sampledb` compose service)."""

    def make(**overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": "Sample DB",
            "db_type": "postgresql",
            "host": "sampledb",
            "port": 5432,
            "database": os.environ["SAMPLEDB_DB"],
            "username": os.environ["SAMPLEDB_USER"],
            "password": os.environ["SAMPLEDB_PASSWORD"],
        }
        payload.update(overrides)
        return payload

    return make


@pytest.fixture(autouse=True, scope="session")
def sample_test_db() -> None:
    """The demo data for tests: `sampledb_test` on the sampledb server, built again from the
    demo's own seed (sampledb/init) at the start of every run. Tests never use `sampledb`."""
    import psycopg

    conninfo = psycopg.conninfo.make_conninfo(
        host="sampledb", port=5432, user=os.environ["SAMPLEDB_USER"],
        password=os.environ["SAMPLEDB_PASSWORD"],
    )  # fmt: skip
    name = db_guard.TEST_SAMPLE_DB
    with psycopg.connect(conninfo, dbname="postgres", autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.execute(f'CREATE DATABASE "{name}"')
    with psycopg.connect(conninfo, dbname=name, autocommit=True) as conn:
        conn.execute(SAMPLEDB_SEED.read_text(encoding="utf-8"))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """A test that reached a real database fails the run, even if the error was caught."""
    if db_guard.violations:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter: Any) -> None:
    for message in db_guard.violations:
        terminalreporter.write_line(f"DATABASE GUARD: {message}", red=True)


# ---------- email (Part 19): tests never send real email ----------


class FakeMailer:
    """Keeps what would be sent. Set `fail` to a message to make sending fail."""

    def __init__(self) -> None:
        self.sent: list[Any] = []
        self.fail: str | None = None

    def send(self, email: Any) -> None:
        from app.schedules.mailer import MailError

        if self.fail:
            raise MailError(self.fail)
        self.sent.append(email)


@pytest.fixture(autouse=True, scope="session")
def no_real_smtp() -> Iterator[None]:
    """Even the real mailer can't reach a server: smtplib refuses to connect in tests."""
    import smtplib

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("A test tried to reach a real SMTP server")

    originals = smtplib.SMTP, smtplib.SMTP_SSL
    smtplib.SMTP = refuse  # type: ignore[misc,assignment]
    smtplib.SMTP_SSL = refuse  # type: ignore[misc,assignment]
    yield
    smtplib.SMTP, smtplib.SMTP_SSL = originals  # type: ignore[misc]


@pytest.fixture(autouse=True)
def mail() -> Iterator[FakeMailer]:
    from app.schedules import mailer

    fake = FakeMailer()
    previous = mailer.set_mailer(fake)
    yield fake
    mailer.set_mailer(previous)


# A 1x1 PNG: what the fake renderer "draws".
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201e2263c"
    "9f0000000049454e44ae426082"
)


class FakeRenderer:
    """Stands in for the scheduler's headless browser (tests never start Chromium).
    `fail` = {chart id: why}; `error` = nothing can be drawn; `image` = the bytes "drawn"."""

    def __init__(self) -> None:
        self.jobs: list[Any] = []
        self.fail: dict[int, str] = {}
        self.error: str | None = None
        self.image = TINY_PNG

    def render(self, job: Any) -> Any:
        from app.schedules.render import RenderResult

        self.jobs.append(job)
        if self.error:
            return RenderResult(error=self.error)
        if job.mode == "pdf":
            return RenderResult(pdf=b"%PDF-1.7 fake")
        images = {i: self.image for i in job.chart_ids if i not in self.fail}
        return RenderResult(images=images, failed={i: r for i, r in self.fail.items()
                                                   if i in job.chart_ids})  # fmt: skip


@pytest.fixture(autouse=True)
def renderer() -> Iterator[FakeRenderer]:
    from app.schedules import render

    fake = FakeRenderer()
    previous = render.set_renderer(fake)
    yield fake
    render.set_renderer(previous)
