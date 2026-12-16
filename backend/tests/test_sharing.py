"""Part 18 round 2: admin settings, dashboard share links, the activity log."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.main import app
from app.models import DashboardShare

# ruff: noqa: F811  (pytest fixtures imported from test_permissions)
from tests.test_permissions import World, _ok, _tile, as_role, chart_query, world  # noqa: F401


def anonymous() -> TestClient:
    return TestClient(app, base_url="http://localhost")


def share(w: World, **body: Any) -> dict[str, Any]:
    return dict(_ok(w.admin.post(f"/api/dashboards/{w.dashboard}/shares", json=body)))


# ---------- settings ----------


def test_settings_defaults_and_who_changes_them(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    owner = as_role("owner")
    assert _ok(owner.get("/api/settings")) == {
        "project_creation": "admins",
        "public_links": False,
        "outside_emails": False,
    }
    assert owner.put("/api/settings", json={"public_links": True}).status_code == 403
    assert owner.post("/api/projects", json={"name": "Mine"}).status_code == 403
    changed = _ok(world.admin.put("/api/settings", json={"project_creation": "everyone"}))
    assert changed["project_creation"] == "everyone"
    assert changed["public_links"] is False  # only that one
    assert owner.post("/api/projects", json={"name": "Mine"}).status_code == 201
    bad = world.admin.put("/api/settings", json={"project_creation": "nobody"})
    assert bad.status_code == 422


# ---------- share links ----------


def test_members_only_link(world: World, as_role: Callable[[str], TestClient]) -> None:
    viewer, outsider = as_role("viewer"), as_role("outsider")
    link = share(world)
    assert (link["is_public"], link["active"], link["expires_at"]) == (False, True, None)
    url = f"/api/shared/{link['token']}"

    with anonymous() as anon:
        assert anon.get(url).status_code == 401  # log in first
    assert outsider.get(url).status_code == 404  # not a member: as if it didn't exist
    opened = _ok(viewer.get(url))
    assert opened["dashboard"]["id"] == world.dashboard
    assert [c["id"] for c in opened["charts"]] == [world.chart]
    assert [d["id"] for d in opened["datasets"]] == [world.dataset]
    assert opened["role"] == "viewer"
    assert opened["datasets"][0]["sql"] is None  # no SQL through a link

    data = _ok(viewer.post(f"{url}/chart-data", json=_tile(world)))
    assert data["rows"] and data["sql"] == ""
    # Only the dashboard's own charts, as saved (or narrower).
    other = _tile(world, chart_id=world.other_chart)
    assert viewer.post(f"{url}/chart-data", json=other).status_code == 403
    custom = _tile(world, query=chart_query(world.dataset, dimensions=["customer_id"]))
    assert viewer.post(f"{url}/chart-data", json=custom).status_code == 403
    values = _ok(viewer.get(f"{url}/values?dataset_id={world.dataset}&column=status"))
    assert values["values"]
    assert viewer.get(f"{url}/values?dataset_id={world.dataset}&column=city").status_code == 403
    extent = viewer.get(f"{url}/time-extent?dataset_id={world.dataset}&column=order_date")
    assert extent.status_code == 200, extent.text


def test_revoke_and_expiry(
    world: World, as_role: Callable[[str], TestClient], session_factory: sessionmaker[Session]
) -> None:
    viewer, editor = as_role("viewer"), as_role("editor")
    assert viewer.post(f"/api/dashboards/{world.dashboard}/shares", json={}).status_code == 403
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    link = _ok(
        editor.post(f"/api/dashboards/{world.dashboard}/shares", json={"expires_at": tomorrow})
    )
    url = f"/api/shared/{link['token']}"
    assert viewer.get(url).status_code == 200

    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    refused = editor.post(f"/api/dashboards/{world.dashboard}/shares", json={"expires_at": past})
    assert refused.status_code == 400

    with session_factory() as db:  # time passes
        db.execute(
            update(DashboardShare).values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()
    assert viewer.get(url).status_code == 410
    assert viewer.post(f"{url}/chart-data", json=_tile(world)).status_code == 410

    second = share(world)
    assert viewer.get(f"/api/shared/{second['token']}").status_code == 200
    revoke = editor.delete(f"/api/dashboards/{world.dashboard}/shares/{second['id']}")
    assert revoke.status_code == 204
    assert viewer.get(f"/api/shared/{second['token']}").status_code == 410
    listed = {s["id"]: s for s in _ok(editor.get(f"/api/dashboards/{world.dashboard}/shares"))}
    assert listed[second["id"]]["revoked_at"] is not None and not listed[second["id"]]["active"]
    assert viewer.get("/api/shared/not-a-token").status_code == 404


def test_public_links_only_while_the_admin_allows_them(world: World) -> None:
    refused = world.admin.post(
        f"/api/dashboards/{world.dashboard}/shares", json={"is_public": True}
    )
    assert refused.status_code == 403
    _ok(world.admin.put("/api/settings", json={"public_links": True}))
    link = share(world, is_public=True)
    url = f"/api/shared/{link['token']}"
    with anonymous() as anon:
        opened = _ok(anon.get(url))
        assert opened["role"] is None
        dataset = opened["datasets"][0]
        assert dataset["sql"] is None and dataset["connection_name"] == ""
        assert all(m["expression"] == "" for m in dataset["metrics"])
        data = _ok(anon.post(f"{url}/chart-data", json=_tile(world)))
        assert data["rows"] and data["sql"] == ""
        custom = _tile(world, query=chart_query(world.dataset, dimensions=["customer_id"]))
        assert anon.post(f"{url}/chart-data", json=custom).status_code == 403
        # Nothing else opens without a login.
        assert anon.get(f"/api/dashboards/{world.dashboard}").status_code == 401

        _ok(world.admin.put("/api/settings", json={"public_links": False}))
        assert anon.get(url).status_code == 410  # off at once
        listed = _ok(world.admin.get(f"/api/dashboards/{world.dashboard}/shares"))
        assert listed[0]["active"] is False


# ---------- activity log ----------


def test_activity_log(world: World, as_role: Callable[[str], TestClient]) -> None:
    editor, viewer = as_role("editor"), as_role("viewer")
    chart = _ok(
        editor.post(
            "/api/charts",
            json={"name": "Counted", "dataset_id": world.dataset, "viz_type": "bar",
                  "params": {"query": chart_query(world.dataset), "display": {}}},
        )
    )  # fmt: skip
    _ok(editor.put(f"/api/charts/{chart['id']}", json={**chart, "name": "Counted 2"}))
    assert editor.delete(f"/api/charts/{chart['id']}").status_code == 204
    _ok(world.admin.put(f"/api/projects/{world.project}", json={"name": "Team B"}))
    share(world)

    assert viewer.get(f"/api/projects/{world.project}/activity").status_code == 403
    assert editor.get(f"/api/projects/{world.project}/activity").status_code == 403
    log = _ok(world.admin.get(f"/api/projects/{world.project}/activity"))
    lines = [(e["user_name"], e["action"], e["object_type"], e["object_name"]) for e in log]
    assert lines[:5] == [
        ("Tester", "shared", "dashboard", "Sales"),
        ("Tester", "changed", "project", "Team B"),
        ("editor", "deleted", "chart", "Counted 2"),
        ("editor", "changed", "chart", "Counted 2"),
        ("editor", "created", "chart", "Counted"),
    ]
    assert log[1]["detail"] == "renamed from Team"
    # Members added by the fixture are there too; another project's log is separate.
    assert ("Tester", "created", "member", "editor") in lines
    assert all(e["object_name"] != "Elsewhere" for e in log)
    older = _ok(
        world.admin.get(f"/api/projects/{world.project}/activity?before={log[1]['id']}&limit=2")
    )
    assert [e["id"] for e in older] == [log[2]["id"], log[3]["id"]]
