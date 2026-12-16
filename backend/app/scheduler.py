"""The scheduler service (Part 19): `python -m app.scheduler`.

Runs in its own container ("scheduler" in docker-compose), never inside the web workers:
production runs several web workers and each would send every report. Even two schedulers
send once: claiming uses `FOR UPDATE SKIP LOCKED` (app/schedules/runner.py).

Every few seconds (VITA_SCHEDULER_POLL_SECONDS) it runs what is due. Runs missed while it
was stopped happen once when it starts again (the next run is set after *now*).
"""

import logging
import signal
import threading
from datetime import UTC, datetime
from types import FrameType

from app.config import settings
from app.db import SessionLocal
from app.schedules import mailer
from app.schedules.runner import fail_stale_runs, tick

log = logging.getLogger("vita.scheduler")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()

    def on_signal(signum: int, _: FrameType | None) -> None:
        log.info("Stopping (signal %s)", signum)
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    configured = "configured" if mailer.is_configured() else "NOT configured (SMTP_HOST, SMTP_FROM)"
    log.info(
        "Scheduler started: every %ss, email %s", settings.vita_scheduler_poll_seconds, configured
    )
    first = True
    while not stop.is_set():
        try:
            if first:
                with SessionLocal() as db:
                    if failed := fail_stale_runs(db, datetime.now(UTC)):
                        log.info("Marked %s unfinished runs as failed", failed)
                first = False
            if ran := tick(SessionLocal):
                log.info("Ran %s schedule(s)", ran)
        except Exception:  # the database is restarting, migrations not run yet...
            log.exception("Scheduler tick failed; trying again shortly")
        stop.wait(settings.vita_scheduler_poll_seconds)


if __name__ == "__main__":
    main()
