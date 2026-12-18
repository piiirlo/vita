"""Which colors a chart is drawn with (Part 20 round 2). Precedence: a fixed value color
(the dashboard's, then the palette's) > the dashboard's palette > the project's > Vita."""

from sqlalchemy.orm import Session

from app.models import ChartPalette, Dashboard, Project
from app.schemas.palettes import EffectivePalette

VITA_NAME = "Vita"


def usable(palette: ChartPalette | None, project_id: int) -> bool:
    """A project uses only its own palettes and shared ones (client isolation)."""
    return palette is not None and (palette.project_id == project_id or palette.is_shared)


def merge_values(base: dict[str, str], over: dict[str, str]) -> dict[str, str]:
    """`over` wins, matching values case-insensitively."""
    taken = {k.lower() for k in over}
    return {**{k: v for k, v in base.items() if k.lower() not in taken}, **over}


def _of(palette: ChartPalette | None, source: str, values: dict[str, str]) -> EffectivePalette:
    if palette is None:
        return EffectivePalette(
            source="vita",
            palette_id=None,
            name=VITA_NAME,
            colors=[],
            dark_colors=[],
            value_colors=values,
        )
    return EffectivePalette(
        source="dashboard" if source == "dashboard" else "project",
        palette_id=palette.id,
        name=palette.name,
        colors=list(palette.colors),
        dark_colors=list(palette.dark_colors),
        value_colors=merge_values(palette.value_colors or {}, values),
    )


def project_palette(db: Session, project: Project) -> ChartPalette | None:
    palette = db.get(ChartPalette, project.palette_id) if project.palette_id else None
    return palette if usable(palette, project.id) else None


def for_project(db: Session, project_id: int) -> EffectivePalette:
    project = db.get(Project, project_id)
    palette = project_palette(db, project) if project else None
    return _of(palette, "project", {})


def for_dashboard(db: Session, dashboard: Dashboard) -> EffectivePalette:
    own = db.get(ChartPalette, dashboard.palette_id) if dashboard.palette_id else None
    values = dict(dashboard.value_colors or {})
    if usable(own, dashboard.project_id):
        return _of(own, "dashboard", values)
    project = db.get(Project, dashboard.project_id)
    return _of(project_palette(db, project) if project else None, "project", values)
