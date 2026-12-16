"""Scheduled reports and alerts (Part 19): `/api/schedules`.

Editors and Owners of a project create, edit, pause / resume, delete and "Send now" its
schedules. A Viewer sees only the schedules sent to them (read-only). A schedule runs as
the last person who saved or resumed it (`owner_id`); the scheduler service does the
timed runs (app/scheduler.py), "Send now" runs here, in the request.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.activity import record
from app.api.auth import CurrentUser
from app.api.charts import _get_or_404 as get_chart_or_404
from app.api.connections import connection_for
from app.api.dashboards import _get_or_404 as get_dashboard_or_404
from app.db import get_db
from app.models import Chart, Connection, Dashboard, ProjectMember, Schedule, ScheduleRun, User
from app.permissions import RANK, project_ids, require_role, role_in
from app.query import QueryError
from app.query.validate import prepare_sql
from app.schedules.runner import (
    execute,
    start_manual_run,
    timing_of,
    user_email,
)
from app.schedules.timing import describe, next_run
from app.schemas.schedules import RecipientOut, RunOut, ScheduleIn, ScheduleOut
from app.settings_store import get_setting

router = APIRouter(prefix="/api/schedules", tags=["schedules"])

DbSession = Annotated[Session, Depends(get_db)]

NOT_FOUND = "Schedule not found"
ALERT_CHARTS = ("big_number", "gauge")


# ---------- reading ----------


def _can_see(db: Session, user: User, schedule: Schedule) -> bool:
    role = role_in(db, user, schedule.project_id)
    if role is None:
        return False
    return RANK[role] >= RANK["editor"] or user.id in (schedule.recipient_user_ids or [])


def _get_or_404(db: Session, schedule_id: int, user: User, edit: bool = False) -> Schedule:
    schedule = db.get(Schedule, schedule_id)
    if schedule is None or not _can_see(db, user, schedule):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    if edit:
        require_role(db, user, schedule.project_id, "editor", NOT_FOUND)
    return schedule


def _target_name(db: Session, schedule: Schedule) -> str:
    if schedule.dashboard_id:
        dashboard = db.get(Dashboard, schedule.dashboard_id)
        return dashboard.name if dashboard else "(deleted dashboard)"
    if schedule.chart_id:
        chart = db.get(Chart, schedule.chart_id)
        return chart.name if chart else "(deleted chart)"
    conn = db.get(Connection, schedule.connection_id) if schedule.connection_id else None
    return f"SQL on {conn.name}" if conn else "SQL"


def _run_out(run: ScheduleRun) -> RunOut:
    return RunOut(
        id=run.id,
        trigger=run.trigger,
        status=run.status,
        message=run.message,
        value=run.value,
        recipients=run.recipients,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def _out(db: Session, schedule: Schedule, user: User) -> ScheduleOut:
    options = schedule.options or {}
    people: list[RecipientOut] = []
    for user_id in schedule.recipient_user_ids or []:
        person = db.get(User, user_id)
        if person is not None:
            people.append(
                RecipientOut(id=person.id, name=person.name or person.username,
                             email=user_email(person))
            )  # fmt: skip
    owner = db.get(User, schedule.owner_id) if schedule.owner_id else None
    last = db.scalar(
        select(ScheduleRun)
        .where(ScheduleRun.schedule_id == schedule.id)
        .order_by(ScheduleRun.id.desc())
        .limit(1)
    )
    role = role_in(db, user, schedule.project_id)
    return ScheduleOut(
        id=schedule.id,
        project_id=schedule.project_id,
        kind=schedule.kind,
        name=schedule.name,
        dashboard_id=schedule.dashboard_id,
        chart_id=schedule.chart_id,
        connection_id=schedule.connection_id,
        sql=schedule.sql,
        target_name=_target_name(db, schedule),
        recipient_user_ids=list(schedule.recipient_user_ids or []),
        recipient_emails=list(schedule.recipient_emails or []),
        recipients=people,
        frequency=schedule.frequency,
        every_minutes=schedule.every_minutes,
        time_of_day=schedule.time_of_day,
        weekdays=list(schedule.weekdays or []),
        day_of_month=schedule.day_of_month,
        timezone=schedule.timezone,
        schedule_text=describe(timing_of(schedule)),
        include_csv=bool(options.get("include_csv", True)),
        condition=options.get("condition", "above"),
        threshold=float(options.get("threshold", 0)),
        notify_back_to_normal=bool(options.get("notify_back_to_normal", False)),
        cooldown_minutes=int(options.get("cooldown_minutes", 60)),
        is_paused=schedule.is_paused,
        stopped_reason=schedule.stopped_reason,
        next_run_at=schedule.next_run_at,
        last_run_at=schedule.last_run_at,
        last_run=_run_out(last) if last else None,
        alert_state=schedule.alert_state,
        last_value=schedule.last_value,
        owner_name=(owner.name or owner.username) if owner else None,
        created_at=schedule.created_at,
        can_edit=role is not None and RANK[role] >= RANK["editor"],
    )


@router.get("", response_model=list[ScheduleOut])
def list_schedules(
    db: DbSession,
    user: CurrentUser,
    project_id: int | None = None,
    dashboard_id: int | None = None,
    chart_id: int | None = None,
) -> list[ScheduleOut]:
    """Editors see every schedule of their projects, Viewers those sent to them."""
    query = select(Schedule).order_by(func.lower(Schedule.name), Schedule.id)
    allowed = project_ids(db, user)
    if allowed is not None:
        query = query.where(Schedule.project_id.in_(allowed))
    if project_id is not None:
        query = query.where(Schedule.project_id == project_id)
    if dashboard_id is not None:
        query = query.where(Schedule.dashboard_id == dashboard_id)
    if chart_id is not None:
        query = query.where(Schedule.chart_id == chart_id)
    return [_out(db, s, user) for s in db.scalars(query) if _can_see(db, user, s)]


@router.get("/recipients", response_model=list[RecipientOut])
def list_recipients(project_id: int, db: DbSession, user: CurrentUser) -> list[RecipientOut]:
    """Who a schedule of the project can go to: its active members and the admins (Editors
    ask, to fill the recipients picker)."""
    require_role(db, user, project_id, "editor", "Project not found")
    member_ids = select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    people = db.scalars(
        select(User)
        .where(User.is_disabled.is_(False), User.id.in_(member_ids) | User.is_admin.is_(True))
        .order_by(func.lower(User.name), User.id)
    )
    return [RecipientOut(id=p.id, name=p.name or p.username, email=user_email(p)) for p in people]


@router.get("/{schedule_id}", response_model=ScheduleOut)
def get_schedule(schedule_id: int, db: DbSession, user: CurrentUser) -> ScheduleOut:
    return _out(db, _get_or_404(db, schedule_id, user), user)


@router.get("/{schedule_id}/runs", response_model=list[RunOut])
def list_runs(schedule_id: int, db: DbSession, user: CurrentUser) -> list[RunOut]:
    """The run history, newest first (the last 100)."""
    _get_or_404(db, schedule_id, user)
    runs = db.scalars(
        select(ScheduleRun)
        .where(ScheduleRun.schedule_id == schedule_id)
        .order_by(ScheduleRun.id.desc())
        .limit(100)
    )
    return [_run_out(r) for r in runs]


# ---------- writing ----------


def _project_of(db: Session, user: User, payload: ScheduleIn) -> int:
    """The project of what it reads, after checking the user is an Editor there."""
    if payload.dashboard_id is not None:
        return get_dashboard_or_404(db, payload.dashboard_id, user, "editor").project_id
    if payload.chart_id is not None:
        chart = get_chart_or_404(db, payload.chart_id, user, "editor")
        if payload.kind == "alert" and chart.viz_type not in ALERT_CHARTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "An alert watches one number: pick a big number or a gauge chart.",
            )
        return chart.project_id
    assert payload.connection_id is not None
    assert payload.sql is not None
    conn = connection_for(db, user, payload.connection_id)
    project_id = conn.project_id if conn.project_id is not None else payload.project_id
    if project_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pick the project this alert is for.")
    require_role(db, user, project_id, "editor", "Project not found")
    try:
        prepare_sql(payload.sql, conn.db_type, 1)
    except QueryError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"The SQL: {error.message}") from None
    return project_id


def _recipients(db: Session, project_id: int, payload: ScheduleIn) -> tuple[list[int], list[str]]:
    """Members of the project, and outside addresses (only if the admin allows them). An
    address of a Vita user counts as that user."""
    user_ids = list(dict.fromkeys(payload.recipient_user_ids))
    outside: list[str] = []
    for address in payload.recipient_emails:
        known = db.scalar(
            select(User).where(
                (func.lower(User.email) == address) | (func.lower(User.username) == address)
            )
        )
        if known is not None:
            if known.id not in user_ids:
                user_ids.append(known.id)
        else:
            outside.append(address)
    for user_id in user_ids:
        person = db.get(User, user_id)
        if person is None or person.is_disabled or role_in(db, person, project_id) is None:
            who = (person.name or person.username) if person else f"User {user_id}"
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"{who} isn't an active member of this project."
            )
    if outside and not get_setting(db, "outside_emails"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Sending to people outside Vita is turned off (an admin setting): "
            + ", ".join(outside),
        )
    return user_ids, outside


def _apply(db: Session, schedule: Schedule, payload: ScheduleIn, user: User) -> None:
    project_id = _project_of(db, user, payload)
    if schedule.id is not None and project_id != schedule.project_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That belongs to another project.")
    user_ids, outside = _recipients(db, project_id, payload)
    schedule.project_id = project_id
    schedule.kind = payload.kind
    schedule.name = payload.name.strip()
    schedule.dashboard_id = payload.dashboard_id
    schedule.chart_id = payload.chart_id
    schedule.connection_id = payload.connection_id
    schedule.sql = payload.sql if payload.connection_id is not None else None
    schedule.recipient_user_ids = user_ids
    schedule.recipient_emails = outside
    schedule.frequency = payload.frequency
    schedule.every_minutes = payload.every_minutes if payload.frequency == "every" else None
    schedule.time_of_day = payload.time_of_day
    schedule.weekdays = payload.weekdays if payload.frequency == "weekly" else []
    schedule.day_of_month = payload.day_of_month if payload.frequency == "monthly" else None
    schedule.timezone = payload.timezone
    if payload.kind == "report":
        schedule.options = {"include_csv": payload.include_csv}
    else:
        schedule.options = {
            "condition": payload.condition,
            "threshold": payload.threshold,
            "notify_back_to_normal": payload.notify_back_to_normal,
            "cooldown_minutes": payload.cooldown_minutes,
        }
        # A changed alert starts over: normal, no previous value.
        schedule.alert_state = "normal"
        schedule.last_value = None
    # Whoever saves it runs it from now on, with their own access.
    schedule.owner_id = user.id
    schedule.stopped_reason = None
    schedule.next_run_at = next_run(timing_of(schedule), datetime.now(UTC))


@router.post("", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(payload: ScheduleIn, db: DbSession, user: CurrentUser) -> ScheduleOut:
    schedule = Schedule(created_by=user.id, is_paused=False, alert_state="normal")
    _apply(db, schedule, payload, user)
    db.add(schedule)
    db.flush()
    record(db, user, schedule.project_id, "created", "schedule", schedule.id, schedule.name,
           f"{schedule.kind}, {describe(timing_of(schedule))}")  # fmt: skip
    db.commit()
    return _out(db, schedule, user)


@router.put("/{schedule_id}", response_model=ScheduleOut)
def update_schedule(
    schedule_id: int, payload: ScheduleIn, db: DbSession, user: CurrentUser
) -> ScheduleOut:
    schedule = _get_or_404(db, schedule_id, user, edit=True)
    if payload.kind != schedule.kind:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A report can't become an alert.")
    _apply(db, schedule, payload, user)
    record(db, user, schedule.project_id, "changed", "schedule", schedule.id, schedule.name)
    db.commit()
    return _out(db, schedule, user)


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: int, db: DbSession, user: CurrentUser) -> Response:
    schedule = _get_or_404(db, schedule_id, user, edit=True)
    record(db, user, schedule.project_id, "deleted", "schedule", schedule.id, schedule.name)
    db.delete(schedule)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{schedule_id}/pause", response_model=ScheduleOut)
def pause_schedule(schedule_id: int, db: DbSession, user: CurrentUser) -> ScheduleOut:
    schedule = _get_or_404(db, schedule_id, user, edit=True)
    if not schedule.is_paused:
        schedule.is_paused = True
        record(db, user, schedule.project_id, "paused", "schedule", schedule.id, schedule.name)
        db.commit()
    return _out(db, schedule, user)


@router.post("/{schedule_id}/resume", response_model=ScheduleOut)
def resume_schedule(schedule_id: int, db: DbSession, user: CurrentUser) -> ScheduleOut:
    """Runs again from the next time on (missed runs aren't caught up), as the person who
    resumed it: this is how a schedule stopped by its owner's lost access starts again."""
    schedule = _get_or_404(db, schedule_id, user, edit=True)
    schedule.is_paused = False
    schedule.stopped_reason = None
    schedule.owner_id = user.id
    schedule.next_run_at = next_run(timing_of(schedule), datetime.now(UTC))
    record(db, user, schedule.project_id, "resumed", "schedule", schedule.id, schedule.name)
    db.commit()
    return _out(db, schedule, user)


@router.post("/{schedule_id}/run", response_model=RunOut)
def send_now(schedule_id: int, db: DbSession, user: CurrentUser) -> RunOut:
    """Run it now ("Send now"; for an alert, "Check now": it emails only if it triggers).
    Its timing is unchanged. The result is in the run history too."""
    schedule = _get_or_404(db, schedule_id, user, edit=True)
    if schedule.stopped_reason:
        raise HTTPException(status.HTTP_409_CONFLICT, f"It is stopped: {schedule.stopped_reason}")
    actor_id = user.id
    run_id = start_manual_run(db, schedule, datetime.now(UTC))
    factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
    db.close()  # the run opens its own sessions; don't hold this one meanwhile
    run = execute(factory, schedule.id, run_id, actor_id=actor_id)
    return _run_out(run)
