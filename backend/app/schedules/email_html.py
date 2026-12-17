"""The email design (Part 19 round 2): one HTML layout for reports and alerts, always with a
plain-text twin.

Built for email clients, not browsers: tables for layout, inline styles only, no web fonts
loaded (Urbanist for the title and figures, Inter for the rest, when the reader has them;
then system fonts), images as CID attachments, a 600px column that shrinks on phones.
Vita's identity (Part 20, design/vita-type-proposals.html): the three rising bars next to
the title, weights 400 / 500 (600 at most), sentence case, tabular figures. Colors are the
app's light theme: they are copied here because emails can't read CSS variables; keep them
in step with frontend/src/styles/tokens.css (:root).
"""

from dataclasses import dataclass, field
from html import escape
from typing import Literal

# frontend/src/styles/tokens.css, light theme.
BG = "#e7e6e4"  # --bg
CARD = "#f7f6f4"  # --surface
CARD_2 = "#efeeeb"  # --surface-2
TEXT = "#1d1e21"  # --text
TEXT_2 = "#3a3b40"  # --text-2
MUTED = "#5f6066"  # --text-muted
LINE = "#dcdbd8"  # --border (rgba(20,20,24,.08)) on the card, as a solid color
ACCENT = "#ee5230"  # --accent (ember)
ACCENT_FG = "#1f0a04"  # --accent-fg
ACCENT_TEXT = "#b5361b"  # --accent-text
DANGER = "#b3222f"  # --danger
SUCCESS = "#19683f"  # --success
CLAY = ("#F0997B", "#D85A30", "#993C1D")  # --clay-1 / --clay / --clay-3: the logo's bars
FONT = "Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Helvetica, Arial, sans-serif"
DISPLAY = "Urbanist, Inter, 'Segoe UI', Roboto, 'Helvetica Neue', Helvetica, Arial, sans-serif"
NUMS = "font-variant-numeric:tabular-nums;"
CONTENT_WIDTH = 560  # inside the 600px column


@dataclass
class Section:
    """One chart in the email."""

    title: str
    kind: Literal["value", "table", "image", "note"]
    value: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    more: str | None = None  # "+12 more rows"
    cid: str | None = None
    note: str | None = None
    error: bool = False


@dataclass
class Design:
    eyebrow: str  # "Report" / "Alert"
    title: str  # the schedule's name
    subtitle: str  # "Sales overview · Wednesday 16 December 2026, 08:00 (Africa/Casablanca)"
    link: str
    link_label: str
    owner: str
    manage_link: str
    intro: str | None = None
    # Alerts: (label, value) lines, e.g. ("Current value", "1,240").
    facts: list[tuple[str, str]] = field(default_factory=list)
    status: str | None = None  # "Triggered" / "Back to normal"
    status_good: bool = False
    notes: list[str] = field(default_factory=list)  # things that went wrong, said once
    sections: list[Section] = field(default_factory=list)


def _e(text: str) -> str:
    return escape(text, quote=True)


def _section_html(section: Section) -> str:
    title = (
        f'<div style="font-family:{DISPLAY};font-size:18px;font-weight:500;color:{TEXT};'
        f'line-height:1.3;margin:0 0 12px 0;">{_e(section.title)}</div>'
    )
    if section.kind == "value":
        body = (
            f'<div style="font-family:{DISPLAY};font-size:32px;font-weight:500;color:{TEXT};'
            f'line-height:1;letter-spacing:-0.02em;{NUMS}">{_e(section.value or "-")}</div>'
        )
    elif section.kind == "image" and section.cid:
        body = (
            f'<img src="cid:{_e(section.cid)}" width="{CONTENT_WIDTH - 40}" alt="Chart: '
            f'{_e(section.title)}" style="display:block;width:100%;max-width:'
            f'{CONTENT_WIDTH - 40}px;height:auto;border:0;outline:none;">'
        )
    elif section.kind == "table":
        head = "".join(
            f'<th align="left" style="font-family:{FONT};font-size:12px;font-weight:400;'
            f'color:{MUTED};padding:0 12px 8px 0;border-bottom:1px solid {LINE};">{_e(c)}</th>'
            for c in section.columns
        )
        rows = "".join(
            "<tr>"
            + "".join(
                f'<td style="font-family:{FONT};font-size:14px;color:{TEXT};padding:8px 12px 8px 0;'
                f'border-bottom:1px solid {LINE};{NUMS}">{_e(cell)}</td>'
                for cell in row
            )
            + "</tr>"
            for row in section.rows
        )
        more = (
            f'<div style="font-family:{FONT};font-size:12px;color:{MUTED};padding-top:8px;{NUMS}">'
            f"{_e(section.more)}</div>"
            if section.more
            else ""
        )
        body = (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="border-collapse:collapse;"><tr>{head}</tr>{rows}</table>'
            + more
        )
    else:
        body = ""
    note = ""
    if section.note:
        color = DANGER if section.error else MUTED
        prefix = "<strong>Error:</strong> " if section.error else ""
        note = (
            f'<div style="font-family:{FONT};font-size:14px;color:{color};line-height:1.5;'
            f'padding-top:{8 if body else 0}px;">{prefix}{_e(section.note)}</div>'
        )
    return (
        '<tr><td style="padding:0 24px 16px 24px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:{CARD};border:1px solid {LINE};border-radius:16px;">'
        f'<tr><td style="padding:20px 24px;">{title}{body}{note}</td></tr></table></td></tr>'
    )


def _mark() -> str:
    """Vita's mark, the three rising bars (6px wide, 9 / 17 / 28px, 3px apart), built from table
    cells: email clients drop SVG, and an image would be one more attachment."""
    bars = "".join(
        f'<td valign="bottom" style="padding:0 {3 if i < 2 else 0}px 0 0;">'
        f'<div style="width:6px;height:{h}px;background:{c};border-radius:3px;'
        f'font-size:0;line-height:0;">&nbsp;</div></td>'
        for i, (h, c) in enumerate(zip((9, 17, 28), CLAY, strict=True))
    )
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" aria-label="Vita" '
        f'style="height:28px;"><tr>{bars}</tr></table>'
    )


def render_html(d: Design) -> str:
    kind = _e(d.eyebrow)
    if d.status:
        color = SUCCESS if d.status_good else ACCENT_TEXT
        kind += f' · <span style="color:{color};font-weight:500;">{_e(d.status)}</span>'
    header = (
        '<tr><td style="padding:32px 24px 8px 24px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0"><tr>'
        f'<td valign="top" style="padding:4px 24px 0 0;">{_mark()}</td><td valign="top">'
        f'<div style="font-family:{FONT};font-size:13px;color:{MUTED};line-height:1.4;">'
        f"{kind}</div>"
        f'<h1 style="font-family:{DISPLAY};font-size:28px;font-weight:500;color:{TEXT};'
        f'line-height:1.1;letter-spacing:-0.02em;margin:4px 0 4px 0;">{_e(d.title)}</h1>'
        f'<div style="font-family:{FONT};font-size:13px;color:{MUTED};line-height:1.5;">'
        f"{_e(d.subtitle)}</div></td></tr></table></td></tr>"
    )
    intro = (
        f'<tr><td style="padding:16px 24px 4px 24px;font-family:{FONT};font-size:15px;'
        f'color:{TEXT};line-height:1.65;">{_e(d.intro)}</td></tr>'
        if d.intro
        else ""
    )
    facts = ""
    if d.facts:
        lines = "".join(
            f'<tr><td style="font-family:{FONT};font-size:13px;color:{MUTED};padding:8px 0;'
            f'width:42%;">{_e(label)}</td><td style="font-family:{FONT};font-size:15px;'
            f'font-weight:500;color:{TEXT};padding:8px 0;{NUMS}">{_e(value)}</td></tr>'
            for label, value in d.facts
        )
        facts = (
            '<tr><td style="padding:16px 24px 16px 24px;">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="background:{CARD};border:1px solid {LINE};border-radius:16px;">'
            f'<tr><td style="padding:12px 24px;"><table role="presentation" width="100%" '
            f'cellpadding="0" cellspacing="0">{lines}</table></td></tr></table></td></tr>'
        )
    notes = "".join(
        f'<tr><td style="padding:4px 24px 12px 24px;font-family:{FONT};font-size:14px;'
        f'color:{TEXT_2};line-height:1.5;"><strong style="font-weight:500;">Note:</strong> '
        f"{_e(n)}</td></tr>"
        for n in d.notes
    )
    spacer = '<tr><td style="height:12px;line-height:12px;font-size:0;">&nbsp;</td></tr>'
    sections = "".join(_section_html(s) for s in d.sections)
    button = (
        '<tr><td style="padding:8px 24px 24px 24px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0"><tr>'
        f'<td style="background:{ACCENT};border-radius:12px;">'
        f'<a href="{_e(d.link)}" style="display:inline-block;font-family:{FONT};'
        f"font-size:15px;font-weight:500;color:{ACCENT_FG};text-decoration:none;"
        f'padding:12px 20px;">{_e(d.link_label)}</a></td></tr></table></td></tr>'
    )
    footer = (
        f'<tr><td style="padding:16px 24px 32px 24px;border-top:1px solid {LINE};'
        f'font-family:{FONT};font-size:12px;color:{MUTED};line-height:1.6;">'
        f"Set up by {_e(d.owner)} in Vita.<br>"
        f"You get this email because you're on the list of “{_e(d.title)}”. To stop "
        f"getting it, ask {_e(d.owner)} to take you off, or open "
        f'<a href="{_e(d.manage_link)}" style="color:{ACCENT_TEXT};">Reports &amp; alerts</a>.'
        "</td></tr>"
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light"><meta name="supported-color-schemes" '
        f'content="light"><title>{_e(d.title)}</title></head>'
        f'<body style="margin:0;padding:0;background:{BG};">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:{BG};"><tr><td align="center" style="padding:24px 8px;">'
        '<table role="presentation" width="600" cellpadding="0" cellspacing="0" '
        f'style="width:100%;max-width:600px;background:{CARD_2};border-radius:24px;">'
        f"{header}{intro}{facts}{spacer}{notes}{sections}{button}{footer}"
        "</table></td></tr></table></body></html>"
    )


def render_text(d: Design) -> str:
    lines = [f"{d.eyebrow}: {d.title}" + (f" ({d.status})" if d.status else "")]
    lines.append(d.subtitle)
    lines.append("")
    if d.intro:
        lines += [d.intro, ""]
    for label, value in d.facts:
        lines.append(f"{label}: {value}")
    if d.facts:
        lines.append("")
    lines += [f"Note: {n}" for n in d.notes]
    if d.notes:
        lines.append("")
    for s in d.sections:
        lines.append(f"== {s.title} ==")
        if s.kind == "value":
            lines.append(s.value or "-")
        elif s.kind == "table":
            lines.append(" | ".join(s.columns))
            lines += [" | ".join(row) for row in s.rows]
            if s.more:
                lines.append(s.more)
        elif s.kind == "image":
            lines.append("(chart image: see the HTML version or open it in Vita)")
        if s.note:
            lines.append(("Error: " if s.error else "") + s.note)
        lines.append("")
    lines += [f"{d.link_label}: {d.link}", ""]
    lines.append(f"Set up by {d.owner} in Vita.")
    lines.append(
        f"You get this email because you're on the list of “{d.title}”. To stop getting it, "
        f"ask {d.owner} to take you off, or open Reports & alerts: {d.manage_link}"
    )
    return "\n".join(lines) + "\n"
