"""Client chart palettes (Part 20 round 2)."""

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.palettes.colors import normalize

MIN_COLORS = 2
MAX_COLORS = 12
MAX_VALUE_COLORS = 200
EXPORT_FORMAT: Literal["vita-palette"] = "vita-palette"


def _colors(values: list[str]) -> list[str]:
    return [normalize(v) for v in values]


def value_colors_of(values: dict[str, str]) -> dict[str, str]:
    """Values trimmed, colors normalized; one entry per value, case-insensitively (the last
    wins)."""
    if len(values) > MAX_VALUE_COLORS:
        raise ValueError(f"At most {MAX_VALUE_COLORS} fixed value colors.")
    out: dict[str, str] = {}
    seen: dict[str, str] = {}
    for key, color in values.items():
        value = key.strip()
        if not value:
            raise ValueError("A fixed color needs a value.")
        if len(value) > 200:
            raise ValueError("A value is at most 200 characters.")
        if value.lower() in seen:
            del out[seen[value.lower()]]
        seen[value.lower()] = value
        out[value] = normalize(color)
    return out


class PaletteBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    colors: list[str] = Field(min_length=MIN_COLORS, max_length=MAX_COLORS)
    # Same length as `colors`; left out = generated from them.
    dark_colors: list[str] | None = None
    value_colors: dict[str, str] = Field(default_factory=dict)

    @field_validator("colors")
    @classmethod
    def _norm(cls, v: list[str]) -> list[str]:
        return _colors(v)

    @field_validator("dark_colors")
    @classmethod
    def _norm_dark(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _colors(v)

    @field_validator("value_colors")
    @classmethod
    def _norm_values(cls, v: dict[str, str]) -> dict[str, str]:
        return value_colors_of(v)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("A palette needs a name.")
        return v.strip()

    @model_validator(mode="after")
    def _same_length(self) -> Self:
        if self.dark_colors is not None and len(self.dark_colors) != len(self.colors):
            raise ValueError("Give one dark-mode color per color.")
        return self


class PaletteIn(PaletteBody):
    # None = the default project (on update: unchanged; a palette never moves).
    project_id: int | None = None
    # Every project may use it (admins only).
    is_shared: bool = False


class PaletteExport(PaletteBody):
    """The JSON file of Export / Import."""

    format: Literal["vita-palette"] = EXPORT_FORMAT
    version: Literal[1] = 1


class WarningOut(BaseModel):
    code: str
    message: str
    theme: Literal["light", "dark"]
    colors: list[int]


class PaletteOut(BaseModel):
    id: int
    project_id: int
    project_name: str
    name: str
    colors: list[str]
    dark_colors: list[str]
    value_colors: dict[str, str]
    is_shared: bool
    # The user may change or delete it (Editors of its project; admins for shared ones).
    can_edit: bool
    warnings: list[WarningOut]
    created_at: datetime
    updated_at: datetime


class CheckIn(BaseModel):
    colors: list[str] = Field(min_length=1, max_length=MAX_COLORS)
    dark_colors: list[str] | None = None

    @field_validator("colors")
    @classmethod
    def _norm(cls, v: list[str]) -> list[str]:
        return _colors(v)

    @field_validator("dark_colors")
    @classmethod
    def _norm_dark(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _colors(v)


class CheckOut(BaseModel):
    dark_colors: list[str]
    warnings: list[WarningOut]


class EffectivePalette(BaseModel):
    """The colors charts are drawn with: a dashboard's palette, else its project's, else the
    built-in Vita palette (`colors` empty: the browser uses the theme's tokens). Fixed value
    colors: the dashboard's beat the palette's."""

    source: Literal["vita", "project", "dashboard"]
    palette_id: int | None
    name: str
    colors: list[str]
    dark_colors: list[str]
    value_colors: dict[str, str]


class ProjectPaletteIn(BaseModel):
    # None = the built-in Vita palette.
    palette_id: int | None = None
