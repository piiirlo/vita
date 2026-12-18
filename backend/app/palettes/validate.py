"""Palette checks (Part 20 round 2): the Round 1 palette rules as friendly warnings. They
never block a save. Kept in step with frontend/src/palettes/validate.ts (same rules, same
thresholds, same wording).

Per theme (the light colors on the light card, the dark ones on the dark card):
- contrast: each color at least 3:1 on its card ("this yellow is faint on white");
- lightness band: L* within the band, so no color shouts or fades next to the others;
- chroma: not grayish (gray is "Other");
- normal vision: any two colors CIEDE2000 >= 15, neighbors >= 18;
- colorblind: neighbors >= 10 apart as protan and deutan readers see them.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.palettes.colors import contrast, delta_e, hue_name, lab, lch, simulate

Theme = Literal["light", "dark"]

# The card colors of the two themes (frontend/src/styles/tokens.css --surface): keep in step.
SURFACE: dict[Theme, str] = {"light": "#f7f6f4", "dark": "#2f3135"}
SURFACE_WORD: dict[Theme, str] = {"light": "white", "dark": "dark backgrounds"}
MIN_CONTRAST = 3.0
LIGHTNESS: dict[Theme, tuple[float, float]] = {"light": (30.0, 75.0), "dark": (45.0, 88.0)}
MIN_CHROMA = 15.0
MIN_DELTA_E = 15.0
MIN_NEIGHBOR_DELTA_E = 18.0
MIN_CVD_DELTA_E = 10.0


@dataclass
class PaletteWarning:
    code: str
    message: str
    theme: Theme
    # 1-based positions of the colors concerned.
    colors: list[int] = field(default_factory=list)


def _theme_note(theme: Theme) -> str:
    return " in dark mode" if theme == "dark" else ""


def check_colors(colors: list[str], theme: Theme) -> list[PaletteWarning]:
    out: list[PaletteWarning] = []
    note = _theme_note(theme)
    surface = SURFACE[theme]
    low, high = LIGHTNESS[theme]
    labs = [lab(c) for c in colors]
    for i, c in enumerate(colors, start=1):
        name = hue_name(c)
        L, C, _ = lch(c)
        if contrast(c, surface) < MIN_CONTRAST:
            out.append(
                PaletteWarning(
                    "contrast",
                    f"Color {i}: this {name} is faint on {SURFACE_WORD[theme]}",
                    theme,
                    [i],
                )
            )
        elif low > L:
            out.append(
                PaletteWarning(
                    "lightness", f"Color {i} is much darker than the others{note}", theme, [i]
                )
            )
        elif high < L:
            out.append(
                PaletteWarning(
                    "lightness", f"Color {i} is much lighter than the others{note}", theme, [i]
                )
            )
        if C < MIN_CHROMA:
            out.append(
                PaletteWarning(
                    "chroma",
                    f"Color {i} looks gray{note}: it can be mistaken for “Other”",
                    theme,
                    [i],
                )
            )
    for i in range(len(colors)):
        for j in range(i + 1, len(colors)):
            neighbors = j == i + 1
            d = delta_e(labs[i], labs[j])
            if d < MIN_DELTA_E or (neighbors and d < MIN_NEIGHBOR_DELTA_E):
                where = " and sit side by side" if neighbors and d >= MIN_DELTA_E else ""
                out.append(
                    PaletteWarning(
                        "similar",
                        f"Colors {i + 1} and {j + 1} look alike{where}{note}",
                        theme,
                        [i + 1, j + 1],
                    )
                )
            elif neighbors and any(
                delta_e(simulate(colors[i], k), simulate(colors[j], k)) < MIN_CVD_DELTA_E
                for k in ("protan", "deutan")
            ):
                out.append(
                    PaletteWarning(
                        "colorblind",
                        f"Colors {i + 1} and {j + 1} look alike to colorblind readers{note}",
                        theme,
                        [i + 1, j + 1],
                    )
                )
    return out


def check_palette(colors: list[str], dark_colors: list[str]) -> list[PaletteWarning]:
    return check_colors(colors, "light") + check_colors(dark_colors, "dark")
