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
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.activity import record
from app.config import settings
from app.models import (
    Chart,
    Connection,
    Dashboard,
    Dataset,
    Project,
    Schedule,
    ScheduleRun,
    User,
)
from app.permissions import RANK, role_in
from app.query import DEFAULT_TIMEOUT_SECONDS, QueryError, run_query
from app.schedules.email_html import Design, Section, render_html, render_text
from app.schedules.mailer import Attachment, Email, InlineImage, Mailer, MailError, get_mailer
from app.schedules.numbers import ChartFormats, plural
from app.schedules.render import (
    Mode,
    RenderJob,
    RenderResult,
    create_token,
    end_token,
    get_renderer,
)
from app.schedules.timing import TimingSpec, next_run
from app.schemas.charts import AppliedDashboardFilter, ChartDataRequest, ChartQuery
from app.schemas.dashboards import DashboardFilterDef
from app.settings_store import get_setting

log = logging.getLogger(__name__)

# Charts shown as a value in the email (formatted like the chart), and table charts as a
# preview of their first rows. Every other chart is an image.
VALUE_VIZ = ("big_number", "gauge")
TABLE_ROWS = 10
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


def queue_manual_run(db: Session, schedule: Schedule, now: datetime, user_id: int) -> ScheduleRun:
    """A "Send now" run, queued for the scheduler (the web workers never send: they have no
    browser for chart images). The schedule's own timing is left alone."""
    run = ScheduleRun(
        schedule_id=schedule.id,
        trigger="manual",
        status="queued",
        started_at=now,
        requested_by=user_id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def claim_queued(db: Session, now: datetime) -> tuple[int, int, int | None] | None:
    """Claim one queued "Send now" run: (schedule id, run id, who asked), committed."""
    run = db.scalar(
        select(ScheduleRun)
        .where(ScheduleRun.status == "queued")
        .order_by(ScheduleRun.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if run is None:
        db.rollback()
        return None
    run.status = "running"
    run.started_at = now
    db.commit()
    return run.schedule_id, run.id, run.requested_by


def fail_stale_runs(db: Session, now: datetime) -> int:
    """Runs left "running" by a scheduler that stopped mid-run, and "Send now" runs no
    scheduler picked up, become failed."""
    stale = list(
        db.scalars(
            select(ScheduleRun).where(
                ScheduleRun.status.in_(("running", "queued")),
                ScheduleRun.started_at < now - STALE_RUN,
            )
        )
    )
    for run in stale:
        run.message = (
            "The scheduler stopped during this run."
            if run.status == "running"
            else "No scheduler picked it up (is the scheduler service running?)."
        )
        run.status = "failed"
        run.finished_at = now
    db.commit()
    return len(stale)


def tick(
    session_factory: SessionFactory,
    now: Callable[[], datetime] | None = None,
    mailer: Mailer | None = None,
) -> int:
    """Run the queued "Send now" runs, then every schedule that is due now; returns how many
    ran (this scheduler's share)."""
    clock = now or (lambda: datetime.now(UTC))
    count = 0
    while True:
        with session_factory() as db:
            queued = claim_queued(db, clock())
        if queued is None:
            break
        execute(session_factory, queued[0], queued[1], mailer, clock(), actor_id=queued[2])
        count += 1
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
            outcome = _run(session_factory, db, schedule, mailer, now, run_id)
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
    run_id: int,
) -> Outcome:
    problem = owner_problem(db, schedule)
    if problem:
        raise Stop(problem)
    context = RunContext(session_factory, db, schedule, mailer, now, run_id)
    if schedule.kind == "report":
        return _report(context)
    return _alert(context)


@dataclass
class RunContext:
    session_factory: SessionFactory
    db: Session
    schedule: Schedule
    mailer: Mailer
    now: datetime
    run_id: int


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


def _sent_message(
    count: int, db: Session, schedule: Schedule, prefix: str = "", problems: list[str] | None = None
) -> str:
    _, skipped = recipient_addresses(db, schedule)
    text = f"{prefix}Sent to {plural(count, 'person', 'people')}."
    if problems:
        text += " " + " ".join(problems)
    return text + (f" Left out: {', '.join(skipped)}." if skipped else "")


# ---------- the email around the content ----------


def link_for(schedule: Schedule) -> str:
    base = settings.vita_public_url.rstrip("/")
    project = f"{base}/projects/{schedule.project_id}"
    if schedule.dashboard_id:
        return f"{project}/dashboards/{schedule.dashboard_id}"
    if schedule.chart_id:
        return f"{project}/charts/{schedule.chart_id}"
    return f"{project}/reports"


def manage_link(schedule: Schedule) -> str:
    return f"{settings.vita_public_url.rstrip('/')}/projects/{schedule.project_id}/reports"


def local_time(schedule: Schedule, now: datetime) -> str:
    """ "Wednesday 16 December 2026, 08:00 (Africa/Casablanca)": the schedule's own zone."""
    try:
        zone = ZoneInfo(schedule.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    at = now.astimezone(zone)
    return f"{at:%A} {at.day} {at:%B %Y, %H:%M} ({schedule.timezone})"


def owner_name(db: Session, schedule: Schedule) -> str:
    owner = db.get(User, schedule.owner_id) if schedule.owner_id else None
    return (owner.name or owner.username) if owner else "someone"


def _design(ctx: RunContext, eyebrow: str, target: str, link_label: str) -> Design:
    return Design(
        eyebrow=eyebrow,
        title=ctx.schedule.name,
        subtitle=f"{target} · {local_time(ctx.schedule, ctx.now)}",
        link=link_for(ctx.schedule),
        link_label=link_label,
        owner=owner_name(ctx.db, ctx.schedule),
        manage_link=manage_link(ctx.schedule),
    )


def _email(subject: str, design: Design, attachments: list[Attachment],
           images: list[InlineImage]) -> Email:  # fmt: skip
    return Email(
        to=[],
        subject=subject,
        text=render_text(design),
        html=render_html(design),
        attachments=attachments,
        images=images,
    )


# ---------- charts ----------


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


def chart_title(chart: Chart) -> str:
    """The chart's own title (Customize) wins over its name, as on dashboards."""
    title = str(((chart.params or {}).get("display") or {}).get("title") or "").strip()
    return title or chart.name


def to_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    keep = [i for i, name in enumerate(columns) if not name.startswith("__")]
    writer.writerow([columns[i] for i in keep])
    for row in rows:
        writer.writerow(["" if row[i] is None else row[i] for i in keep])
    return ("﻿" + buffer.getvalue()).encode("utf-8")  # BOM: Excel reads UTF-8 right


def safe_filename(name: str, extension: str = ".csv") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]+", "", name).strip() or "data"
    return cleaned[:80] + extension


def table_section(title: str, result: dict[str, Any], formats: ChartFormats) -> Section:
    """A table chart in the email: the first rows, then "+N more rows"."""
    keep = [i for i, name in enumerate(result["columns"]) if not name.startswith("__")]
    names = [result["columns"][i] for i in keep]
    rows = result["rows"]
    shown = [
        [formats.cell(names[n], row[i]) for n, i in enumerate(keep)] for row in rows[:TABLE_ROWS]
    ]
    more = len(rows) - len(shown)
    more_text = None
    if more > 0:
        more_text = f"+{plural(more, 'more row')}" + (" (and more past the row limit)"
                                                       if result["truncated"] else "")  # fmt: skip
    elif not rows:
        more_text = "No rows."
    return Section(title, "table", columns=[formats.label(n) for n in names], rows=shown,
                   more=more_text)  # fmt: skip


def _cid(chart_id: int) -> str:
    return f"chart-{chart_id}@vita"


def render_charts(ctx: RunContext, mode: Mode, chart_ids: list[int]) -> RenderResult:
    """Draw charts in the scheduler's browser with a token for this run only (ended after)."""
    with ctx.session_factory() as tdb:
        token = create_token(
            tdb,
            run_id=ctx.run_id,
            project_id=ctx.schedule.project_id,
            user_id=ctx.schedule.owner_id,
            mode=mode,
            chart_ids=chart_ids,
            dashboard_id=ctx.schedule.dashboard_id,
            now=datetime.now(UTC),
        )
        tdb.commit()
    try:
        return get_renderer().render(RenderJob(token=token, mode=mode, chart_ids=chart_ids))
    except Exception as exc:  # a broken renderer never fails the email
        log.exception("Rendering failed")
        return RenderResult(error=str(exc) or type(exc).__name__)
    finally:
        with ctx.session_factory() as tdb:
            end_token(tdb, token, datetime.now(UTC))


# ---------- reports ----------


def _report_target(db: Session, schedule: Schedule) -> tuple[Dashboard | None, list[Chart], str]:
    if schedule.dashboard_id:
        dashboard = db.get(Dashboard, schedule.dashboard_id)
        if dashboard is None:
            raise Stop("The dashboard was deleted.")
        ids = [int(t["chart_id"]) for t in dashboard.layout or [] if t.get("type") == "chart"]
        by_id = {c.id: c for c in db.scalars(select(Chart).where(Chart.id.in_(ids)))}
        return dashboard, [by_id[i] for i in dict.fromkeys(ids) if i in by_id], dashboard.name
    chart = db.get(Chart, schedule.chart_id) if schedule.chart_id else None
    if chart is None:
        raise Stop("The chart was deleted.")
    return None, [chart], chart.name


def _report(ctx: RunContext) -> Outcome:
    db, schedule = ctx.db, ctx.schedule
    dashboard, charts, target = _report_target(db, schedule)
    options = schedule.options or {}
    fmt = options.get("format", "images")
    include_csv = fmt == "csv" or bool(options.get("include_csv", True))
    budget = settings.vita_email_max_mb * 1024 * 1024
    design = _design(ctx, "Report", target, "Open in Vita")
    attachments: list[Attachment] = []
    problems: list[str] = []
    csv_bytes = 0
    to_draw: list[int] = []
    sections: dict[int, Section] = {}

    for chart in charts:
        title = chart_title(chart)
        try:
            result = chart_result(ctx.session_factory, chart, dashboard)
        except Failed as exc:
            problems.append(str(exc))
            reason = str(exc).split(": ", 1)[-1]
            sections[chart.id] = Section(title, "note", note=f"Couldn't load it: {reason}",
                                         error=True)  # fmt: skip
            continue
        rows = len(result["rows"])
        count = plural(rows, "row") + (" (cut at the chart's row limit)" if result["truncated"]
                                       else "")  # fmt: skip
        if include_csv:
            content = to_csv(result["columns"], result["rows"])
            if csv_bytes + len(content) > budget:
                count += (
                    f" · too big to attach (over {settings.vita_email_max_mb} MB): open the link"
                )
            else:
                csv_bytes += len(content)
                attachments.append(Attachment(safe_filename(chart.name), content))
        formats = ChartFormats(chart.params or {}, db.get(Dataset, chart.dataset_id))
        if fmt != "images":
            sections[chart.id] = Section(title, "note", note=count)
        elif chart.viz_type in VALUE_VIZ:
            value, _ = formats.headline(result["columns"], (result["rows"] or [None])[0])
            sections[chart.id] = Section(title, "value", value=value)
        elif chart.viz_type == "table":
            sections[chart.id] = table_section(title, result, formats)
        else:
            sections[chart.id] = Section(title, "image", cid=_cid(chart.id))
            to_draw.append(chart.id)

    if charts and len(problems) == len(charts):
        raise Failed(" ".join(problems))  # nothing worth sending
    if problems:
        design.notes.append(f"{plural(len(problems), 'chart')} couldn't be loaded (below).")

    images: list[InlineImage] = []
    if to_draw:
        drawn = render_charts(ctx, "images", to_draw)
        for chart_id in to_draw:
            section = sections[chart_id]
            png = drawn.images.get(chart_id)
            if png:
                images.append(InlineImage(_cid(chart_id), png, f"chart-{chart_id}.png"))
                continue
            reason = drawn.error or drawn.failed.get(chart_id) or "couldn't be drawn"
            section.kind, section.cid = "note", None
            section.note, section.error = f"The image couldn't be made: {reason}.", True
            problems.append(f'"{section.title}": no image ({reason}).')
    pdf: Attachment | None = None
    if fmt == "pdf" and charts:
        drawn = render_charts(ctx, "pdf", [c.id for c in charts])
        if drawn.pdf:
            pdf = Attachment(safe_filename(target, ".pdf"), drawn.pdf, "application/pdf")
            design.intro = "The dashboard is attached as a PDF."
        else:
            reason = drawn.error or "it couldn't be made"
            design.notes.append(f"The PDF is missing: {reason}. Open the link to see it.")
            problems.append(f"No PDF ({reason}).")
    if fmt == "csv":
        design.intro = "The data is attached as CSV files." if attachments else None

    extra = sum(len(i.content) for i in images) + (len(pdf.content) if pdf else 0)
    if extra and (csv_bytes + extra) * 4 // 3 > budget:
        dropped = "Images were" if images else "The PDF was"
        design.notes.append(
            f"{dropped} left out: the email would have been over "
            f"{settings.vita_email_max_mb} MB. The values and the link are here."
        )
        for chart_id in to_draw:
            section = sections[chart_id]
            if section.kind == "image":
                section.kind, section.cid = "note", None
                section.note = "Image left out (the email was too big): open the link."
        problems.append(f"Images left out (over {settings.vita_email_max_mb} MB).")
        images, pdf = [], None
    if pdf:
        attachments.append(pdf)

    if not charts:
        design.intro = "This dashboard has no charts yet."
    design.sections = [sections[c.id] for c in charts if c.id in sections]
    email = _email(f"Vita report: {schedule.name}", design, attachments, images)
    sent = _send(db, schedule, ctx.mailer, email)
    return Outcome("sent", _sent_message(sent, db, schedule, problems=problems), recipients=sent)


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


def condition_text(options: dict[str, Any], shown: Callable[[float], str] | None = None) -> str:
    raw = float(options.get("threshold", 0))
    condition = options.get("condition", "above")
    if condition == "change":
        return f"changes by more than {_fmt(raw)}%"
    threshold = shown(raw) if shown else _fmt(raw)
    return f"{condition} {threshold}"


def _fmt(value: float | None) -> str:
    if value is None:
        return "no value"
    return f"{value:,.0f}" if value == int(value) else f"{value:,.4g}"


def _alert_formatter(db: Session, schedule: Schedule) -> tuple[Callable[[float | None], str], str]:
    """How the alert's numbers are shown (the chart's format for a chart alert), and what it
    watches (the chart's or the connection's name)."""
    chart = db.get(Chart, schedule.chart_id) if schedule.chart_id else None
    if chart is None:
        conn = db.get(Connection, schedule.connection_id) if schedule.connection_id else None
        return _fmt, f"SQL on {conn.name}" if conn else "SQL"
    formats = ChartFormats(chart.params or {}, db.get(Dataset, chart.dataset_id))
    names = formats.metric_names()

    def shown(value: float | None) -> str:
        if value is None:
            return "no value"
        return formats.format_metric(names[0], value) if names else _fmt(value)

    return shown, chart_title(chart)


def _alert_email(ctx: RunContext, value: float | None, previous: float | None, back: bool,
                 shown: Callable[[float | None], str], target: str) -> Email:  # fmt: skip
    options = ctx.schedule.options or {}
    when = condition_text(options, shown)
    design = _design(ctx, "Alert", target, "Open in Vita")
    design.status, design.status_good = ("Back to normal", True) if back else ("Triggered", False)
    design.intro = (
        f"“{ctx.schedule.name}” is back to normal: it's no longer {when}."
        if back
        else f"“{ctx.schedule.name}” is {when}."
    )
    design.facts = [
        ("Current value", shown(value)),
        ("Condition", f"Email when it's {when}"),
        ("Previous value", shown(previous) if previous is not None else "none yet"),
        ("Checked", local_time(ctx.schedule, ctx.now)),
    ]
    images: list[InlineImage] = []
    if ctx.schedule.chart_id:
        chart_id = ctx.schedule.chart_id
        drawn = render_charts(ctx, "images", [chart_id])
        png = drawn.images.get(chart_id)
        if png:
            images.append(InlineImage(_cid(chart_id), png, f"chart-{chart_id}.png"))
            design.sections = [Section(target, "image", cid=_cid(chart_id))]
        else:
            reason = drawn.error or drawn.failed.get(chart_id) or "couldn't be drawn"
            design.notes.append(f"The chart image couldn't be made: {reason}.")
    if sum(len(i.content) for i in images) * 4 // 3 > settings.vita_email_max_mb * 1024 * 1024:
        design.sections, images = [], []
        design.notes.append("The chart image was left out: it was too big for an email.")
    subject = f"Vita alert: {ctx.schedule.name}" + (" is back to normal" if back else "")
    return _email(subject, design, [], images)


def _alert(ctx: RunContext) -> Outcome:
    db, schedule, now = ctx.db, ctx.schedule, ctx.now
    options = schedule.options or {}
    previous = schedule.last_value
    value = alert_value(ctx.session_factory, db, schedule)
    met = condition_met(options, value, previous)
    if value is not None:
        schedule.last_value = value
    format_value, target = _alert_formatter(db, schedule)
    shown = format_value(value)
    when = condition_text(options, format_value)

    if met and schedule.alert_state != "triggered":
        cooldown = timedelta(minutes=int(options.get("cooldown_minutes", 60)))
        last = schedule.last_notified_at
        if last is not None and now - last < cooldown:
            until = (last + cooldown).astimezone(UTC).strftime("%H:%M UTC")
            return Outcome(
                "checked", f"{shown}: {when}, but quiet until {until} (cooldown).", value
            )
        email = _alert_email(ctx, value, previous, False, format_value, target)
        count = _send(db, schedule, ctx.mailer, email)
        schedule.alert_state = "triggered"
        schedule.last_notified_at = now
        message = _sent_message(count, db, schedule, f"Triggered ({shown}). ")
        return Outcome("sent", message, value, count)

    if met:
        return Outcome("checked", f"{shown}: still {when} (already sent).", value)

    if schedule.alert_state == "triggered":
        schedule.alert_state = "normal"
        if options.get("notify_back_to_normal"):
            email = _alert_email(ctx, value, previous, True, format_value, target)
            count = _send(db, schedule, ctx.mailer, email)
            message = _sent_message(count, db, schedule, f"Back to normal ({shown}). ")
            return Outcome("sent", message, value, count)
        return Outcome("checked", f"{shown}: back to normal (no email asked for).", value)

    if value is None:
        return Outcome("checked", "No data: nothing to compare.", None)
    return Outcome("checked", f"{shown}: normal.", value)
