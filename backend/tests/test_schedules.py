"""Part 19: scheduled reports and alerts (timing, the scheduler, permissions, email)."""

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import ActivityEntry, Schedule, ScheduleRun
from app.schedules import runner
from app.schedules.timing import TimingSpec, describe, next_run

# ruff: noqa: F811  (pytest fixtures imported from test_permissions)
from tests.conftest import FakeMailer
from tests.test_permissions import (  # noqa: F401
    World,
    _ok,
    as_role,
    chart_query,
    new_user,
    world,
)

# ---------- timing ----------


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)  # type: ignore[misc,arg-type]


def test_daily_in_the_schedules_timezone() -> None:
    spec = TimingSpec("daily", "Europe/Paris", "08:00")  # UTC+1 in December
    assert next_run(spec, utc(2026, 12, 16, 6, 0)) == utc(2026, 12, 16, 7, 0)
    assert next_run(spec, utc(2026, 12, 16, 7, 0)) == utc(2026, 12, 17, 7, 0)  # strictly after
    casablanca = TimingSpec("daily", "Africa/Casablanca", "08:00")
    local = next_run(casablanca, utc(2026, 12, 16, 12, 0)).astimezone(ZoneInfo("Africa/Casablanca"))
    assert (local.date().isoformat(), local.hour, local.minute) == ("2026-12-17", 8, 0)
    tokyo = TimingSpec("daily", "Asia/Tokyo", "08:00")  # UTC+9: 08:00 is 23:00 the day before
    assert next_run(tokyo, utc(2026, 12, 16, 12, 0)) == utc(2026, 12, 16, 23, 0)


def test_local_time_kept_across_daylight_saving() -> None:
    spec = TimingSpec("daily", "Europe/Paris", "08:00")
    assert next_run(spec, utc(2026, 3, 28, 12, 0)) == utc(2026, 3, 29, 6, 0)  # summer: UTC+2
    assert next_run(spec, utc(2026, 3, 27, 12, 0)) == utc(2026, 3, 28, 7, 0)  # winter: UTC+1


def test_weekly_monthly_and_every() -> None:
    weekly = TimingSpec("weekly", "UTC", "09:30", weekdays=[1, 5])  # Monday, Friday
    # 2026-12-16 is a Wednesday.
    assert next_run(weekly, utc(2026, 12, 16, 10, 0)) == utc(2026, 12, 18, 9, 30)
    assert next_run(weekly, utc(2026, 12, 18, 9, 30)) == utc(2026, 12, 21, 9, 30)
    monthly = TimingSpec("monthly", "UTC", "07:00", day_of_month=31)
    assert next_run(monthly, utc(2027, 2, 1)) == utc(2027, 2, 28, 7, 0)  # the last day
    assert next_run(monthly, utc(2027, 2, 28, 8)) == utc(2027, 3, 31, 7, 0)
    every = TimingSpec("every", "UTC", every_minutes=15)
    assert next_run(every, utc(2026, 12, 16, 10, 0)) == utc(2026, 12, 16, 10, 15)
    assert describe(weekly) == "Every Monday and Friday at 09:30 (UTC)"
    assert describe(every) == "Every 15 minutes"


# ---------- helpers ----------


def report_in(w: World, **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "report",
        "name": "Morning sales",
        "dashboard_id": w.dashboard,
        "recipient_user_ids": [w.admin_id],
        "recipient_emails": [],
        "frequency": "daily",
        "time_of_day": "08:00",
        "timezone": "Africa/Casablanca",
    }
    body.update(changes)
    return body


def sql_alert_in(w: World, sql: str | None = "SELECT 150", **changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "alert",
        "name": "Orders high",
        "connection_id": w.connection,
        "sql": sql,
        "recipient_user_ids": [w.admin_id],
        "frequency": "every",
        "every_minutes": 15,
        "timezone": "UTC",
        "condition": "above",
        "threshold": 100,
        "notify_back_to_normal": True,
        "cooldown_minutes": 60,
    }
    body.update(changes)
    return body


@pytest.fixture
def admin_email(world: World, session_factory: sessionmaker[Session]) -> str:
    """The conftest admin logs in as "tester": give them an address."""
    with session_factory() as db:
        db.execute(text("UPDATE users SET email = 'tester@example.com' WHERE id = :id"),
                   {"id": world.admin_id})  # fmt: skip
        db.commit()
    return "tester@example.com"


def make_due(factory: sessionmaker[Session], schedule_id: int, at: datetime | None = None) -> None:
    with factory() as db:
        db.execute(
            update(Schedule)
            .where(Schedule.id == schedule_id)
            .values(next_run_at=at or datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()


def runs(factory: sessionmaker[Session], schedule_id: int) -> list[ScheduleRun]:
    with factory() as db:
        return list(
            db.scalars(
                select(ScheduleRun)
                .where(ScheduleRun.schedule_id == schedule_id)
                .order_by(ScheduleRun.id)
            )
        )


def get(factory: sessionmaker[Session], schedule_id: int) -> Schedule:
    with factory() as db:
        schedule = db.get(Schedule, schedule_id)
        assert schedule is not None
        return schedule


# ---------- reports ----------


def test_report_runs_once_and_sends_csv_and_link(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    created = _ok(world.admin.post("/api/schedules", json=report_in(world)))
    assert created["schedule_text"] == "Every day at 08:00 (Africa/Casablanca)"
    assert created["next_run_at"] is not None
    assert runner.tick(session_factory) == 0  # not due yet

    make_due(session_factory, created["id"])
    assert runner.tick(session_factory) == 1
    assert runner.tick(session_factory) == 0  # the next run is tomorrow
    [email] = mail.sent
    assert email.to == [admin_email]
    assert email.subject == "Vita report: Morning sales"
    assert f"/projects/{world.project}/dashboards/{world.dashboard}" in email.text
    [csv_file] = email.attachments
    assert csv_file.filename == "By status.csv"
    lines = csv_file.content.decode("utf-8-sig").splitlines()
    assert lines[0] == "status,count"
    assert len(lines) > 1
    [run] = runs(session_factory, created["id"])
    assert (run.status, run.trigger, run.recipients) == ("sent", "schedule", 1)
    assert get(session_factory, created["id"]).next_run_at > datetime.now(UTC)  # type: ignore[operator]


def test_missed_runs_run_once_after_a_restart(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    schedule_id = _ok(world.admin.post("/api/schedules", json=report_in(world)))["id"]
    # The scheduler was stopped for five days.
    make_due(session_factory, schedule_id, datetime.now(UTC) - timedelta(days=5))
    assert runner.tick(session_factory) == 1
    assert runner.tick(session_factory) == 0
    assert len(mail.sent) == 1
    next_at = get(session_factory, schedule_id).next_run_at
    assert next_at is not None
    assert datetime.now(UTC) < next_at <= datetime.now(UTC) + timedelta(days=1)


def test_two_schedulers_send_once(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    schedule_id = _ok(world.admin.post("/api/schedules", json=report_in(world)))["id"]

    # A row locked by one scheduler is skipped by the other.
    make_due(session_factory, schedule_id)
    with session_factory() as holder:
        holder.execute(select(Schedule).where(Schedule.id == schedule_id).with_for_update())
        with session_factory() as other:
            assert runner.claim_next(other, datetime.now(UTC)) is None
        holder.rollback()

    # Two schedulers ticking at the same moment, many times over.
    for _ in range(5):
        make_due(session_factory, schedule_id)
        barrier = threading.Barrier(2)
        counts: list[int] = []

        def scheduler(barrier: threading.Barrier = barrier, counts: list[int] = counts) -> None:
            barrier.wait()
            counts.append(runner.tick(session_factory))

        threads = [threading.Thread(target=scheduler) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(counts) == [0, 1]
    assert len(mail.sent) == 5
    assert len(runs(session_factory, schedule_id)) == 5


def test_failures_are_recorded_and_retried_next_time(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    schedule_id = _ok(world.admin.post("/api/schedules", json=report_in(world)))["id"]
    mail.fail = "Couldn't send through mailpit:1025: connection refused"
    make_due(session_factory, schedule_id)
    runner.tick(session_factory)
    [run] = runs(session_factory, schedule_id)
    assert run.status == "failed"
    assert run.message == "Couldn't send through mailpit:1025: connection refused"
    schedule = get(session_factory, schedule_id)
    assert schedule.stopped_reason is None  # not stopped: the next run tries again

    history = _ok(world.admin.get(f"/api/schedules/{schedule_id}/runs"))
    assert [(r["status"], r["message"]) for r in history] == [("failed", run.message)]

    # A chart whose query fails.
    mail.fail = None
    with session_factory() as db:
        db.execute(
            text("UPDATE datasets SET table_name = 'no_such_table' WHERE id = :id"),
            {"id": world.dataset},
        )
        db.commit()
    make_due(session_factory, schedule_id)
    runner.tick(session_factory)
    last = runs(session_factory, schedule_id)[-1]
    assert last.status == "failed"
    assert last.message is not None
    assert last.message.startswith('"By status": ')
    assert mail.sent == []


def test_nobody_to_send_to_fails(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer
) -> None:
    schedule_id = _ok(world.admin.post("/api/schedules", json=report_in(world)))["id"]
    make_due(session_factory, schedule_id)
    runner.tick(session_factory)  # "tester" has no email address
    [run] = runs(session_factory, schedule_id)
    assert run.status == "failed"
    assert run.message == "Nobody to send to. Left out: Tester (no email address)."


# ---------- permissions ----------


def test_who_can_create_and_see(world: World, as_role: Callable[[str], TestClient]) -> None:
    viewer, editor, outsider = as_role("viewer"), as_role("editor"), as_role("outsider")
    viewer_id = _ok(viewer.get("/api/auth/me"))["id"]
    assert viewer.post("/api/schedules", json=report_in(world)).status_code == 403
    assert outsider.post("/api/schedules", json=report_in(world)).status_code == 404

    to_viewer = _ok(
        editor.post(
            "/api/schedules",
            json=report_in(world, name="For the viewer", recipient_user_ids=[viewer_id]),
        )
    )
    not_to_viewer = _ok(editor.post("/api/schedules", json=report_in(world, name="Not theirs")))
    assert to_viewer["owner_name"] == "editor"

    seen = _ok(viewer.get(f"/api/schedules?project_id={world.project}"))
    assert [(s["name"], s["can_edit"]) for s in seen] == [("For the viewer", False)]
    assert viewer.get(f"/api/schedules/{not_to_viewer['id']}").status_code == 404
    assert viewer.post(f"/api/schedules/{to_viewer['id']}/pause").status_code == 403
    assert viewer.delete(f"/api/schedules/{to_viewer['id']}").status_code == 403
    assert viewer.post(f"/api/schedules/{to_viewer['id']}/run").status_code == 403
    assert outsider.get("/api/schedules").json() == []
    assert len(_ok(editor.get("/api/schedules"))) == 2

    # Recipients must be members; a disabled one is refused too.
    outsider_id = _ok(outsider.get("/api/auth/me"))["id"]
    bad = editor.post("/api/schedules", json=report_in(world, recipient_user_ids=[outsider_id]))
    assert bad.status_code == 400
    assert "isn't an active member" in bad.json()["detail"]


def test_lost_access_stops_it_until_resumed(
    world: World,
    as_role: Callable[[str], TestClient],
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    admin_email: str,
) -> None:
    editor = as_role("editor")
    editor_id = _ok(editor.get("/api/auth/me"))["id"]
    schedule_id = _ok(editor.post("/api/schedules", json=report_in(world)))["id"]

    # The editor becomes a viewer: the report can't run with their access any more.
    _ok(
        world.admin.put(
            f"/api/projects/{world.project}/members/{editor_id}", json={"role": "viewer"}
        )
    )
    make_due(session_factory, schedule_id)
    runner.tick(session_factory)
    assert mail.sent == []
    [run] = runs(session_factory, schedule_id)
    assert run.status == "failed"
    stopped = _ok(world.admin.get(f"/api/schedules/{schedule_id}"))
    assert stopped["stopped_reason"].startswith("editor can no longer edit Team")
    assert run.message == f"Stopped: {stopped['stopped_reason']}"

    make_due(session_factory, schedule_id)
    assert runner.tick(session_factory) == 0  # stopped schedules aren't claimed
    assert world.admin.post(f"/api/schedules/{schedule_id}/run").status_code == 409

    resumed = _ok(world.admin.post(f"/api/schedules/{schedule_id}/resume"))
    assert (resumed["stopped_reason"], resumed["owner_name"]) == (None, "Tester")
    make_due(session_factory, schedule_id)
    assert runner.tick(session_factory) == 1
    assert len(mail.sent) == 1


def test_removed_recipients_are_left_out(
    world: World,
    as_role: Callable[[str], TestClient],
    session_factory: sessionmaker[Session],
    mail: FakeMailer,
    admin_email: str,
) -> None:
    viewer = as_role("viewer")
    viewer_id = _ok(viewer.get("/api/auth/me"))["id"]
    body = report_in(world, recipient_user_ids=[world.admin_id, viewer_id])
    schedule_id = _ok(world.admin.post("/api/schedules", json=body))["id"]
    _ok(world.admin.delete(f"/api/projects/{world.project}/members/{viewer_id}"))
    make_due(session_factory, schedule_id)
    runner.tick(session_factory)
    assert mail.sent[0].to == [admin_email]
    [run] = runs(session_factory, schedule_id)
    assert run.message == "Sent to 1 person. Left out: viewer (no longer in the project)."


def test_outside_emails_only_when_the_admin_allows(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer
) -> None:
    body = report_in(world, recipient_user_ids=[], recipient_emails=["Boss@Partner.com"])
    refused = world.admin.post("/api/schedules", json=body)
    assert refused.status_code == 400
    assert "turned off" in refused.json()["detail"]

    _ok(world.admin.put("/api/settings", json={"outside_emails": True}))
    created = _ok(world.admin.post("/api/schedules", json=body))
    assert created["recipient_emails"] == ["boss@partner.com"]
    make_due(session_factory, created["id"])
    runner.tick(session_factory)
    assert mail.sent[-1].to == ["boss@partner.com"]

    # Turned off again: the address is left out of the next send.
    _ok(world.admin.put("/api/settings", json={"outside_emails": False}))
    make_due(session_factory, created["id"])
    runner.tick(session_factory)
    assert len(mail.sent) == 1
    assert "outside emails are turned off" in (
        runs(session_factory, created["id"])[-1].message or ""
    )


def test_send_now_and_activity_log(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    created = _ok(
        world.admin.post(
            "/api/schedules", json=report_in(world, chart_id=world.chart, dashboard_id=None)
        )
    )
    queued = world.admin.post(f"/api/schedules/{created['id']}/run")
    assert queued.status_code == 202
    assert (queued.json()["status"], queued.json()["trigger"]) == ("queued", "manual")
    assert mail.sent == []  # the web request never sends: the scheduler does
    assert runner.tick(session_factory) == 1
    [run] = runs(session_factory, created["id"])
    assert (run.status, run.trigger) == ("sent", "manual")
    assert f"/projects/{world.project}/charts/{world.chart}" in mail.sent[0].text
    assert (
        _ok(world.admin.get(f"/api/schedules/{created['id']}"))["next_run_at"]
        == created["next_run_at"]
    )

    _ok(world.admin.post(f"/api/schedules/{created['id']}/pause"))
    make_due(session_factory, created["id"])
    assert runner.tick(session_factory) == 0  # paused
    _ok(world.admin.put(f"/api/schedules/{created['id']}", json=report_in(world, name="Renamed")))
    assert world.admin.delete(f"/api/schedules/{created['id']}").status_code == 204

    with session_factory() as db:
        entries = db.scalars(
            select(ActivityEntry)
            .where(ActivityEntry.object_type == "schedule")
            .order_by(ActivityEntry.id)
        ).all()
        assert [(e.action, e.user_name) for e in entries] == [
            ("created", "Tester"),
            ("sent", "Tester"),
            ("paused", "Tester"),
            ("changed", "Tester"),
            ("deleted", "Tester"),
        ]


def test_validation(world: World) -> None:
    def status_of(**changes: Any) -> int:
        return int(world.admin.post("/api/schedules", json=report_in(world, **changes)).status_code)

    assert status_of(timezone="Mars/Olympus") == 422
    assert status_of(frequency="weekly", weekdays=[]) == 422
    assert status_of(frequency="monthly") == 422
    assert status_of(frequency="every", every_minutes=15) == 422  # reports aren't minutely
    assert status_of(time_of_day="25:00") == 422
    assert status_of(recipient_user_ids=[]) == 422
    assert status_of(chart_id=world.chart) == 422  # two targets
    # An alert on a bar chart: it needs one number.
    bar_alert = sql_alert_in(world, connection_id=None, sql=None, chart_id=world.chart)
    assert world.admin.post("/api/schedules", json=bar_alert).status_code == 400
    bad_sql = world.admin.post("/api/schedules", json=sql_alert_in(world, sql="DELETE FROM x"))
    assert bad_sql.status_code == 400


# ---------- alerts ----------


def test_alert_triggers_once_then_quiet_then_back_to_normal(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    alert_id = _ok(world.admin.post("/api/schedules", json=sql_alert_in(world)))["id"]
    start = datetime.now(UTC)

    def check(sql: str, minutes: int) -> ScheduleRun:
        with session_factory() as db:
            db.execute(update(Schedule).where(Schedule.id == alert_id).values(sql=sql))
            db.commit()
        at = start + timedelta(minutes=minutes)
        make_due(session_factory, alert_id, at)
        assert runner.tick(session_factory, now=lambda: at) == 1
        return runs(session_factory, alert_id)[-1]

    first = check("SELECT 150", 0)
    assert (first.status, first.value) == ("sent", 150)
    assert mail.sent[-1].subject == "Vita alert: Orders high"
    assert "“Orders high” is above 100." in mail.sent[-1].text
    assert "Current value: 150" in mail.sent[-1].text

    assert check("SELECT 170", 15).status == "checked"  # still above: quiet
    assert len(mail.sent) == 1

    back = check("SELECT 40", 30)
    assert back.status == "sent"
    assert mail.sent[-1].subject == "Vita alert: Orders high is back to normal"

    # Above again within the cooldown (60 minutes after the first email): quiet.
    quiet = check("SELECT 150", 45)
    assert quiet.status == "checked"
    assert "cooldown" in (quiet.message or "")
    assert len(mail.sent) == 2
    # After the cooldown it sends again.
    assert check("SELECT 150", 75).status == "sent"
    assert len(mail.sent) == 3
    assert get(session_factory, alert_id).alert_state == "triggered"


def test_alert_change_by_percent_and_chart_number(
    world: World, session_factory: sessionmaker[Session], mail: FakeMailer, admin_email: str
) -> None:
    body = sql_alert_in(world, condition="change", threshold=10, notify_back_to_normal=False,
                        cooldown_minutes=0)  # fmt: skip
    alert_id = _ok(world.admin.post("/api/schedules", json=body))["id"]
    for sql, expected in [("SELECT 100", "checked"), ("SELECT 105", "checked"),
                          ("SELECT 130", "sent"), ("SELECT 131", "checked")]:  # fmt: skip
        with session_factory() as db:
            db.execute(update(Schedule).where(Schedule.id == alert_id).values(sql=sql))
            db.commit()
        make_due(session_factory, alert_id)
        runner.tick(session_factory)
        assert runs(session_factory, alert_id)[-1].status == expected, sql
    assert len(mail.sent) == 1

    # A big number chart's value.
    params = {"query": chart_query(world.dataset, dimensions=[]), "display": {}}
    chart = _ok(world.admin.post("/api/charts", json={"name": "Orders", "viz_type": "big_number",
                                                       "params": params}))  # fmt: skip
    chart_alert = sql_alert_in(
        world, connection_id=None, sql=None, chart_id=chart["id"], threshold=1
    )
    created = _ok(world.admin.post("/api/schedules", json=chart_alert))
    assert world.admin.post(f"/api/schedules/{created['id']}/run").status_code == 202
    assert runner.tick(session_factory) == 1
    run = runs(session_factory, created["id"])[-1]
    assert run.status == "sent"
    assert run.value is not None and run.value > 1


def test_viewer_of_dashboard_cannot_use_another_projects_target(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    editor = as_role("editor")
    other_dashboard = _ok(world.admin.post("/api/dashboards", json={"name": "Other",
                                           "project_id": world.other_project, "layout": []}))  # fmt: skip
    body = report_in(world, dashboard_id=other_dashboard["id"])
    assert editor.post("/api/schedules", json=body).status_code == 404


# ---------- email settings ----------


def test_email_settings_and_test_email(
    world: World, as_role: Callable[[str], TestClient], mail: FakeMailer, admin_email: str
) -> None:
    owner = as_role("owner")
    assert owner.get("/api/settings/email").status_code == 403
    assert owner.post("/api/settings/email/test", json={}).status_code == 403
    status = _ok(world.admin.get("/api/settings/email"))
    assert set(status) == {"configured", "host", "port", "user", "from_address", "tls",
                           "has_password"}  # fmt: skip
    assert "password" not in status

    sent = _ok(world.admin.post("/api/settings/email/test", json={}))
    assert sent == {"to": admin_email}
    assert mail.sent[-1].subject == "Vita test email"
    mail.fail = "The mail server refused the login (SMTP_USER / SMTP_PASSWORD)."
    failed = world.admin.post("/api/settings/email/test", json={"to": "a@b.co"})
    assert failed.status_code == 502
    assert failed.json()["detail"] == mail.fail


def test_new_user_for_recipient_helper(world: World) -> None:
    """An address of a Vita user is that user (not an outside address)."""
    user_id = new_user(world.admin, "member@example.com")
    _ok(
        world.admin.put(f"/api/projects/{world.project}/members/{user_id}", json={"role": "viewer"})
    )
    body = report_in(world, recipient_emails=["MEMBER@example.com"])
    created = _ok(world.admin.post("/api/schedules", json=body))
    assert created["recipient_user_ids"] == [world.admin_id, user_id]
    assert created["recipient_emails"] == []


def test_recipients_list_for_editors(world: World, as_role: Callable[[str], TestClient]) -> None:
    viewer, editor = as_role("viewer"), as_role("editor")
    url = f"/api/schedules/recipients?project_id={world.project}"
    assert viewer.get(url).status_code == 403
    names = [p["name"] for p in _ok(editor.get(url))]
    assert {"editor", "Tester", "viewer"} <= set(names)  # members and admins
    assert (
        editor.get(f"/api/schedules/recipients?project_id={world.other_project}").status_code == 404
    )
