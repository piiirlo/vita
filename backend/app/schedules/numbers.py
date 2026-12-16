"""Numbers in emails, formatted like the charts show them (Part 19 round 2).

A port of what the browser does (frontend/src/charts/format.ts `formatNumber` with numeral.js
formats, display.ts `formatWithSpec` / `metricFormatter`): the chart's own format for a
metric (`display.formats[<metric>]`: number / currency / percent / compact / custom, decimals,
symbol, prefix, suffix) wins over the metric's saved `number_format`, else "0,0.[00]".
Only the numeral.js formats Vita offers are understood: thousands ",", fixed decimals "0.00",
optional decimals "0.[00]", "%", abbreviations "a" and literal text around the number
("$0,0", "0.0 km").
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.models import Dataset
from app.schemas.charts import ChartQuery

DEFAULT_FORMAT = "0,0.[00]"
EMPTY = "(empty)"
NO_VALUE = "-"

# The number part of a numeral.js format: "0", "0,0", "0.00", "0,0.[00]", "0.0[0]".
_CORE = re.compile(r"0[0,]*(?:\.(?:\[0+\]|0+(?:\[0+\])?))?")
_UNITS = [(Decimal(10) ** 12, "t"), (Decimal(10) ** 9, "b"), (Decimal(10) ** 6, "m"),
          (Decimal(10) ** 3, "k")]  # fmt: skip


def to_number(value: Any) -> Decimal | None:
    """Numbers may arrive as text (Postgres NUMERIC); booleans and empty text aren't."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def format_number(value: Any, fmt: str | None = None) -> str:
    """numeral(value).format(fmt), for the formats Vita uses. Non-numbers come back as text."""
    number = to_number(value)
    if number is None:
        return EMPTY if value is None else str(value)
    pattern = (fmt or "").strip() or DEFAULT_FORMAT
    core = _CORE.search(pattern)
    if core is None:
        pattern, core = DEFAULT_FORMAT, _CORE.search(DEFAULT_FORMAT)
        assert core is not None
    before, after = pattern[: core.start()], pattern[core.end() :]
    if "%" in before + after:
        number *= 100
    unit = ""
    abbreviate = re.search(r"(\s?)a", after) or re.search(r"(\s?)a", before)
    if abbreviate:
        for scale, letter in _UNITS:
            if abs(number) >= scale:
                number /= scale
                unit = abbreviate.group(1) + letter
                break
        before = before.replace("a", "").rstrip()
        after = re.sub(r"\s?a", "", after, count=1)

    whole, _, decimals = core.group(0).partition(".")
    fixed = len(decimals.split("[")[0]) if decimals else 0
    optional = len(re.sub(r"[^0]", "", decimals.split("[")[1])) if "[" in decimals else 0
    digits = fixed + optional
    rounded = number.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    text = f"{abs(rounded):,.{digits}f}" if "," in whole else f"{abs(rounded):.{digits}f}"
    if optional and "." in text:
        head, tail = text.split(".")
        tail = tail[:fixed] + tail[fixed:].rstrip("0")
        text = f"{head}.{tail}" if tail else head
    sign = "-" if rounded < 0 else ""
    return f"{sign}{before}{text}{unit}{after}"


def _decimals(d: int) -> str:
    return f".{'0' * d}" if d > 0 else ""


def spec_format(spec: dict[str, Any]) -> str:
    """The numeral.js format a chart's format spec stands for (display.ts `numeralFormat`)."""
    d = spec.get("decimals")
    preset = spec.get("preset", "number")
    if preset == "currency":
        return f"0,0{_decimals(2 if d is None else int(d))}"
    if preset == "percent":
        return f"0{_decimals(1 if d is None else int(d))}%"
    if preset == "compact":
        return "0.[0]a" if d is None else f"0{_decimals(int(d))}a"
    if preset == "custom":
        return str(spec.get("custom") or "").strip() or DEFAULT_FORMAT
    return DEFAULT_FORMAT if d is None else f"0,0{_decimals(int(d))}"


def format_with_spec(value: Any, spec: dict[str, Any]) -> str:
    """display.ts `formatWithSpec`: "-$1,234.50", "67.4K", "12.5%", with prefix / suffix."""
    if to_number(value) is None:
        return format_number(value)
    text = format_number(value, spec_format(spec))
    preset = spec.get("preset")
    if preset == "compact":
        text = re.sub(r"[kmbt]$", lambda m: m.group(0).upper(), text)
    if preset == "currency":
        symbol = spec.get("symbol") or "$"
        text = f"-{symbol}{text[1:]}" if text.startswith("-") else f"{symbol}{text}"
    return f"{spec.get('prefix') or ''}{text}{spec.get('suffix') or ''}"


class ChartFormats:
    """How one saved chart shows its values: metric formats, labels, value labels."""

    def __init__(self, params: dict[str, Any], dataset: Dataset | None) -> None:
        self.display: dict[str, Any] = params.get("display") or {}
        try:
            self.query: ChartQuery | None = ChartQuery.model_validate(params.get("query") or {})
        except ValueError:
            self.query = None
        self.dataset = dataset
        self.metrics: dict[str, Any] = {}
        for ref in self.query.metrics if self.query else []:
            self.metrics[ref if isinstance(ref, str) else ref.name] = ref

    def metric_names(self) -> list[str]:
        return list(self.metrics)

    def _saved(self, name: str) -> Any:
        if self.dataset is None:
            return None
        return next((m for m in self.dataset.metrics if m.name == name), None)

    def format_metric(self, name: str, value: Any) -> str:
        if to_number(value) is None:
            return NO_VALUE if value is None else str(value)
        spec = (self.display.get("formats") or {}).get(name)
        if isinstance(spec, dict):
            return format_with_spec(value, spec)
        ref = self.metrics.get(name)
        saved_format = getattr(ref, "number_format", None)
        if isinstance(ref, str):
            saved = self._saved(ref)
            saved_format = saved.number_format if saved else None
        return format_number(value, saved_format)

    def label(self, name: str) -> str:
        """A result column's header: a metric's label, else the column's label."""
        ref = self.metrics.get(name)
        if isinstance(ref, str):
            saved = self._saved(ref)
            return (saved.label if saved and saved.label else None) or name
        if ref is not None:
            return name
        column, _, part = name.partition("@")
        found = self._column(column)
        base = (found.label if found and found.label else None) or column
        return f"{base} ({part.replace('_', ' ')})" if part else base

    def _column(self, name: str) -> Any:
        if self.dataset is None:
            return None
        return next((c for c in self.dataset.columns if c.name == name), None)

    def cell(self, column: str, value: Any) -> str:
        """One table cell as the chart shows it."""
        if column in self.metrics:
            return self.format_metric(column, value)
        if value is None:
            return EMPTY
        found = self._column(column)
        labels = found.value_labels if found is not None else None
        if labels and str(value) in labels:
            return str(labels[str(value)])
        return str(value)  # dimensions as they are (a year stays "2024", an id "10042")

    def headline(self, columns: list[str], row: list[Any] | None) -> tuple[str, float | None]:
        """A big number / gauge: (the value as the chart shows it, the number)."""
        if not row:
            return NO_VALUE, None
        names = [n for n in self.metrics if n in columns] or [
            c for c, v in zip(columns, row, strict=False)
            if not c.startswith("__") and to_number(v) is not None
        ]  # fmt: skip
        if not names:
            return NO_VALUE, None
        value = row[columns.index(names[0])]
        number = to_number(value)
        return self.format_metric(names[0], value), float(number) if number is not None else None


def plural(count: int, one: str, many: str | None = None) -> str:
    """ "1 row", "2 rows", "1,234 rows"."""
    word = one if count == 1 else (many or f"{one}s")
    return f"{count:,} {word}"
