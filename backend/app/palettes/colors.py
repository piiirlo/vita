"""Color math for client palettes (Part 20 round 2), kept in step with
frontend/src/palettes/color.ts: hex <-> sRGB <-> CIELAB (D65), CIEDE2000, WCAG contrast,
colorblind simulation (Machado et al. 2009, full severity, on linear RGB) and the
generated dark-mode version of a color."""

import math
import re

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

RGB = tuple[float, float, float]
LAB = tuple[float, float, float]

# Machado 2009 matrices (severity 1.0), applied to linear RGB.
CVD: dict[str, tuple[RGB, RGB, RGB]] = {
    "protan": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deutan": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
}


def normalize(hex_color: str) -> str:
    """'#AbC123' -> '#abc123'; raises ValueError for anything else."""
    value = hex_color.strip()
    if not HEX.match(value):
        raise ValueError(f"{hex_color!r} is not a color like #1f4e9c")
    return value.lower()


def to_rgb(hex_color: str) -> RGB:
    h = normalize(hex_color)
    return (int(h[1:3], 16) / 255, int(h[3:5], 16) / 255, int(h[5:7], 16) / 255)


def to_hex(rgb: RGB) -> str:
    return "#" + "".join(f"{round(min(1.0, max(0.0, c)) * 255):02x}" for c in rgb)


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gam(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _f(t: float) -> float:
    return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116


def _finv(t: float) -> float:
    return t**3 if t**3 > 216 / 24389 else (116 * t - 16) / (24389 / 27)


def linear_to_lab(r: float, g: float, b: float) -> LAB:
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    fx, fy, fz = _f(x), _f(y), _f(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def lab(hex_color: str) -> LAB:
    r, g, b = (_lin(c) for c in to_rgb(hex_color))
    return linear_to_lab(r, g, b)


def lab_to_linear(lab_: LAB) -> RGB:
    L, a, b = lab_
    fy = (L + 16) / 116
    x, y, z = _finv(fy + a / 500) * 0.95047, _finv(fy), _finv(fy - b / 200) * 1.08883
    return (
        3.2406 * x - 1.5372 * y - 0.4986 * z,
        -0.9689 * x + 1.8758 * y + 0.0415 * z,
        0.0557 * x - 0.2040 * y + 1.0570 * z,
    )


def lch(hex_color: str) -> tuple[float, float, float]:
    L, a, b = lab(hex_color)
    return (L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360)


def simulate(hex_color: str, kind: str) -> LAB:
    """The color as a reader with protanopia / deuteranopia sees it (Lab)."""
    rgb = [_lin(c) for c in to_rgb(hex_color)]
    m = CVD[kind]
    out = [min(1.0, max(0.0, sum(m[i][j] * rgb[j] for j in range(3)))) for i in range(3)]
    return linear_to_lab(out[0], out[1], out[2])


def delta_e(l1: LAB, l2: LAB) -> float:
    """CIEDE2000."""
    L1, a1, b1 = l1
    L2, a2, b2 = l2
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cm = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(cm**7 / (cm**7 + 25**7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dL, dC = L2 - L1, c2p - c1p
    dh = 0.0
    if c1p * c2p != 0:
        dh = h2p - h1p
        if dh > 180:
            dh -= 360
        elif dh < -180:
            dh += 360
    dH = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh / 2))
    Lm, Cm = (L1 + L2) / 2, (c1p + c2p) / 2
    if c1p * c2p == 0:
        hm = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hm = (h1p + h2p) / 2
    else:
        hm = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    t = (
        1
        - 0.17 * math.cos(math.radians(hm - 30))
        + 0.24 * math.cos(math.radians(2 * hm))
        + 0.32 * math.cos(math.radians(3 * hm + 6))
        - 0.20 * math.cos(math.radians(4 * hm - 63))
    )
    sl = 1 + 0.015 * (Lm - 50) ** 2 / math.sqrt(20 + (Lm - 50) ** 2)
    sc = 1 + 0.045 * Cm
    sh = 1 + 0.015 * Cm * t
    rt = (
        -2
        * math.sqrt(Cm**7 / (Cm**7 + 25**7))
        * math.sin(math.radians(60 * math.exp(-(((hm - 275) / 25) ** 2))))
    )
    return math.sqrt((dL / sl) ** 2 + (dC / sc) ** 2 + (dH / sh) ** 2 + rt * (dC / sc) * (dH / sh))


def luminance(hex_color: str) -> float:
    r, g, b = (_lin(c) for c in to_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _in_gamut(rgb: RGB) -> bool:
    return all(-0.0005 <= c <= 1.0005 for c in rgb)


def from_lch(L: float, C: float, h: float) -> str:
    """The color at (L, C, h), with chroma reduced until it fits in sRGB."""
    while True:
        a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
        rgb = lab_to_linear((L, a, b))
        if _in_gamut(rgb) or C <= 0:
            return to_hex((_gam(max(0.0, rgb[0])), _gam(max(0.0, rgb[1])), _gam(max(0.0, rgb[2]))))
        C = max(0.0, C - 1)


def dark_version(hex_color: str) -> str:
    """A color's dark-mode version: lighter (L* +8, at least 58, at most 84) and a touch less
    chroma, same hue (#d85a30 -> about #e8744a, like the Vita palette's pairs)."""
    L, C, h = lch(hex_color)
    target = L if L > 84 else min(84.0, max(58.0, L + 8))
    return from_lch(target, C * 0.95, h)


def hue_name(hex_color: str) -> str:
    """A plain word for a color, for warnings ("this yellow is faint on white")."""
    L, C, h = lch(hex_color)
    if C < 12:
        return "gray" if 25 < L < 85 else ("black" if L <= 25 else "white")
    if 30 <= h < 80 and L < 45 and C < 50:
        return "brown"
    for limit, name in (
        (15, "pink"),
        (45, "red"),
        (80, "orange"),
        (110, "yellow"),
        (165, "green"),
        (215, "teal"),
        (300, "blue"),
        (335, "purple"),
        (361, "pink"),
    ):
        if h < limit:
            if name == "blue" and L < 35:
                return "navy"
            return name
    return "color"
