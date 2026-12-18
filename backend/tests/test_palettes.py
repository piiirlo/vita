"""Part 20 round 2: client chart palettes (isolation, precedence, validator, permissions,
render bundles, activity)."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.models import ActivityEntry
from app.palettes.colors import dark_version, delta_e, lab
from app.palettes.validate import check_colors, check_palette
from app.schedules import render

# ruff: noqa: F811  (pytest fixtures imported from test_permissions)
from tests.test_permissions import World, _ok, as_role, world  # noqa: F401
from tests.test_schedule_emails import _token, report

AUDI = ["#bb0a30", "#2f3c47", "#8c9aa6", "#d0a85c"]


def palette(
    w: World, name: str = "Audi", project: int | None = None, **extra: Any
) -> dict[str, Any]:
    body = {"name": name, "colors": AUDI, "project_id": project or w.project, **extra}
    return _ok(w.admin.post("/api/palettes", json=body))  # type: ignore[no-any-return]


def dashboard(w: World) -> dict[str, Any]:
    return _ok(w.admin.get(f"/api/dashboards/{w.dashboard}"))  # type: ignore[no-any-return]


def put_dashboard(w: World, client: TestClient | None = None, **changes: Any) -> Any:
    d = dashboard(w)
    body = {k: d[k] for k in ("name", "description", "layout", "refresh_interval", "cache_ttl")}
    return (client or w.admin).put(f"/api/dashboards/{w.dashboard}", json={**body, **changes})


# ---------- the palette itself ----------


def test_create_generates_dark_versions_and_round_trips_as_json(world: World) -> None:
    created = palette(world, value_colors={"Casablanca": "#1F4E9C"})
    assert created["colors"] == AUDI
    assert created["dark_colors"] == [dark_version(c) for c in AUDI]
    assert created["value_colors"] == {"Casablanca": "#1f4e9c"}
    assert created["can_edit"] and not created["is_shared"]

    exported = _ok(world.admin.get(f"/api/palettes/{created['id']}/export"))
    assert exported["format"] == "vita-palette" and exported["version"] == 1
    assert (
        world.admin.post(
            f"/api/palettes/import?project_id={world.project}", json=exported
        ).status_code
        == 409
    )  # same name in the same project
    imported = _ok(
        world.admin.post(
            f"/api/palettes/import?project_id={world.other_project}",
            json={**exported, "name": "Audi 2"},
        )
    )
    assert imported["project_id"] == world.other_project
    assert imported["colors"] == AUDI and imported["dark_colors"] == created["dark_colors"]
    assert imported["value_colors"] == {"Casablanca": "#1f4e9c"}

    edited = _ok(
        world.admin.put(
            f"/api/palettes/{created['id']}",
            json={"name": "Audi", "colors": AUDI[:2], "dark_colors": ["#ffffff", "#000000"]},
        )
    )
    assert edited["dark_colors"] == ["#ffffff", "#000000"]  # dark versions are editable


def test_bad_palettes_are_refused(world: World) -> None:
    base = {"name": "X", "project_id": world.project}
    for colors in (["#bb0a30"], ["#bb0a30"] * 13, ["#bb0a30", "red"], ["#bb0a30", "#12345"]):
        assert world.admin.post("/api/palettes", json={**base, "colors": colors}).status_code == 422
    wrong_dark = {**base, "colors": AUDI, "dark_colors": AUDI[:2]}
    assert world.admin.post("/api/palettes", json=wrong_dark).status_code == 422
    blank_value = {**base, "colors": AUDI, "value_colors": {" ": "#000000"}}
    assert world.admin.post("/api/palettes", json=blank_value).status_code == 422


def test_value_colors_are_one_per_value_case_insensitively(world: World) -> None:
    created = palette(world, value_colors={"Rabat": "#111111", "RABAT": "#222222"})
    assert created["value_colors"] == {"RABAT": "#222222"}


# ---------- the validator ----------


def test_validator_warnings() -> None:
    def codes(colors: list[str]) -> list[tuple[str, str]]:
        return [(w.code, w.message) for w in check_colors(colors, "light")]

    assert codes(["#d85a30", "#2563b8"]) == []
    assert codes(["#f5d90a", "#2563b8"]) == [("contrast", "Color 1: this yellow is faint on white")]
    assert codes(["#888888", "#2563b8"]) == [
        ("chroma", "Color 1 looks gray: it can be mistaken for “Other”")
    ]
    assert codes(["#2563b8", "#2a66bb"]) == [("similar", "Colors 1 and 2 look alike")]
    assert codes(["#d62728", "#2ca02c"]) == [
        ("colorblind", "Colors 1 and 2 look alike to colorblind readers")
    ]
    # Not neighbors: no colorblind warning (only neighbors are compared that way).
    assert codes(["#d62728", "#2563b8", "#2ca02c"]) == []
    dark = check_palette(["#d85a30", "#2563b8"], ["#1a1a1a", "#5b8fe0"])
    assert [(w.theme, w.code) for w in dark] == [("dark", "contrast"), ("dark", "chroma")]


def test_dark_versions_match_the_vita_pairs() -> None:
    for light, dark in (("#d85a30", "#e8744a"), ("#2563b8", "#5b8fe0"), ("#0e9384", "#1fa896")):
        assert delta_e(lab(dark_version(light)), lab(dark)) < 8


def test_check_endpoint_never_blocks(world: World) -> None:
    out = _ok(world.admin.post("/api/palettes/check", json={"colors": ["#f5d90a", "#f5d90b"]}))
    assert len(out["dark_colors"]) == 2
    assert {w["code"] for w in out["warnings"]} >= {"contrast", "similar"}
    saved = palette(world, name="Faint", colors=["#f5d90a", "#f5d90b"])
    assert saved["warnings"]  # saved anyway


# ---------- isolation and sharing ----------


def test_projects_never_see_each_others_palettes(
    world: World, as_role: Callable[[str], TestClient]
) -> None:
    theirs = palette(world, project=world.other_project)
    editor = as_role("editor")  # an Editor of world.project only
    assert editor.get(f"/api/palettes?project_id={world.project}").json() == []
    assert editor.get(f"/api/palettes?project_id={world.other_project}").status_code == 404
    assert editor.get(f"/api/palettes/{theirs['id']}").status_code == 404
    assert editor.get(f"/api/palettes/{theirs['id']}/export").status_code == 404
    assert (
        editor.put(
            f"/api/palettes/{theirs['id']}", json={"name": "Mine", "colors": AUDI}
        ).status_code
        == 404
    )
    pick = editor.put(f"/api/projects/{world.project}/palette", json={"palette_id": theirs["id"]})
    assert pick.status_code == 404
    assert put_dashboard(world, editor, palette_id=theirs["id"]).status_code == 400
    # Even set behind the API's back, another project's palette is never drawn with.
    with_db = world.admin.put(
        f"/api/projects/{world.other_project}/palette", json={"palette_id": theirs["id"]}
    )
    assert with_db.status_code == 200
    assert _ok(editor.get(f"/api/projects/{world.project}/palette"))["source"] == "vita"


def test_shared_palettes_are_for_everyone_and_admins_only(
    world: World, as_role: Callable[[str], TestClient], session_factory: sessionmaker[Session]
) -> None:
    editor = as_role("editor")
    body = {"name": "House", "colors": AUDI, "project_id": world.project, "is_shared": True}
    assert editor.post("/api/palettes", json=body).status_code == 403
    shared = palette(world, name="House", project=world.other_project, is_shared=True)
    listed = _ok(editor.get(f"/api/palettes?project_id={world.project}"))
    assert [(p["name"], p["can_edit"]) for p in listed] == [("House", False)]
    assert (
        editor.put(
            f"/api/palettes/{shared['id']}",
            json={"name": "Mine", "colors": AUDI, "is_shared": True},
        ).status_code
        == 403
    )
    assert editor.delete(f"/api/palettes/{shared['id']}").status_code == 403
    _ok(editor.put(f"/api/projects/{world.project}/palette", json={"palette_id": shared["id"]}))
    _ok(put_dashboard(world, editor, palette_id=shared["id"]))
    assert dashboard(world)["palette"]["palette_id"] == shared["id"]

    # Unshared: other projects stop using it (back to Vita), its own project keeps it.
    _ok(
        world.admin.put(
            f"/api/projects/{world.other_project}/palette", json={"palette_id": shared["id"]}
        )
    )
    _ok(
        world.admin.put(
            f"/api/palettes/{shared['id']}",
            json={"name": "House", "colors": AUDI, "is_shared": False},
        )
    )
    assert dashboard(world)["palette_id"] is None
    assert dashboard(world)["palette"]["source"] == "vita"
    assert (
        _ok(world.admin.get(f"/api/projects/{world.other_project}/palette"))["palette_id"]
        == shared["id"]
    )


# ---------- precedence ----------


def test_precedence_value_then_dashboard_then_project_then_vita(world: World) -> None:
    assert dashboard(world)["palette"] == {
        "source": "vita", "palette_id": None, "name": "Vita",
        "colors": [], "dark_colors": [], "value_colors": {},
    }  # fmt: skip
    project = palette(world, name="Project colors", value_colors={"Casablanca": "#1f4e9c"})
    own = palette(world, name="Dashboard colors", colors=["#123456", "#abcdef"],
                  value_colors={"Rabat": "#00aa00"})  # fmt: skip
    _ok(
        world.admin.put(
            f"/api/projects/{world.project}/palette", json={"palette_id": project["id"]}
        )
    )
    got = dashboard(world)["palette"]
    assert (got["source"], got["colors"]) == ("project", AUDI)
    assert got["value_colors"] == {"Casablanca": "#1f4e9c"}

    _ok(put_dashboard(world, palette_id=own["id"], value_colors={"rabat": "#ff0000"}))
    got = dashboard(world)["palette"]
    assert (got["source"], got["palette_id"], got["colors"]) == (
        "dashboard",
        own["id"],
        ["#123456", "#abcdef"],
    )
    # The dashboard's value colors beat the palette's (case-insensitively).
    assert got["value_colors"] == {"rabat": "#ff0000"}

    # Left out of an update: unchanged. Null: back to the project's palette.
    _ok(put_dashboard(world))
    assert dashboard(world)["palette_id"] == own["id"]
    _ok(put_dashboard(world, palette_id=None))
    assert dashboard(world)["palette"]["source"] == "project"
    assert dashboard(world)["palette"]["value_colors"] == {
        "Casablanca": "#1f4e9c", "rabat": "#ff0000",
    }  # fmt: skip

    # Deleting the project's palette: back to Vita, the dashboard's value colors stay.
    assert world.admin.delete(f"/api/palettes/{project['id']}").status_code == 204
    got = dashboard(world)["palette"]
    assert (got["source"], got["colors"], got["value_colors"]) == ("vita", [], {"rabat": "#ff0000"})


def test_duplicate_keeps_the_colors(world: World) -> None:
    own = palette(world)
    _ok(put_dashboard(world, palette_id=own["id"], value_colors={"Fes": "#123456"}))
    copy = _ok(world.admin.post(f"/api/dashboards/{world.dashboard}/duplicate"))
    assert copy["palette_id"] == own["id"] and copy["value_colors"] == {"Fes": "#123456"}


# ---------- reports, permissions, activity ----------


def test_render_bundle_carries_the_palette(
    world: World, session_factory: sessionmaker[Session]
) -> None:
    """Report images and PDFs are drawn by the render page with the bundle's palette."""
    own = palette(world, value_colors={"Casablanca": "#1f4e9c"})
    _ok(world.admin.put(f"/api/projects/{world.project}/palette", json={"palette_id": own["id"]}))
    created = _ok(world.admin.post("/api/schedules", json=report(world)))
    run_id = _ok(world.admin.post(f"/api/schedules/{created['id']}/run"))["id"]
    key = {render.HEADER: render.internal_key()}
    token = _token(session_factory, world, run_id, [world.chart])
    bundle = _ok(world.admin.post(f"/internal/render/{token}/open", headers=key))
    assert bundle["palette"]["colors"] == AUDI
    assert bundle["palette"]["value_colors"] == {"Casablanca": "#1f4e9c"}

    with session_factory() as db:  # a dashboard report: the dashboard's own palette wins
        other = palette(world, name="Dash", colors=["#123456", "#abcdef"])
        db.execute(text("UPDATE dashboards SET palette_id = :p WHERE id = :d"),
                   {"p": other["id"], "d": world.dashboard})  # fmt: skip
        token2 = render.create_token(db, run_id=run_id, project_id=world.project,
                                     user_id=world.admin_id, mode="pdf", chart_ids=[world.chart],
                                     dashboard_id=world.dashboard, now=datetime.now(UTC))  # fmt: skip
        db.commit()
    bundle = _ok(world.admin.post(f"/internal/render/{token2}/open", headers=key))
    assert bundle["palette"]["source"] == "dashboard"
    assert bundle["palette"]["colors"] == ["#123456", "#abcdef"]
    assert bundle["dashboard"]["palette"]["colors"] == ["#123456", "#abcdef"]


def test_permissions(world: World, as_role: Callable[[str], TestClient]) -> None:
    own = palette(world)
    viewer, editor, outsider = as_role("viewer"), as_role("editor"), as_role("outsider")
    body = {"name": "V", "colors": AUDI, "project_id": world.project}
    # Viewers: no palette lists or changes; they see the colors charts are drawn with.
    assert viewer.get(f"/api/palettes?project_id={world.project}").status_code == 403
    assert viewer.get(f"/api/palettes/{own['id']}").status_code == 404
    assert viewer.post("/api/palettes", json=body).status_code == 403
    assert (
        viewer.put(f"/api/projects/{world.project}/palette", json={"palette_id": None}).status_code
        == 403
    )
    assert _ok(viewer.get(f"/api/projects/{world.project}/palette"))["source"] == "vita"
    assert _ok(viewer.get(f"/api/dashboards/{world.dashboard}"))["palette"]["source"] == "vita"
    # Editors: everything in their project.
    mine = _ok(editor.post("/api/palettes", json={**body, "name": "E"}))
    assert mine["can_edit"]
    _ok(editor.put(f"/api/palettes/{own['id']}", json={"name": "Audi", "colors": AUDI[:3]}))
    _ok(editor.put(f"/api/projects/{world.project}/palette", json={"palette_id": mine["id"]}))
    assert editor.delete(f"/api/palettes/{own['id']}").status_code == 204
    # Outsiders: nothing.
    assert outsider.get(f"/api/palettes?project_id={world.project}").status_code == 404
    assert outsider.get(f"/api/projects/{world.project}/palette").status_code == 404
    assert outsider.post("/api/palettes", json=body).status_code == 404


def test_activity_log(world: World, session_factory: sessionmaker[Session]) -> None:
    own = palette(world)
    _ok(world.admin.put(f"/api/palettes/{own['id']}", json={"name": "Audi Sport", "colors": AUDI}))
    _ok(world.admin.put(f"/api/projects/{world.project}/palette", json={"palette_id": own["id"]}))
    assert world.admin.delete(f"/api/palettes/{own['id']}").status_code == 204
    with session_factory() as db:
        rows = db.execute(
            select(ActivityEntry.action, ActivityEntry.object_type, ActivityEntry.object_name,
                   ActivityEntry.detail)
            .where(ActivityEntry.project_id == world.project)
            .order_by(ActivityEntry.id)
        ).all()  # fmt: skip
    assert [tuple(r) for r in rows[-4:]] == [
        ("created", "palette", "Audi", None),
        ("changed", "palette", "Audi Sport", None),
        ("changed", "project", "Team", "chart colors: Audi Sport"),
        ("deleted", "palette", "Audi Sport", None),
    ]


def test_deleting_a_project_deletes_its_palettes(world: World) -> None:
    shared = palette(world, name="House", project=world.other_project, is_shared=True)
    _ok(
        world.admin.put(f"/api/projects/{world.project}/palette", json={"palette_id": shared["id"]})
    )
    assert (
        world.admin.delete(f"/api/projects/{world.other_project}?confirm=Elsewhere").status_code
        == 204
    )
    assert world.admin.get(f"/api/palettes/{shared['id']}").status_code == 404
    assert _ok(world.admin.get(f"/api/projects/{world.project}/palette"))["source"] == "vita"
