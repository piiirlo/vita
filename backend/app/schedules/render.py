"""Chart images for emails (Part 19 round 2): render tokens and the renderer.

The scheduler draws charts with a headless Chromium (`browser.py`, installed only in the
scheduler image). For one run it creates a **render token**: random, stored only as a
SHA-256, scoped to that run's charts (and dashboard), its project and its owner, valid for
`TOKEN_TTL`. The browser opens `/render/<token>` (the frontend); the page opens the token
once through `/internal/render/<token>/open` (`api/render.py`), which marks it used and
hands out a session key (hashed too) for that run's chart data only, read with the owner's
access. The run ends both (`end_token`). `/internal/...` is not under `/api`: the Vite proxy
and nginx don't forward it, the backend isn't published in prod, and every call needs the
`X-Vita-Render` key derived from VITA_SECRET_KEY, which only the scheduler sends.

Everything draws through `get_renderer()`: tests replace it with a fake (tests/conftest.py).
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import RenderToken

TOKEN_TTL = timedelta(minutes=10)
HEADER = "X-Vita-Render"
# Images: the chart box in CSS pixels (drawn at 2x). PDF: the page width.
IMAGE_WIDTH = 600
IMAGE_HEIGHT = 320
PDF_WIDTH = 1280

Mode = Literal["images", "pdf"]


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def internal_key() -> str:
    """What the scheduler's browser sends in `X-Vita-Render` (never shown anywhere)."""
    return hmac.new(settings.vita_secret_key.encode(), b"vita-render", hashlib.sha256).hexdigest()


def internal_key_ok(given: str | None) -> bool:
    return bool(given) and hmac.compare_digest(given or "", internal_key())


def create_token(
    db: Session,
    *,
    run_id: int,
    project_id: int,
    user_id: int | None,
    mode: Mode,
    chart_ids: list[int],
    dashboard_id: int | None,
    now: datetime,
) -> str:
    """A new token for one run (the caller commits). Returns the token itself."""
    token = secrets.token_urlsafe(32)
    db.add(
        RenderToken(
            run_id=run_id,
            project_id=project_id,
            user_id=user_id,
            mode=mode,
            chart_ids=list(chart_ids),
            dashboard_id=dashboard_id,
            token_hash=_hash(token),
            expires_at=now + TOKEN_TTL,
        )
    )
    return token


def open_token(db: Session, token: str, now: datetime) -> tuple[RenderToken, str] | None:
    """Use the token (once, before it expires): (its row, a new session key), committed.
    None = unknown, already used or expired."""
    key = secrets.token_urlsafe(32)
    opened = db.scalar(
        update(RenderToken)
        .where(
            RenderToken.token_hash == _hash(token),
            RenderToken.used_at.is_(None),
            RenderToken.expires_at > now,
        )
        .values(used_at=now, session_hash=_hash(key))
        .returning(RenderToken.id)
    )
    db.commit()
    if opened is None:
        return None
    row = db.get(RenderToken, opened)
    assert row is not None
    return row, key


def session_for(db: Session, key: str, now: datetime) -> RenderToken | None:
    """The opened token behind a session key, while it lasts."""
    return db.scalar(
        select(RenderToken).where(
            RenderToken.session_hash == _hash(key), RenderToken.expires_at > now
        )
    )


def end_token(db: Session, token: str, now: datetime) -> None:
    """The run is over: the token and its session stop working (committed)."""
    db.execute(
        update(RenderToken).where(RenderToken.token_hash == _hash(token)).values(expires_at=now)
    )
    db.commit()


# ---------- the renderer ----------


@dataclass
class RenderJob:
    token: str
    mode: Mode
    chart_ids: list[int]
    width: int = IMAGE_WIDTH
    height: int = IMAGE_HEIGHT


@dataclass
class RenderResult:
    # Images mode: PNG bytes per chart. Charts left out: why (in plain words).
    images: dict[int, bytes] = field(default_factory=dict)
    failed: dict[int, str] = field(default_factory=dict)
    pdf: bytes | None = None
    # Nothing could be drawn (no browser, the page didn't open).
    error: str | None = None


class Renderer(Protocol):
    def render(self, job: RenderJob) -> RenderResult: ...


def _default() -> Renderer:
    from app.schedules.browser import PlaywrightRenderer

    return PlaywrightRenderer()


_renderer: Renderer | None = None


def get_renderer() -> Renderer:
    global _renderer
    if _renderer is None:
        _renderer = _default()
    return _renderer


def set_renderer(renderer: Renderer | None) -> Renderer | None:
    """Swap the renderer (tests); returns the previous one."""
    global _renderer
    previous, _renderer = _renderer, renderer
    return previous
