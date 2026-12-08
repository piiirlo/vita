# ruff: noqa: F811  (fixtures imported from chart_helpers are used as arguments)
"""Part 17: "Stop" cancels a query on the database itself, not only in the browser."""

import threading
import time
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import RunningQuery
from tests.chart_helpers import connection_id, sampledb  # noqa: F401  (fixtures)

SLOW = "SELECT pg_sleep(20)"


def _running(session_factory: sessionmaker[Session], run_id: str) -> RunningQuery | None:
    with session_factory() as db:
        return db.scalar(select(RunningQuery).where(RunningQuery.run_id == run_id))


def _start_slow(client: TestClient, body: dict[str, Any], out: dict[str, Any]) -> threading.Thread:
    def run() -> None:
        started = time.perf_counter()
        out["response"] = client.post("/api/query", json=body)
        out["seconds"] = time.perf_counter() - started

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def _wait_until_running(session_factory: sessionmaker[Session], run_id: str) -> int:
    for _ in range(100):
        row = _running(session_factory, run_id)
        if row is not None and row.backend_id is not None:
            return row.backend_id
        time.sleep(0.05)
    raise AssertionError("the query never started")


def _active_on_sampledb(client: TestClient, conn: int, backend_id: int) -> str | None:
    """The state of the backend that ran the query, seen from the database itself."""
    sql = f"SELECT state FROM pg_stat_activity WHERE pid = {backend_id}"
    rows = client.post("/api/query", json={"connection_id": conn, "sql": sql}).json()["rows"]
    return rows[0][0] if rows else None


def test_stop_cancels_the_query_on_the_database(
    client: TestClient, connection_id: int, session_factory: sessionmaker[Session]
) -> None:
    run_id = "run-sqllab-1"
    out: dict[str, Any] = {}
    thread = _start_slow(
        client, {"connection_id": connection_id, "sql": SLOW, "run_id": run_id}, out
    )
    backend_id = _wait_until_running(session_factory, run_id)
    row = _running(session_factory, run_id)
    assert row is not None and row.connection_id == connection_id
    assert _active_on_sampledb(client, connection_id, backend_id) == "active"

    started = time.perf_counter()
    cancel = client.post("/api/query/cancel", json={"run_id": run_id})
    assert cancel.status_code == 204
    thread.join(timeout=15)
    assert not thread.is_alive()
    assert time.perf_counter() - started < 5  # not the 20 s of pg_sleep

    response = out["response"]
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["kind"] == "cancelled"
    assert detail["title"] == "The query was stopped"
    # The database session isn't running it anymore, and nothing is left behind.
    assert _active_on_sampledb(client, connection_id, backend_id) != "active"
    assert _running(session_factory, run_id) is None


def test_stop_before_the_query_starts_means_it_never_runs(
    client: TestClient, connection_id: int, session_factory: sessionmaker[Session]
) -> None:
    run_id = "run-early-1"
    assert client.post("/api/query/cancel", json={"run_id": run_id}).status_code == 204
    started = time.perf_counter()
    response = client.post(
        "/api/query", json={"connection_id": connection_id, "sql": SLOW, "run_id": run_id}
    )
    assert time.perf_counter() - started < 5
    assert response.status_code == 400
    assert response.json()["detail"]["kind"] == "cancelled"
    assert _running(session_factory, run_id) is None


def test_unknown_or_finished_runs_and_untracked_queries(
    client: TestClient, connection_id: int, session_factory: sessionmaker[Session]
) -> None:
    done = client.post(
        "/api/query", json={"connection_id": connection_id, "sql": "SELECT 1", "run_id": "run-done"}
    )
    assert done.status_code == 200
    assert _running(session_factory, "run-done") is None
    assert client.post("/api/query/cancel", json={"run_id": "run-done"}).status_code == 204
    # Without a run id nothing is tracked.
    plain = client.post("/api/query", json={"connection_id": connection_id, "sql": "SELECT 1"})
    assert plain.status_code == 200
    bad = client.post("/api/query/cancel", json={"run_id": "x; DROP"})
    assert bad.status_code == 422


def test_chart_data_can_be_stopped(
    client: TestClient, connection_id: int, session_factory: sessionmaker[Session]
) -> None:
    dataset = client.post(
        "/api/datasets",
        json={"name": "Slow", "connection_id": connection_id, "kind": "sql",
              "sql": "SELECT n FROM generate_series(1, 1) AS n WHERE pg_sleep(20)::text = ''"},
    )  # fmt: skip
    assert dataset.status_code == 201, dataset.text
    run_id = "run-chart-1"
    body = {
        "viz_type": "big_number",
        "query": {"dataset_id": dataset.json()["id"], "metrics": ["count"]},
        "cache_ttl": 0,
        "run_id": run_id,
    }
    out: dict[str, Any] = {}

    def run() -> None:
        out["response"] = client.post("/api/chart-data", json=body)

    thread = threading.Thread(target=run)
    thread.start()
    _wait_until_running(session_factory, run_id)
    assert client.post("/api/query/cancel", json={"run_id": run_id}).status_code == 204
    thread.join(timeout=15)
    assert not thread.is_alive()
    assert out["response"].status_code == 400
    assert out["response"].json()["detail"]["kind"] == "cancelled"
