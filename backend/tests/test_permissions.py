"""Part 18: users, roles and the permission matrix.

Every endpoint group is called by a Viewer, an Editor, an Owner and an outsider (a user who
isn't a member) of one project. Expected: "ok" (allowed: anything but 401 / 403 / 404),
403 (a member whose role is too low) or 404 (not a member: as if it didn't exist).
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.main import app
from app.models import Connection, Upload
from app.permissions import check_uploads_sql
from tests.conftest import TEST_PASSWORD

NEW_PASSWORD = "a brand new password"
ROLES = ("viewer", "editor", "owner", "outsider")


@dataclass
class World:
    admin: TestClient
    project: int
    other_project: int
    connection: int
    dataset: int
    chart: int
    other_chart: int  # in the project, not on the dashboard
    dashboard: int
    saved_query: int
    upload: int
    admin_id: int


def _ok(response: Any) -> Any:
    assert response.status_code < 300, response.text
    return response.json() if response.content else None


def chart_query(dataset: int, **changes: Any) -> dict[str, Any]:
    query: dict[str, Any] = {"dataset_id": dataset, "metrics": ["count"], "dimensions": ["status"]}
    query.update(changes)
    return query


def new_user(admin: TestClient, email: str, is_admin: bool = False) -> int:
    body = {"name": email.split("@")[0], "email": email, "password": TEST_PASSWORD}
    return int(_ok(admin.post("/api/users", json={**body, "is_admin": is_admin}))["id"])


def login_as(email: str) -> TestClient:
    """A new browser for this user, logged in, with the temporary password changed."""
    browser = TestClient(app, base_url="http://localhost")
    _ok(browser.post("/api/auth/login", json={"username": email, "password": TEST_PASSWORD}))
    _ok(
        browser.post(
            "/api/auth/password",
            json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD},
        )
    )
    return browser


@pytest.fixture
def world(
    client: TestClient,
    sampledb_payload: Callable[..., dict[str, Any]],
    session_factory: sessionmaker[Session],
) -> World:
    project = _ok(client.post("/api/projects", json={"name": "Team"}))["id"]
    other = _ok(client.post("/api/projects", json={"name": "Elsewhere"}))["id"]
    conn = _ok(client.post("/api/connections", json=sampledb_payload(project_id=project)))["id"]
    dataset = _ok(
        client.post(
            "/api/datasets",
            json={
                "name": "Orders",
                "connection_id": conn,
                "kind": "table",
                "schema": "sales",
                "table_name": "orders",
                "project_id": project,
            },
        )
    )["id"]
    params = {"query": chart_query(dataset), "display": {}}
    chart = _ok(
        client.post("/api/charts", json={"name": "By status", "viz_type": "bar", "params": params})
    )["id"]
    other_chart = _ok(
        client.post("/api/charts", json={"name": "Unused", "viz_type": "bar", "params": params})
    )["id"]
    dashboard = _ok(
        client.post(
            "/api/dashboards",
            json={
                "name": "Sales",
                "project_id": project,
                "layout": [
                    {
                        "id": "t1",
                        "type": "chart",
                        "chart_id": chart,
                        "x": 0,
                        "y": 0,
                        "w": 12,
                        "h": 16,
                    }
                ],
                "filters": [
                    {"id": "f_status", "kind": "values", "column": "status", "dataset_id": dataset},
                    {"id": "f_time", "kind": "time"},
                ],
                "cross_filtering": True,
            },
        )
    )["id"]
    saved = _ok(
        client.post(
            "/api/saved-queries",
            json={"name": "Q", "connection_id": conn, "sql": "SELECT 1", "project_id": project},
        )
    )["id"]
    with session_factory() as db:
        upload = Upload(
            project_id=project,
            token="t" * 32,
            file_name="a.csv",
            file_size=1,
            file_kind="csv",
            status="cancelled",
        )
        db.add(upload)
        db.commit()
        upload_id = upload.id
    admin_id = _ok(client.get("/api/auth/me"))["id"]
    return World(
        client,
        project,
        other,
        conn,
        dataset,
        chart,
        other_chart,
        dashboard,
        saved,
        upload_id,
        admin_id,
    )


@pytest.fixture
def as_role(world: World) -> Iterator[Callable[[str], TestClient]]:
    browsers: list[TestClient] = []

    def make(role: str) -> TestClient:
        email = f"{role}@example.com"
        user_id = new_user(world.admin, email)
        if role != "outsider":
            _ok(
                world.admin.put(
                    f"/api/projects/{world.project}/members/{user_id}", json={"role": role}
                )
            )
        browser = login_as(email)
        browsers.append(browser)
        return browser

    yield make
    for browser in browsers:
        browser.close()


# ---------- the matrix ----------

OK = "ok"


@dataclass
class Case:
    name: str
    method: str
    path: Callable[[World], str]
    expect: tuple[Any, Any, Any, Any]  # viewer, editor, owner, outsider
    body: Callable[[World], Any] | None = None


EDIT = (403, OK, OK, 404)  # editors and owners
OWN = (403, 403, OK, 404)  # owners only
VIEW = (OK, OK, OK, 404)  # every member
ADMIN = (403, 403, 403, 403)  # admins only


def _chart_in(w: World) -> dict[str, Any]:
    return {
        "name": "New chart",
        "viz_type": "bar",
        "params": {"query": chart_query(w.dataset), "display": {}},
    }


def _conn_in(w: World) -> dict[str, Any]:
    return {
        "name": "Another",
        "db_type": "postgresql",
        "host": "sampledb",
        "port": 5432,
        "database": "x",
        "username": "x",
        "password": "",
        "project_id": w.project,
    }


CASES = [
    # projects
    Case("project get", "GET", lambda w: f"/api/projects/{w.project}", VIEW),
    Case(
        "project rename",
        "PUT",
        lambda w: f"/api/projects/{w.project}",
        OWN,
        lambda w: {"name": "Team 2"},
    ),
    Case(
        "project draft",
        "PUT",
        lambda w: f"/api/projects/{w.project}/setup-draft",
        EDIT,
        lambda w: {"draft": {"step": 1}},
    ),
    Case("project delete", "DELETE", lambda w: f"/api/projects/{w.project}?confirm=Team", OWN),
    Case("members list", "GET", lambda w: f"/api/projects/{w.project}/members", VIEW),
    Case(
        "members candidates", "GET", lambda w: f"/api/projects/{w.project}/members/candidates", OWN
    ),
    Case(
        "member set",
        "PUT",
        lambda w: f"/api/projects/{w.project}/members/{w.admin_id}",
        OWN,
        lambda w: {"role": "editor"},
    ),
    Case(
        "member remove", "DELETE", lambda w: f"/api/projects/{w.project}/members/{w.admin_id}", OWN
    ),
    # connections
    Case("connections list", "GET", lambda w: f"/api/connections?project_id={w.project}", EDIT),
    Case("connection create", "POST", lambda w: "/api/connections", OWN, _conn_in),
    Case("connection get", "GET", lambda w: f"/api/connections/{w.connection}", EDIT),
    Case(
        "connection update",
        "PUT",
        lambda w: f"/api/connections/{w.connection}",
        OWN,
        lambda w: {**_conn_in(w), "name": "Renamed"},
    ),
    Case("connection delete", "DELETE", lambda w: f"/api/connections/{w.connection}", OWN),
    Case("connection test", "POST", lambda w: f"/api/connections/{w.connection}/test", EDIT),
    Case(
        "connection form test",
        "POST",
        lambda w: "/api/connections/test",
        OWN,
        lambda w: {**_conn_in(w), "connection_id": w.connection},
    ),
    Case("schemas", "GET", lambda w: f"/api/connections/{w.connection}/schemas", EDIT),
    Case("tables", "GET", lambda w: f"/api/connections/{w.connection}/schemas/sales/tables", EDIT),
    Case(
        "columns",
        "GET",
        lambda w: f"/api/connections/{w.connection}/schemas/sales/tables/orders/columns",
        EDIT,
    ),
    Case(
        "diagram", "GET", lambda w: f"/api/connections/{w.connection}/schemas/sales/diagram", EDIT
    ),
    # SQL Lab
    Case(
        "query",
        "POST",
        lambda w: "/api/query",
        EDIT,
        lambda w: {"connection_id": w.connection, "sql": "SELECT 1"},
    ),
    Case("saved queries list", "GET", lambda w: f"/api/saved-queries?project_id={w.project}", EDIT),
    Case(
        "saved query create",
        "POST",
        lambda w: "/api/saved-queries",
        EDIT,
        lambda w: {"name": "Q2", "sql": "SELECT 2", "connection_id": w.connection},
    ),
    Case("saved query get", "GET", lambda w: f"/api/saved-queries/{w.saved_query}", EDIT),
    Case(
        "saved query update",
        "PUT",
        lambda w: f"/api/saved-queries/{w.saved_query}",
        EDIT,
        lambda w: {"name": "Q3", "sql": "SELECT 3", "connection_id": w.connection},
    ),
    Case("saved query delete", "DELETE", lambda w: f"/api/saved-queries/{w.saved_query}", EDIT),
    # datasets
    Case("datasets list", "GET", lambda w: f"/api/datasets?project_id={w.project}", EDIT),
    Case(
        "dataset create",
        "POST",
        lambda w: "/api/datasets",
        EDIT,
        lambda w: {
            "name": "Customers",
            "connection_id": w.connection,
            "kind": "table",
            "schema": "sales",
            "table_name": "customers",
        },
    ),
    Case("dataset get", "GET", lambda w: f"/api/datasets/{w.dataset}", VIEW),
    Case(
        "dataset update",
        "PUT",
        lambda w: f"/api/datasets/{w.dataset}",
        EDIT,
        lambda w: {"name": "Orders 2"},
    ),
    Case("dataset delete", "DELETE", lambda w: f"/api/datasets/{w.dataset}", EDIT),
    Case("dataset sync", "POST", lambda w: f"/api/datasets/{w.dataset}/sync", EDIT),
    Case("dataset preview", "GET", lambda w: f"/api/datasets/{w.dataset}/preview", EDIT),
    Case(
        "dataset values", "GET", lambda w: f"/api/datasets/{w.dataset}/values?column=status", EDIT
    ),
    Case(
        "dataset values of a filter",
        "GET",
        lambda w: f"/api/datasets/{w.dataset}/values?column=status&dashboard_id={w.dashboard}",
        VIEW,
    ),
    Case(
        "dataset time extent",
        "GET",
        lambda w: f"/api/datasets/{w.dataset}/time-extent?column=order_date",
        VIEW,
    ),
    Case(
        "metric create",
        "POST",
        lambda w: f"/api/datasets/{w.dataset}/metrics",
        EDIT,
        lambda w: {"name": "n", "expression": "COUNT(*)"},
    ),
    Case(
        "metric validate",
        "POST",
        lambda w: f"/api/datasets/{w.dataset}/metrics/validate",
        EDIT,
        lambda w: {"expression": "COUNT(*)"},
    ),
    # charts
    Case("charts list", "GET", lambda w: f"/api/charts?project_id={w.project}", VIEW),
    Case("chart create", "POST", lambda w: "/api/charts", EDIT, _chart_in),
    Case("chart get", "GET", lambda w: f"/api/charts/{w.chart}", VIEW),
    Case("chart update", "PUT", lambda w: f"/api/charts/{w.chart}", EDIT, _chart_in),
    Case("chart delete", "DELETE", lambda w: f"/api/charts/{w.other_chart}", EDIT),
    Case(
        "chart data, custom query",
        "POST",
        lambda w: "/api/chart-data",
        EDIT,
        lambda w: {"viz_type": "bar", "query": chart_query(w.dataset, dimensions=["channel"])},
    ),
    Case(
        "chart data, dashboard tile",
        "POST",
        lambda w: "/api/chart-data",
        VIEW,
        lambda w: {
            "viz_type": "bar",
            "query": chart_query(w.dataset),
            "chart_id": w.chart,
            "dashboard_id": w.dashboard,
        },
    ),
    # dashboards
    Case("dashboards list", "GET", lambda w: f"/api/dashboards?project_id={w.project}", VIEW),
    Case(
        "dashboard create",
        "POST",
        lambda w: "/api/dashboards",
        EDIT,
        lambda w: {"name": "New", "project_id": w.project},
    ),
    Case("dashboard get", "GET", lambda w: f"/api/dashboards/{w.dashboard}", VIEW),
    Case(
        "dashboard update",
        "PUT",
        lambda w: f"/api/dashboards/{w.dashboard}",
        EDIT,
        lambda w: {"name": "Sales 2"},
    ),
    Case("dashboard delete", "DELETE", lambda w: f"/api/dashboards/{w.dashboard}", EDIT),
    Case("dashboard duplicate", "POST", lambda w: f"/api/dashboards/{w.dashboard}/duplicate", EDIT),
    Case(
        "dashboard add chart",
        "POST",
        lambda w: f"/api/dashboards/{w.dashboard}/charts",
        EDIT,
        lambda w: {"chart_id": w.other_chart},
    ),
    # uploads
    Case("upload get", "GET", lambda w: f"/api/uploads/{w.upload}", EDIT),
    Case("upload cancel", "DELETE", lambda w: f"/api/uploads/{w.upload}", EDIT),
    # users (admins only)
    Case("users list", "GET", lambda w: "/api/users", ADMIN),
    Case(
        "user create",
        "POST",
        lambda w: "/api/users",
        ADMIN,
        lambda w: {"name": "Z", "email": "z@example.com", "password": TEST_PASSWORD},
    ),
    Case(
        "user reset password",
        "POST",
        lambda w: f"/api/users/{w.admin_id}/password",
        ADMIN,
        lambda w: {"password": TEST_PASSWORD},
    ),
]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_permission_matrix(
    world: World, as_role: Callable[[str], TestClient], case: Case, role: str
) -> None:
    browser = as_role(role)
    body = case.body(world) if case.body else None
    response = browser.request(case.method, case.path(world), json=body)
    expected = case.expect[ROLES.index(role)]
    if expected == OK:
        assert response.status_code not in (401, 403, 404), (role, response.text)
    else:
        assert response.status_code == expected, (role, response.status_code, response.text)


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_admin_may_do_everything(world: World, case: Case) -> None:
    body = case.body(world) if case.body else None
    response = world.admin.request(case.method, case.path(world), json=body)
    assert response.status_code not in (401, 403, 404), response.text


# ---------- the Viewer's chart data ----------


def _tile(w: World, **changes: Any) -> dict[str, Any]:
    body = {
        "viz_type": "bar",
        "query": chart_query(w.dataset),
        "chart_id": w.chart,
        "dashboard_id": w.dashboard,
    }
    body.update(changes)
    return body


def test_viewer_loads_dashboard_tiles_and_their_variants(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    viewer = as_role("viewer")
    allowed = [
        _tile(world),
        # A total without the dimension (big number style), the previous period, a range.
        _tile(world, viz_type="big_number", query=chart_query(world.dataset, dimensions=[])),
        _tile(
            world,
            query=chart_query(
                world.dataset, time={"column": None, "range": {"kind": "last_30_days"}}
            ),
        ),
        # The dashboard's own filters and a cross filter on a column the charts group by.
        _tile(
            world,
            dashboard_filters=[
                {"id": "f_status", "kind": "values", "column": "status", "values": ["paid"]}
            ],
        ),
        _tile(
            world,
            dashboard_filters=[
                {"id": "xf1", "kind": "values", "column": "status", "values": ["paid"]}
            ],
        ),
    ]
    for body in allowed:
        response = viewer.post("/api/chart-data", json=body)
        assert response.status_code == 200, (body, response.text)
        assert response.json()["sql"] == ""  # Viewers don't see the SQL


@pytest.mark.parametrize(
    "changes",
    [
        {"chart_id": None, "dashboard_id": None},  # a custom chart query
        {"dashboard_id": None},
        {"chart_id": "other"},  # a chart of the project that isn't on the dashboard
        {"query": "another dimension"},
        {"query": "another metric"},
        {"query": "more rows"},
        {"query": "a filter less"},
        {"viz_type": "table"},
        {"dashboard_filters": "a column nobody groups by"},
        {"dashboard_filters": "a range filter not on the dashboard"},
    ],
    ids=lambda c: next(iter(c.values())) or next(iter(c)),
)
def test_viewer_never_sends_a_custom_query(
    world: World, as_role: Callable[[str], TestClient], changes: dict[str, Any]
) -> None:
    viewer = as_role("viewer")
    w = world
    resolved: dict[str, Any] = {}
    for key, value in changes.items():
        if key == "chart_id" and value == "other":
            value = w.other_chart
        if key == "query":
            value = {
                "another dimension": chart_query(w.dataset, dimensions=["status", "channel"]),
                "another metric": chart_query(
                    w.dataset, metrics=[{"aggregate": "SUM", "column": "customer_id"}]
                ),
                "more rows": chart_query(w.dataset, row_limit=10_000),
                "a filter less": chart_query(
                    w.dataset, filters=[{"column": "status", "operator": "=", "value": "x"}]
                ),
            }[value]
        if key == "dashboard_filters":
            value = {
                "a column nobody groups by": [
                    {"id": "xf9", "kind": "values", "column": "customer_id", "values": [1]}
                ],
                "a range filter not on the dashboard": [
                    {"id": "r", "kind": "range", "column": "id", "min": 1}
                ],
            }[value]
        resolved[key] = value
    response = viewer.post("/api/chart-data", json=_tile(w, **resolved))
    assert response.status_code == 403, response.text


def test_viewer_values_only_for_the_dashboards_filters(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    viewer = as_role("viewer")
    base = f"/api/datasets/{world.dataset}/values"
    assert viewer.get(f"{base}?column=status&dashboard_id={world.dashboard}").status_code == 200
    assert viewer.get(f"{base}?column=channel&dashboard_id={world.dashboard}").status_code == 403
    assert viewer.get(f"{base}?column=status").status_code == 403


# ---------- accounts ----------


def test_temporary_password_must_be_changed_first(world: World) -> None:
    new_user(world.admin, "new@example.com")
    browser = TestClient(app, base_url="http://localhost")
    me = _ok(
        browser.post(
            "/api/auth/login", json={"username": "NEW@example.com", "password": TEST_PASSWORD}
        )
    )
    assert me["must_change_password"] is True
    blocked = browser.get("/api/projects")
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "password_change_required"
    assert browser.get("/api/auth/me").status_code == 200
    same = browser.post(
        "/api/auth/password",
        json={"current_password": TEST_PASSWORD, "new_password": TEST_PASSWORD},
    )
    assert same.status_code == 400
    _ok(
        browser.post(
            "/api/auth/password",
            json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD},
        )
    )
    assert _ok(browser.get("/api/projects")) == []  # a member of nothing yet
    browser.close()


def test_users_change_their_own_name(world: World, as_role: Callable[[str], TestClient]) -> None:
    editor = as_role("editor")
    assert _ok(editor.put("/api/auth/me", json={"name": "Edith"}))["name"] == "Edith"
    users = {u["email"]: u for u in _ok(world.admin.get("/api/users"))}
    assert users["editor@example.com"]["name"] == "Edith"


def test_disable_and_reset_log_the_user_out(world: World) -> None:
    user_id = new_user(world.admin, "d@example.com")
    browser = login_as("d@example.com")
    assert browser.get("/api/projects").status_code == 200

    reset = _ok(
        world.admin.post(f"/api/users/{user_id}/password", json={"password": "temporary again"})
    )
    assert reset["must_change_password"] is True
    assert browser.get("/api/projects").status_code == 401  # logged out everywhere
    browser.close()

    body = {"name": "d", "email": "d@example.com", "is_admin": False, "is_disabled": True}
    _ok(world.admin.put(f"/api/users/{user_id}", json=body))
    again = TestClient(app, base_url="http://localhost")
    refused = again.post(
        "/api/auth/login", json={"username": "d@example.com", "password": "temporary again"}
    )
    assert refused.status_code == 403
    assert "disabled" in refused.json()["detail"]
    wrong = again.post(
        "/api/auth/login", json={"username": "d@example.com", "password": "nope nope"}
    )
    assert wrong.status_code == 401  # a wrong password says nothing about the account
    again.close()


def test_admin_cant_lock_themselves_out(world: World) -> None:
    body = {"name": "Tester", "email": "t@example.com", "is_admin": False, "is_disabled": False}
    assert world.admin.put(f"/api/users/{world.admin_id}", json=body).status_code == 400
    taken = {"name": "Twin", "email": "editor@example.com", "password": TEST_PASSWORD}
    new_user(world.admin, "editor@example.com")
    assert world.admin.post("/api/users", json=taken).status_code == 409


def test_projects_home_shows_only_the_users_projects(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    viewer = as_role("viewer")
    projects = _ok(viewer.get("/api/projects"))
    assert [(p["id"], p["role"]) for p in projects] == [(world.project, "viewer")]
    assert viewer.get(f"/api/projects/{world.other_project}").status_code == 404
    # Lists without a project are filtered too; an admin sees every project.
    assert {d["project_id"] for d in _ok(viewer.get("/api/dashboards"))} == {world.project}
    assert {c["project_id"] for c in _ok(viewer.get("/api/charts"))} == {world.project}
    assert len(_ok(world.admin.get("/api/projects"))) == 2


def test_the_creator_of_a_project_is_its_owner(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    outsider = as_role("outsider")
    mine = _ok(outsider.post("/api/projects", json={"name": "Mine"}))
    assert mine["role"] == "owner"
    members = _ok(outsider.get(f"/api/projects/{mine['id']}/members"))
    assert [(m["username"], m["role"]) for m in members] == [("outsider@example.com", "owner")]


def test_a_project_keeps_an_owner(world: World, as_role: Callable[[str], TestClient]) -> None:
    owner = as_role("owner")
    path = f"/api/projects/{world.project}/members"
    # The admin created it (an owner too): the owner may demote the admin, then not themselves.
    _ok(owner.put(f"{path}/{world.admin_id}", json={"role": "viewer"}))
    owner_id = next(m["user_id"] for m in _ok(owner.get(path)) if m["role"] == "owner")
    assert owner.put(f"{path}/{owner_id}", json={"role": "editor"}).status_code == 409
    assert owner.delete(f"{path}/{owner_id}").status_code == 409


def test_members_panel_adds_changes_and_removes(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    owner = as_role("owner")
    person = new_user(world.admin, "p@example.com")
    path = f"/api/projects/{world.project}/members"
    assert person in [c["user_id"] for c in _ok(owner.get(f"{path}/candidates"))]
    added = _ok(owner.put(f"{path}/{person}", json={"role": "viewer"}))
    assert ("p@example.com", "viewer") in [(m["username"], m["role"]) for m in added]
    changed = _ok(owner.put(f"{path}/{person}", json={"role": "editor"}))
    assert ("p@example.com", "editor") in [(m["username"], m["role"]) for m in changed]
    removed = _ok(owner.delete(f"{path}/{person}"))
    assert person not in [m["user_id"] for m in removed]


def test_query_history_is_per_user(world: World, as_role: Callable[[str], TestClient]) -> None:
    editor = as_role("editor")
    _ok(editor.post("/api/query", json={"connection_id": world.connection, "sql": "SELECT 41"}))
    _ok(
        world.admin.post("/api/query", json={"connection_id": world.connection, "sql": "SELECT 42"})
    )
    assert [i["sql"] for i in _ok(editor.get("/api/query-history"))["items"]] == ["SELECT 41"]
    assert len(_ok(world.admin.get("/api/query-history"))["items"]) == 2


# ---------- the Uploads database ----------


@pytest.mark.parametrize(
    ("sql", "allowed"),
    [
        ("SELECT * FROM uploads.mine", True),
        ("SELECT * FROM mine WHERE x > 1", True),
        ("WITH t AS (SELECT * FROM mine) SELECT * FROM t", True),
        ("SELECT * FROM uploads.theirs", False),
        ("SELECT * FROM mine JOIN theirs USING (id)", False),
        ("SELECT * FROM pg_catalog.pg_tables", False),
        ("SELECT query_to_xml('select * from uploads.theirs', true, false, '')", False),
        ("SELECT * FROM (SELECT * FROM theirs) AS s", False),
    ],
)
def test_uploads_sql_only_names_the_users_tables(
    monkeypatch: pytest.MonkeyPatch, sql: str, allowed: bool
) -> None:
    from fastapi import HTTPException

    import app.permissions as permissions

    monkeypatch.setattr(permissions, "uploads_tables", lambda db, user: {"mine"})
    conn = Connection(builtin="uploads")
    if allowed:
        check_uploads_sql(None, None, conn, sql)  # type: ignore[arg-type]
    else:
        with pytest.raises(HTTPException) as caught:
            check_uploads_sql(None, None, conn, sql)  # type: ignore[arg-type]
        assert caught.value.status_code == 403
