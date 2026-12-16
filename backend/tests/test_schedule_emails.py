"""Part 19 round 2: the email design, chart images, render tokens (fake renderer: no Chromium)."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import RenderToken, ScheduleRun
from app.schedules import render, runner
from app.schedules.mailer import build_message
from app.schedules.numbers import format_number, format_with_spec, plural

# ruff: noqa: F811  (pytest fixtures imported from test_permissions)
from tests.conftest import TINY_PNG, FakeMailer, FakeRenderer
from tests.test_permissions import World, _ok, chart_query, world  # noqa: F401

CURRENCY = {"preset": "currency", "decimals": 2, "symbol": "$"}


# ---------- numbers ----------


def test_numbers_are_formatted_like_the_charts() -> None:
    assert format_number(1234.5) == "1,234.5"  # default "0,0.[00]"
    assert format_number(1, "0,0.[00]") == "1"
    assert format_number("1234", "0,0.00") == "1,234.00"  # NUMERIC arrives as text
    assert format_number(0.1234, "0.0%") == "12.3%"
    assert format_number(67416.51, "0.[0]a") == "67.4k"
    assert format_number(-1234.5, "$0,0") == "-$1,235"
    assert format_number(2.5, "0") == "3"  # half up, like numeral
    assert format_number(None) == "(empty)"
    assert format_with_spec(-1234.5, CURRENCY) == "-$1,234.50"
    assert format_with_spec(67416.51, {"preset": "compact"}) == "67.4K"
    assert format_with_spec(0.125, {"preset": "percent", "decimals": 0}) == "13%"
    assert format_with_spec(5, {"preset": "number", "decimals": 1, "suffix": " kg"}) == "5.0 kg"
    assert format_with_spec(1200, {"preset": "custom", "custom": "0,0.000"}) == "1,200.000"
    assert (plural(1, "row"), plural(2, "row"), plural(1234, "row")) == (
        "1 row",
        "2 rows",
        "1,234 rows",
    )
    assert plural(1, "person", "people") == "1 person"


# ---------- helpers ----------


@pytest.fixture
def admin_email(world: World, session_factory: sessionmaker[Session]) -> str:
    with session_factory() as db:
        db.execute(text("UPDATE users SET email = 'tester@example.com' WHERE id = :id"),
                   {"id": world.admin_id})  # fmt: skip
        db.commit()
    return "tester@example.com"


def new_chart(w: World, name: str, viz: str, display: dict[str, Any] | None = None,
              **query: Any) -> int:  # fmt: skip
    params = {"query": chart_query(w.dataset, **query), "display": display or {}}
    body = {"name": name, "viz_type": viz, "params": params}
    return int(_ok(w.admin.post("/api/charts", json=body))["id"])


def dashboard_with(w: World, charts: list[int], name: str = "Sales overview") -> int:
    dashboard = _ok(w.admin.post("/api/dashboards", json={"name": name, "layout": []}))["id"]
    for chart_id in charts:
        _ok(w.admin.post(f"/api/dashboards/{dashboard}/charts", json={"chart_id": chart_id}))
    return int(dashboard)


def report(w: World, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "report",
        "name": "Morning sales",
        "dashboard_id": w.dashboard,
        "recipient_user_ids": [w.admin_id],
        "frequency": "daily",
        "time_of_day": "08:00",
        "timezone": "Africa/Casablanca",
    }
    return {**body, **changes}


def send_now(w: World, factory: sessionmaker[Session], schedule_id: int) -> ScheduleRun:
    assert w.admin.post(f"/api/schedules/{schedule_id}/run").status_code == 202
    assert runner.tick(factory) == 1
    with factory() as db:
        run = db.scalars(
            select(ScheduleRun)
            .where(ScheduleRun.schedule_id == schedule_id)
            .order_by(ScheduleRun.id.desc())
        ).first()
        assert run is not None
        return run


@pytest.fixture
def three_charts(world: World) -> tuple[int, int, int, int]:
    """A bar chart (an image), a big number in dollars (a value) and a table by month (two
    years of orders: a preview of 10 rows), on one dashboard."""
    bar = world.chart
    number = new_chart(world, "Orders", "big_number", {"formats": {"count": CURRENCY}},
                       dimensions=[])  # fmt: skip
    table = new_chart(world, "By month", "table", dimensions=["order_date@month"])
    return dashboard_with(world, [bar, number, table]), bar, number, table


# ---------- reports ----------


def test_report_email_has_values_a_table_preview_and_cid_images(
    world: World,
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    renderer: FakeRenderer,
    admin_email: str,
    three_charts: tuple[int, int, int, int],
) -> None:
    dashboard, bar, _, _ = three_charts
    created = _ok(world.admin.post("/api/schedules", json=report(world, dashboard_id=dashboard)))
    run = send_now(world, session_factory, created["id"])
    assert (run.status, run.message) == ("sent", "Sent to 1 person.")

    [email] = mail.sent
    # Only the chart that is neither a value nor a table is drawn, once, for this run.
    [job] = renderer.jobs
    assert (job.mode, job.chart_ids) == ("images", [bar])
    [image] = email.images
    assert (image.cid, image.content) == (f"chart-{bar}@vita", TINY_PNG)
    assert f'src="cid:chart-{bar}@vita"' in email.html
    assert "data:image" not in email.html

    # Header, values, table preview, footer, in HTML and in plain text.
    for body in (email.html, email.text):
        assert "Morning sales" in body and "Sales overview" in body
        assert "(Africa/Casablanca)" in body
        assert "Set up by Tester" in body
        assert f"/projects/{world.project}/reports" in body
        assert f"/projects/{world.project}/dashboards/{dashboard}" in body
    assert "Open in Vita" in email.html
    value = re.search(r"== Orders ==\n(.*)\n", email.text)
    assert value and re.fullmatch(r"\$[\d,]+\.00", value.group(1)), email.text
    preview = email.text.split("== By month ==\n", 1)[1].split("\n\n", 1)[0].splitlines()
    assert preview[0] == "order_date (month) | Count"  # the metric's label
    assert len(preview) == 1 + 10 + 1  # header, 10 rows, "+N more rows"
    assert re.fullmatch(r"\+[\d,]+ more rows?", preview[-1]), preview[-1]

    # The MIME message: plain text + HTML alternatives, the image related to the HTML
    # (inline, by Content-ID), CSV files attached.
    message = build_message(email, "Vita <vita@example.com>")
    types = [part.get_content_type() for part in message.walk()]
    assert "text/plain" in types and "text/html" in types
    [png] = [p for p in message.walk() if p.get_content_type() == "image/png"]
    assert png["Content-ID"] == f"<chart-{bar}@vita>"
    assert png.get_content_disposition() == "inline"
    assert {a.filename for a in email.attachments} == {
        "By status.csv",
        "Orders.csv",
        "By month.csv",
    }

    # The token died with the run.
    assert (
        world.admin.post(
            f"/internal/render/{job.token}/open", headers={render.HEADER: render.internal_key()}
        ).status_code
        == 410
    )


def test_a_failed_chart_still_sends_the_rest(
    world: World,
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    renderer: FakeRenderer,
    admin_email: str,
    three_charts: tuple[int, int, int, int],
) -> None:
    dashboard, bar, _, _ = three_charts
    renderer.fail = {bar: "took longer than 30 seconds"}
    # A chart whose query fails (its dataset's table is gone).
    broken_dataset = _ok(world.admin.post("/api/datasets", json={
        "name": "Gone", "connection_id": world.connection, "kind": "table", "schema": "sales",
        "table_name": "customers", "project_id": world.project}))["id"]  # fmt: skip
    broken = _ok(world.admin.post("/api/charts", json={"name": "Broken", "viz_type": "big_number",
        "params": {"query": {"dataset_id": broken_dataset, "metrics": ["count"],
                             "dimensions": []}, "display": {}}}))["id"]  # fmt: skip
    _ok(world.admin.post(f"/api/dashboards/{dashboard}/charts", json={"chart_id": broken}))
    with session_factory() as db:
        db.execute(text("UPDATE datasets SET table_name = 'no_such_table' WHERE id = :id"),
                   {"id": broken_dataset})  # fmt: skip
        db.commit()

    created = _ok(world.admin.post("/api/schedules", json=report(world, dashboard_id=dashboard)))
    run = send_now(world, session_factory, created["id"])
    assert run.status == "sent"
    assert run.message is not None
    assert '"By status": no image (took longer than 30 seconds).' in run.message
    assert '"Broken": ' in run.message
    history = _ok(world.admin.get(f"/api/schedules/{created['id']}/runs"))
    assert history[0]["message"] == run.message

    [email] = mail.sent
    assert email.images == []
    assert "<strong>Error:</strong> The image couldn&#x27;t be made" in email.html
    assert "Couldn&#x27;t load it" in email.html  # the broken chart, said in its place
    assert "1 chart couldn't be loaded" in email.text
    assert re.search(r"== Orders ==\n\$", email.text)  # the others are there
    assert "== By month ==" in email.text


def test_too_big_drops_the_images_but_keeps_values_and_link(
    world: World,
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    renderer: FakeRenderer,
    admin_email: str,
    three_charts: tuple[int, int, int, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dashboard = three_charts[0]
    monkeypatch.setattr(settings, "vita_email_max_mb", 1)
    renderer.image = b"\x89PNG" + b"0" * (2 * 1024 * 1024)
    created = _ok(world.admin.post("/api/schedules", json=report(world, dashboard_id=dashboard,
                                                                 include_csv=False)))  # fmt: skip
    run = send_now(world, session_factory, created["id"])
    assert run.status == "sent"
    assert "Images left out (over 1 MB)." in (run.message or "")
    [email] = mail.sent
    assert email.images == [] and "cid:" not in email.html
    assert "Images were left out: the email would have been over 1 MB." in email.text
    assert re.search(r"== Orders ==\n\$", email.text)
    assert f"/dashboards/{dashboard}" in email.text
    assert email.size() < 1024 * 1024


def test_pdf_and_data_only_formats(
    world: World,
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    renderer: FakeRenderer,
    admin_email: str,
) -> None:
    pdf = _ok(world.admin.post("/api/schedules", json=report(world, format="pdf",
                                                             include_csv=False)))  # fmt: skip
    assert pdf["format"] == "pdf"
    send_now(world, session_factory, pdf["id"])
    [job] = renderer.jobs
    assert (job.mode, job.chart_ids) == ("pdf", [world.chart])
    [attached] = mail.sent[-1].attachments
    assert (attached.filename, attached.mime) == ("Sales.pdf", "application/pdf")
    assert "attached as a PDF" in mail.sent[-1].text

    data = _ok(world.admin.post("/api/schedules", json=report(world, format="csv",
                                                              include_csv=False)))  # fmt: skip
    send_now(world, session_factory, data["id"])
    assert len(renderer.jobs) == 1  # nothing drawn for data only
    [csv_file] = mail.sent[-1].attachments  # always attached
    assert csv_file.filename == "By status.csv"
    assert re.search(r"== By status ==\n\d+ rows?\n", mail.sent[-1].text)


# ---------- alerts ----------


def test_alert_email_shows_value_condition_previous_and_image(
    world: World,
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    renderer: FakeRenderer,
    admin_email: str,
) -> None:
    number = new_chart(world, "Orders", "big_number", {"formats": {"count": CURRENCY}},
                       dimensions=[])  # fmt: skip
    body = {"kind": "alert", "name": "Orders high", "chart_id": number,
            "recipient_user_ids": [world.admin_id], "frequency": "every", "every_minutes": 15,
            "timezone": "UTC", "condition": "above", "threshold": 1, "cooldown_minutes": 0}  # fmt: skip
    created = _ok(world.admin.post("/api/schedules", json=body))
    with session_factory() as db:  # as if the last check had seen 0.5
        db.execute(text("UPDATE schedules SET last_value = 0.5 WHERE id = :id"),
                   {"id": created["id"]})  # fmt: skip
        db.commit()
    run = send_now(world, session_factory, created["id"])
    assert run.status == "sent"
    [email] = mail.sent
    assert re.search(r"Current value: \$[\d,]+\.00\n", email.text)
    assert "Condition: Email when it's above $1.00" in email.text
    assert "Previous value: $0.50" in email.text
    assert "(Triggered)" in email.text and "Triggered" in email.html
    [job] = renderer.jobs
    assert job.chart_ids == [number]
    assert [i.cid for i in email.images] == [f"chart-{number}@vita"]


# ---------- render tokens ----------


def _token(factory: sessionmaker[Session], w: World, run_id: int, charts: list[int],
           now: datetime | None = None) -> str:  # fmt: skip
    with factory() as db:
        token = render.create_token(db, run_id=run_id, project_id=w.project, user_id=w.admin_id,
                                    mode="images", chart_ids=charts, dashboard_id=None,
                                    now=now or datetime.now(UTC))  # fmt: skip
        db.commit()
    return token


def test_render_tokens_are_single_use_scoped_and_expire(
    world: World, session_factory: sessionmaker[Session], admin_email: str
) -> None:
    created = _ok(world.admin.post("/api/schedules", json=report(world)))
    run_id = _ok(world.admin.post(f"/api/schedules/{created['id']}/run"))["id"]
    key = {render.HEADER: render.internal_key()}
    token = _token(session_factory, world, run_id, [world.chart])

    # Only with the internal key (the scheduler's browser).
    assert world.admin.post(f"/internal/render/{token}/open").status_code == 403
    bad = {render.HEADER: "guess"}
    assert world.admin.post(f"/internal/render/{token}/open", headers=bad).status_code == 403

    opened = world.admin.post(f"/internal/render/{token}/open", headers=key)
    assert opened.status_code == 200, opened.text
    bundle = opened.json()
    assert bundle["chart_ids"] == [world.chart]
    assert all(d["sql"] is None for d in bundle["datasets"])
    # Once only.
    assert world.admin.post(f"/internal/render/{token}/open", headers=key).status_code == 410

    session = f"/internal/render/session/{bundle['key']}"
    query = {"viz_type": "bar", "chart_id": world.chart, "query": chart_query(world.dataset)}
    data = world.admin.post(f"{session}/chart-data", json=query, headers=key)
    assert data.status_code == 200, data.text
    assert data.json()["sql"] == ""
    # Only the run's charts.
    other = {**query, "chart_id": world.other_chart}
    assert world.admin.post(f"{session}/chart-data", json=other, headers=key).status_code == 404
    no_chart = {**query, "chart_id": None}
    assert world.admin.post(f"{session}/chart-data", json=no_chart, headers=key).status_code == 404

    # The run ended: the session is over too.
    with session_factory() as db:
        render.end_token(db, token, datetime.now(UTC))
    assert world.admin.post(f"{session}/chart-data", json=query, headers=key).status_code == 410

    # Expired before it was opened.
    old = _token(session_factory, world, run_id, [world.chart],
                 now=datetime.now(UTC) - render.TOKEN_TTL - timedelta(seconds=1))  # fmt: skip
    assert world.admin.post(f"/internal/render/{old}/open", headers=key).status_code == 410
    # Unknown.
    assert world.admin.post("/internal/render/nope/open", headers=key).status_code == 410

    # The owner lost access: nothing opens.
    fresh = _token(session_factory, world, run_id, [world.chart])
    with session_factory() as db:
        db.execute(update(RenderToken).values(user_id=None))
        db.commit()
    assert world.admin.post(f"/internal/render/{fresh}/open", headers=key).status_code == 403
    with session_factory() as db:
        stored = db.scalars(select(RenderToken.token_hash)).all()
    assert token not in stored  # only hashes are kept


def test_render_chart_data_is_always_fresh(
    world: World, session_factory: sessionmaker[Session], admin_email: str
) -> None:
    """A report shows the data as it is now: the render session never reads the chart cache,
    even when the page asks for it, and never fills it."""
    query = {"viz_type": "bar", "chart_id": world.chart, "query": chart_query(world.dataset),
             "cache_ttl": 600}  # fmt: skip
    # The same query through the app: the second answer comes from the cache.
    assert _ok(world.admin.post("/api/chart-data", json=query))["cached_at"] is None
    assert _ok(world.admin.post("/api/chart-data", json=query))["cached_at"] is not None
    with session_factory() as db:
        entries = db.scalar(text("SELECT count(*) FROM chart_cache"))

    created = _ok(world.admin.post("/api/schedules", json=report(world)))
    run_id = _ok(world.admin.post(f"/api/schedules/{created['id']}/run"))["id"]
    key = {render.HEADER: render.internal_key()}
    token = _token(session_factory, world, run_id, [world.chart])
    bundle = _ok(world.admin.post(f"/internal/render/{token}/open", headers=key))
    session = f"/internal/render/session/{bundle['key']}"
    for _ in range(2):
        data = world.admin.post(
            f"{session}/chart-data", json={**query, "refresh": False}, headers=key
        )
        assert data.status_code == 200, data.text
        assert data.json()["cached_at"] is None
    with session_factory() as db:
        assert db.scalar(text("SELECT count(*) FROM chart_cache")) == entries
