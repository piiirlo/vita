"""Running scheduled reports and alerts (Part 19).

Claiming is exactly-once: `claim_next` locks one due schedule with
`FOR UPDATE SKIP LOCKED`, moves its `next_run_at` past *now* (so runs missed while the
scheduler was stopped become a single run) and adds a `running` row to the history, all in
one transaction. A second scheduler skips the locked row, and after the commit the schedule
is no longer due. The work itself (queries, email) happens after the claim, outside any lock.

A schedule runs as its `owner_id` with the Part 18 rules: the owner must still be an
active Editor (or more) of the project, or the schedule stops and says why. Queries go
through the same runners as the app (`run_chart_data`, `run_query`): read-only, the normal
timeout and row limits, the project's own role on the Uploads database.
"""

import csv
import io
import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.activity import record
from app.config import settings
from app.models import Chart, Connection, Dashboard, Project, Schedule, ScheduleRun, User
from app.permissions import RANK, role_in
from app.query import DEFAULT_TIMEOUT_SECONDS, QueryError, run_query
from app.schedules.mailer import Attachment, Email, Mailer, MailError, get_mailer
from app.schedules.timing import TimingSpec, next_run
from app.schemas.charts import AppliedDashboardFilter, ChartDataRequest, ChartQuery
from app.schemas.dashboards import DashboardFilterDef
from app.settings_store import get_setting

log = logging.getLogger(__name__)

# A CSV bigger than this isn't attached (the email says so and keeps the link).
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
# A run still "running" after this long was cut off (the scheduler stopped mid-run).
STALE_RUN = timedelta(hours=1)

SessionFactory = Callable[[], Session] | sessionmaker[Session]


def timing_of(schedule: Schedule) -> TimingSpec:
    return TimingSpec(
        frequency=schedule.frequency,
        timezone=schedule.timezone,
        time_of_day=schedule.time_of_day,
        weekdays=list(schedule.weekdays or []),
        day_of_month=schedule.day_of_month,
        every_minutes=schedule.every_minutes,
    )


# ---------- claiming ----------


def claim_next(db: Session, now: datetime) -> tuple[int, int] | None:
    """Claim one due schedule: (schedule id, run id), committed; None when nothing is due."""
    schedule = db.scalar(
        select(Schedule)
        .where(
            Schedule.is_paused.is_(False),
            Schedule.stopped_reason.is_(None),
            Schedule.next_run_at.is_not(None),
            Schedule.next_run_at <= now,
        )
        .order_by(Schedule.next_run_at, Schedule.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if schedule is None:
        db.rollback()
        return None
    schedule.next_run_at = next_run(timing_of(schedule), now)
    run = ScheduleRun(schedule_id=schedule.id, trigger="schedule", started_at=now)
    db.add(run)
    db.commit()
    return schedule.id, run.id


def start_manual_run(db: Session, schedule: Schedule, now: datetime) -> int:
    """A "Send now" run (the schedule's own timing is left alone)."""
    run = ScheduleRun(schedule_id=schedule.id, trigger="manual", started_at=now)
    db.add(run)
    db.commit()
    return run.id


def fail_stale_runs(db: Session, now: datetime) -> int:
    """Runs left "running" by a scheduler that stopped mid-run become failed."""
    stale = list(
        db.scalars(
            select(ScheduleRun).where(
                ScheduleRun.status == "running", ScheduleRun.started_at < now - STALE_RUN
            )
        )
    )
    for run in stale:
        run.status = "failed"
        run.message = "The scheduler stopped during this run."
        run.finished_at = now
    db.commit()
    return len(stale)


def tick(
    session_factory: SessionFactory,
    now: Callable[[], datetime] | None = None,
    mailer: Mailer | None = None,
) -> int:
    """Run every schedule that is due now; returns how many ran (this scheduler's share)."""
    clock = now or (lambda: datetime.now(UTC))
    count = 0
    while True:
        with session_factory() as db:
            claimed = claim_next(db, clock())
        if claimed is None:
            return count
        execute(session_factory, claimed[0], claimed[1], mailer=mailer, now=clock())
        count += 1


# ---------- running one ----------


@dataclass
class Outcome:
    status: str  # sent | failed | checked
    message: str
    value: float | None = None
    recipients: int = 0


class Stop(Exception):
    """The schedule can't run any more (lost access, missing target): it stops."""


class Failed(Exception):
    """This run failed (query error, mail error); the next one will try again."""


def execute(
    session_factory: SessionFactory,
    schedule_id: int,
    run_id: int,
    mailer: Mailer | None = None,
    now: datetime | None = None,
    actor_id: int | None = None,
) -> ScheduleRun:
    """Run a claimed schedule and record the outcome in its run row (`actor_id`: who pressed
    "Send now", for the activity log)."""
    now = now or datetime.now(UTC)
    mailer = mailer or get_mailer()
    with session_factory() as db:
        schedule = db.get(Schedule, schedule_id)
        run = db.get(ScheduleRun, run_id)
        assert run is not None
        if schedule is None:  # deleted meanwhile (the run row went with it)
            return run
        try:
            outcome = _run(session_factory, db, schedule, mailer, now)
        except Stop as exc:
            schedule.stopped_reason = str(exc)[:500]
            outcome = Outcome("failed", f"Stopped: {exc}")
        except Failed as exc:
            outcome = Outcome("failed", str(exc))
        except Exception as exc:  # never let one schedule take the scheduler down
            log.exception("Schedule %s failed", schedule_id)
            outcome = Outcome("failed", f"Unexpected error: {exc}")
        run.status = outcome.status
        run.message = outcome.message[:1000]
        run.value = outcome.value
        run.recipients = outcome.recipients
        run.finished_at = datetime.now(UTC)
        schedule.last_run_at = now
        if outcome.status == "sent":
            record(
                db,
                db.get(User, actor_id) if actor_id else None,
                schedule.project_id,
                "sent",
                "schedule",
                schedule.id,
                schedule.name,
                outcome.message,
            )
        db.commit()
        db.refresh(run)
        return run


def owner_problem(db: Session, schedule: Schedule) -> str | None:
    """Why the schedule can't run as its owner any more (None = it can)."""
    owner = db.get(User, schedule.owner_id) if schedule.owner_id else None
    project = db.get(Project, schedule.project_id)
    project_name = project.name if project else "the project"
    if owner is None:
        return "The person it runs as no longer exists. Resume it to run it as yourself."
    who = owner.name or owner.username
    if owner.is_disabled:
        return f"{who}'s account is disabled. Resume it to run it as yourself."
    role = role_in(db, owner, schedule.project_id)
    if role is None or RANK[role] < RANK["editor"]:
        return (
            f"{who} can no longer edit {project_name}, so it can't run with their access. "
            "Resume it to run it as yourself."
        )
    return None


def recipient_addresses(db: Session, schedule: Schedule) -> tuple[list[str], list[str]]:
    """(addresses to send to, people left out and why). Vita users must still be active
    members of the project; outside addresses only while the admin allows them."""
    send: list[str] = []
    skipped: list[str] = []
    for user_id in schedule.recipient_user_ids or []:
        user = db.get(User, user_id)
        if user is None:
            continue
        who = user.name or user.username
        address = user_email(user)
        if user.is_disabled:
            skipped.append(f"{who} (disabled)")
        elif role_in(db, user, schedule.project_id) is None:
            skipped.append(f"{who} (no longer in the project)")
        elif address is None:
            skipped.append(f"{who} (no email address)")
        else:
            send.append(address)
    outside = list(schedule.recipient_emails or [])
    if outside and not get_setting(db, "outside_emails"):
        skipped.extend(f"{e} (outside emails are turned off)" for e in outside)
    else:
        send.extend(outside)
    return sorted(set(send), key=send.index), skipped


def user_email(user: User) -> str | None:
    if user.email:
        return user.email
    return user.username if "@" in user.username else None


def _run(
    session_factory: SessionFactory,
    db: Session,
    schedule: Schedule,
    mailer: Mailer,
    now: datetime,
) -> Outcome:
    problem = owner_problem(db, schedule)
    if problem:
        raise Stop(problem)
    if schedule.kind == "report":
        return _report(session_factory, db, schedule, mailer)
    return _alert(session_factory, db, schedule, mailer, now)


def _send(db: Session, schedule: Schedule, mailer: Mailer, email: Email) -> int:
    to, skipped = recipient_addresses(db, schedule)
    if not to:
        left_out = f" Left out: {', '.join(skipped)}." if skipped else ""
        raise Failed(f"Nobody to send to.{left_out}")
    email.to = to
    try:
        mailer.send(email)
    except MailError as exc:
        raise Failed(str(exc)) from None
    return len(to)


def _sent_message(count: int, db: Session, schedule: Schedule, prefix: str = "") -> str:
    _, skipped = recipient_addresses(db, schedule)
    people = "1 person" if count == 1 else f"{count} people"
    text = f"{prefix}Sent to {people}."
    return text + (f" Left out: {', '.join(skipped)}." if skipped else "")


# ---------- reports ----------


def link_for(schedule: Schedule) -> str:
    base = settings.vita_public_url.rstrip("/")
    project = f"{base}/projects/{schedule.project_id}"
    if schedule.dashboard_id:
        return f"{project}/dashboards/{schedule.dashboard_id}"
    if schedule.chart_id:
        return f"{project}/charts/{schedule.chart_id}"
    return f"{project}/reports"


def report_query(viz_type: str, params: dict[str, Any]) -> ChartQuery:
    """The query a saved chart shows (as the browser asks it, charts/model.ts
    `chartRequests`): no trend, no second queries."""
    query = ChartQuery.model_validate(params.get("query") or {})
    display = params.get("display") or {}
    changes: dict[str, Any] = {}
    no_grain = query.time.model_copy(update={"grain": None}) if query.time else None
    if viz_type != "pivot_table":
        changes.update(column_dimensions=[], totals=False)
    if viz_type != "histogram":
        changes["bins"] = None
    flat: dict[str, Any] = {"columns": [], "series": None, "order_by": None, "time": no_grain}
    if viz_type in ("treemap", "funnel", "gauge", "pivot_table", "heatmap", "world_map", "pie"):
        changes.update(flat)
    elif viz_type == "scatter":
        changes.update(columns=[], order_by=None, series_limit=None, time=no_grain)
    elif viz_type == "histogram":
        changes.update(flat, dimensions=[])
    elif viz_type == "table" and display.get("mode") == "raw":
        changes.update(metrics=[], dimensions=[], series=None, time=no_grain)
    elif viz_type == "big_number":
        changes.update(flat, dimensions=[])
    else:
        changes["columns"] = []
    return query.model_copy(update=changes)


def default_filters(dashboard: Dashboard | None, chart_id: int) -> list[AppliedDashboardFilter]:
    """A dashboard's filters at their saved defaults (what the dashboard opens with)."""
    applied: list[AppliedDashboardFilter] = []
    for raw in (dashboard.filters if dashboard else None) or []:
        definition = DashboardFilterDef.model_validate(raw)
        if definition.targets is not None and chart_id not in definition.targets:
            continue
        default = definition.default.model_dump(exclude_none=True)
        if not default:
            continue
        applied.append(
            AppliedDashboardFilter(
                id=definition.id, kind=definition.kind, column=definition.column, **default
            )
        )
    return applied


def _error_text(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("title") or detail.get("message") or detail)
    return str(detail)


def chart_result(
    session_factory: SessionFactory, chart: Chart, dashboard: Dashboard | None = None
) -> dict[str, Any]:
    """Run a saved chart's query (fresh, not from the cache): {columns, rows, truncated}."""
    from app.api.charts import run_chart_data  # the API module; avoids an import cycle

    payload = ChartDataRequest(
        viz_type=chart.viz_type,
        query=report_query(chart.viz_type, chart.params or {}),
        dashboard_filters=default_filters(dashboard, chart.id),
        cache_ttl=0,
    )
    with session_factory() as qdb:  # run_chart_data closes its session while querying
        try:
            out = run_chart_data(qdb, payload, hide_sql=True)
        except HTTPException as exc:
            raise Failed(f'"{chart.name}": {_error_text(exc)}') from None
    return {
        "columns": [c.name for c in out.columns],
        "rows": out.rows,
        "truncated": out.truncated,
    }


def to_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    keep = [i for i, name in enumerate(columns) if not name.startswith("__")]
    writer.writerow([columns[i] for i in keep])
    for row in rows:
        writer.writerow(["" if row[i] is None else row[i] for i in keep])
    return ("﻿" + buffer.getvalue()).encode("utf-8")  # BOM: Excel reads UTF-8 right


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]+", "", name).strip() or "data"
    return cleaned[:80] + ".csv"


def _report(
    session_factory: SessionFactory, db: Session, schedule: Schedule, mailer: Mailer
) -> Outcome:
    dashboard: Dashboard | None = None
    charts: list[Chart] = []
    if schedule.dashboard_id:
        dashboard = db.get(Dashboard, schedule.dashboard_id)
        if dashboard is None:
            raise Stop("The dashboard was deleted.")
        ids = [int(t["chart_id"]) for t in dashboard.layout or [] if t.get("type") == "chart"]
        by_id = {c.id: c for c in db.scalars(select(Chart).where(Chart.id.in_(ids)))}
        charts = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
        title = dashboard.name
    else:
        chart = db.get(Chart, schedule.chart_id) if schedule.chart_id else None
        if chart is None:
            raise Stop("The chart was deleted.")
        charts = [chart]
        title = chart.name

    include_csv = bool((schedule.options or {}).get("include_csv", True))
    attachments: list[Attachment] = []
    lines: list[str] = []
    total = 0
    for chart in charts:
        result = chart_result(session_factory, chart, dashboard)
        rows = len(result["rows"])
        more = " (cut at the chart's row limit)" if result["truncated"] else ""
        lines.append(f"- {chart.name}: {rows} rows{more}")
        if include_csv:
            content = to_csv(result["columns"], result["rows"])
            total += len(content)
            if total > MAX_ATTACHMENT_BYTES:
                lines[-1] += " (too big to attach: open the link)"
            else:
                attachments.append(Attachment(safe_filename(chart.name), content))
    link = link_for(schedule)
    intro = f'Your scheduled report "{schedule.name}" ({title}).'
    body = "\n".join([intro, "", *lines, "", f"Open it in Vita: {link}"])
    if not charts:
        body = "\n".join([intro, "", "This dashboard has no charts yet.", "", f"Open: {link}"])
    html = (
        f"<p>{_esc(intro)}</p><ul>"
        + "".join(f"<li>{_esc(line[2:])}</li>" for line in lines)
        + f'</ul><p><a href="{_esc(link)}">Open it in Vita</a></p>'
    )
    count = _send(
        db,
        schedule,
        mailer,
        Email(to=[], subject=f"Vita report: {schedule.name}", text=body, html=html,
              attachments=attachments),
    )  # fmt: skip
    return Outcome("sent", _sent_message(count, db, schedule), recipients=count)


def _esc(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


# ---------- alerts ----------


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def alert_value(session_factory: SessionFactory, db: Session, schedule: Schedule) -> float | None:
    """The number an alert watches: a chart's number, or the SQL's first cell. None = no rows."""
    if schedule.chart_id:
        chart = db.get(Chart, schedule.chart_id)
        if chart is None:
            raise Stop("The chart was deleted.")
        result = chart_result(session_factory, chart)
        if not result["rows"]:
            return None
        row = result["rows"][0]
        for name, cell in zip(result["columns"], row, strict=False):
            if not name.startswith("__") and _number(cell) is not None:
                return _number(cell)
        raise Failed(f'"{chart.name}" didn\'t return a number.')
    from app.api.connections import saved_connection_details

    conn = db.get(Connection, schedule.connection_id) if schedule.connection_id else None
    if conn is None or not schedule.sql:
        raise Stop("The connection was deleted.")
    details = saved_connection_details(conn, schedule.project_id if conn.builtin else None)
    try:
        answer = run_query(details, schedule.sql, limit=1, timeout_seconds=DEFAULT_TIMEOUT_SECONDS)
    except QueryError as exc:
        raise Failed(f"The query failed: {exc.title or exc.message}") from None
    if not answer.rows:
        return None
    value = _number(answer.rows[0][0])
    if value is None:
        raise Failed("The query must return one number (its first column, first row).")
    return value


def condition_met(options: dict[str, Any], value: float | None, previous: float | None) -> bool:
    if value is None:
        return False
    threshold = float(options.get("threshold", 0))
    condition = options.get("condition", "above")
    if condition == "above":
        return value > threshold
    if condition == "below":
        return value < threshold
    # "change": by more than threshold % since the last check (in either direction).
    if previous is None:
        return False
    if previous == 0:
        return value != 0
    return abs(value - previous) / abs(previous) * 100 > threshold


def condition_text(options: dict[str, Any]) -> str:
    threshold = _fmt(float(options.get("threshold", 0)))
    condition = options.get("condition", "above")
    if condition == "above":
        return f"above {threshold}"
    if condition == "below":
        return f"below {threshold}"
    return f"changes by more than {threshold}%"


def _fmt(value: float | None) -> str:
    if value is None:
        return "no value"
    return f"{value:,.0f}" if value == int(value) else f"{value:,.4g}"


def _alert(
    session_factory: SessionFactory,
    db: Session,
    schedule: Schedule,
    mailer: Mailer,
    now: datetime,
) -> Outcome:
    options = schedule.options or {}
    previous = schedule.last_value
    value = alert_value(session_factory, db, schedule)
    met = condition_met(options, value, previous)
    if value is not None:
        schedule.last_value = value
    shown = _fmt(value)
    when = condition_text(options)
    link = link_for(schedule)

    if met and schedule.alert_state != "triggered":
        cooldown = timedelta(minutes=int(options.get("cooldown_minutes", 60)))
        last = schedule.last_notified_at
        if last is not None and now - last < cooldown:
            until = (last + cooldown).astimezone(UTC).strftime("%H:%M UTC")
            return Outcome(
                "checked", f"{shown}: {when}, but quiet until {until} (cooldown).", value
            )
        subject = f"Vita alert: {schedule.name}"
        text = f'"{schedule.name}" is {when}: the value is {shown}.\n\nOpen Vita: {link}'
        count = _send(db, schedule, mailer, Email(to=[], subject=subject, text=text))
        schedule.alert_state = "triggered"
        schedule.last_notified_at = now
        message = _sent_message(count, db, schedule, f"Triggered ({shown}). ")
        return Outcome("sent", message, value, count)

    if met:
        return Outcome("checked", f"{shown}: still {when} (already sent).", value)

    if schedule.alert_state == "triggered":
        schedule.alert_state = "normal"
        if options.get("notify_back_to_normal"):
            subject = f"Vita alert: {schedule.name} is back to normal"
            text = (
                f'"{schedule.name}" is back to normal: the value is {shown}.\n\nOpen Vita: {link}'
            )
            count = _send(db, schedule, mailer, Email(to=[], subject=subject, text=text))
            message = _sent_message(count, db, schedule, f"Back to normal ({shown}). ")
            return Outcome("sent", message, value, count)
        return Outcome("checked", f"{shown}: back to normal (no email asked for).", value)

    if value is None:
        return Outcome("checked", "No data: nothing to compare.", None)
    return Outcome("checked", f"{shown}: normal.", value)
