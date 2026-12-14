"""Associate printed HTML amounts with the reporting headers covering their cells."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from bs4 import Tag

from financial_statement_extract.normalization import CURRENCY_SYMBOLS, parse_numeric_token
from financial_statement_extract.structure import (
    DATE_RE, FUND_CLASS_RE, MONTH_COUNT_RE, MONTH_RE, YEAR_RE,
    detect_statement_heading_type, is_period_header_line,
)


_NOTES = {"note", "notes", "footnote", "footnotes"}
_DESCRIPTIONS = {"description", "item", "line item"}
_CHANGE_HEADINGS = {"change", "net change", "$ change", "% change", "percent change", "percentage change"}
_PREFIXES = frozenset(CURRENCY_SYMBOLS)
_SUFFIXES = {"%", "x", "X"}
_MISSING = {"DASH", "NA", "NM"}
_MONTH_DAY = rf"{MONTH_RE}\s+\d{{1,2}}\b"
_MONTH_DAY_HEADER = re.compile(rf"(?P<day>{_MONTH_DAY}),?", re.IGNORECASE)
# A heading such as "three and nine months ended" has no single duration.
_OTHER_MONTH_COUNT = rf"(?P<other_count>(?!\d{{4}}\b){MONTH_COUNT_RE}(?:\s+months?)?\s*(?:and|or|[&/])\s*)?"
_DURATION_RE = re.compile(
    rf"\b(?P<duration>(?:{_OTHER_MONTH_COUNT}{MONTH_COUNT_RE}\s+months?|quarters?|(?P<annual>(?:fiscal\s+)?years?))"
    rf"\s+ended)\b"
    rf"(?:\s+(?P<day>{_MONTH_DAY}))?",
    re.IGNORECASE,
)


def _fund_heading(text: str) -> bool:
    return text.casefold() == "total" or FUND_CLASS_RE.fullmatch(text) is not None


@dataclass(frozen=True)
class _Cell:
    row: int
    height: int
    columns: range
    text: str

    def overlaps(self, other: _Cell) -> bool:
        return self.columns.start < other.columns.stop and other.columns.start < self.columns.stop

    def covers(self, other: _Cell) -> bool:
        return self.columns.start <= other.columns.start and other.columns.stop <= self.columns.stop

    @property
    def column_location(self) -> str:
        first = self.columns.start + 1
        return f"column {first}" if len(self.columns) == 1 else f"columns {first}-{self.columns.stop}"


def _fund_header_row(cells: list[_Cell], index: int) -> bool:
    return any(c.row == index and _fund_heading(c.text)
               and (c.columns.start > 0 or (len(cells) == 1 and len(c.columns) == 1)) for c in cells)


def physical_rows(rows: list[list[str]], spans: dict[tuple[int, int], tuple[int, int]]) -> list[list[_Cell]]:
    """Keep the owner of each span. Padded positions have no source cell."""
    result = [[] for _ in rows]
    for (r, c), (height, width) in spans.items():
        cell = _Cell(r, height, range(c, c + width), rows[r][c])
        for covered in result[r:r + height]:
            covered.append(cell)
    return [sorted(cells, key=lambda cell: cell.columns.start) for cells in result]


def _is_amount(text: str) -> bool:
    token = parse_numeric_token(text)
    return token.is_numeric_candidate or token.status in _MISSING


def _amount_in_cells(parts: list[str]) -> str | None:
    """Read one amount and its printed unit. None means the cells conflict."""
    amounts = [i for i, part in enumerate(parts) if part not in _PREFIXES and part not in _SUFFIXES]
    if not amounts:
        return ""
    if len(amounts) != 1:
        return None
    index, = amounts
    value = parts[index]
    before, after = parts[:index], parts[index + 1:]
    if (before and (len(before) != 1 or before[0] not in _PREFIXES)
            or after and (len(after) != 1 or after[0] not in _SUFFIXES)):
        return None
    token = parse_numeric_token(value)
    if token.status in _MISSING:
        return value
    if (before and token.currency) or (after and (token.is_percent or token.is_ratio)):
        return None
    return " ".join([*before, value]) + "".join(after)


@dataclass
class PeriodColumns:
    header_row: int
    periods: dict[str, range]
    label: int
    note_columns: range
    reserved: set[int]
    problems: list[str]
    compact_class_width: int = 0
    share_classes: bool = False
    undated_columns: frozenset[int] = frozenset()

    def continuation(self, width: int) -> bool:
        # A new fund table must identify its own classes.
        return (not self.problems and not self.undated_columns and self.label == 0 and not self.note_columns
                and width == len(self.periods) + 1
                and not self.share_classes
                and list(self.periods.values()) == [range(i, i + 1) for i in range(1, width)])

    def is_data_row(self, cells: list[_Cell]) -> bool:
        return any(c.text and c.columns.start != self.label and (
            c.columns.start in self.note_columns or _is_amount(c.text) or c.text in _PREFIXES
        ) for c in cells)

    def note_text(self, cells: list[_Cell]) -> str:
        return " ".join(c.text for c in cells if c.text and c.columns.start in self.note_columns
                        and c.columns.stop <= self.note_columns.stop)

    def read_row(self, cells: list[_Cell]) -> tuple[dict[str, str], list[str]]:
        problems = self.problems.copy()
        if not self.periods:
            return {}, problems
        if self.compact_class_width and (
                len(cells) != self.compact_class_width or _is_amount(cells[0].text)
                or any(c.height != 1 or len(c.columns) != 1 for c in cells)):
            return {}, [*problems, "the class-only header requires a row label and one cell per heading"]
        stray = [cell for cell in cells if cell.columns.start not in self.reserved
                 and (_is_amount(cell.text) or cell.text in {"(", ")"})]
        uncertain_sign = set()
        if stray:
            places = ", ".join(str(cell.columns.start + 1) for cell in stray)
            noun = "column" if len(stray) == 1 else "columns"
            if self.share_classes:
                problems.append(f"no unique share-class heading identifies {noun} {places}")
            elif all(self.undated_columns.issuperset(cell.columns) for cell in stray):
                problems.append(f"no reporting date identifies {noun} {places}")
            else:
                return {}, [*problems, f"amount outside the headed columns (column {places})"]
            # A detached parenthesis can change the sign of the amount on its open side.
            for mark in stray:
                if mark.text not in {"(", ")"}:
                    continue
                i = cells.index(mark)
                neighbors = cells[i + 1:] if mark.text == "(" else reversed(cells[:i])
                neighbor = next((c for c in neighbors if c.text and c.text not in _PREFIXES | _SUFFIXES), None)
                if neighbor:
                    uncertain_sign.update(neighbor.columns)

        physical = {col: cell for cell in cells for col in cell.columns}
        amounts = {}
        for period, columns in self.periods.items():
            if not uncertain_sign.isdisjoint(columns):
                problems.append(f"{period} has a sign in an unheaded cell")
                continue
            parts = []
            for col in columns:
                cell = physical.get(col)
                if cell is None:
                    problems.append(f"{period} has an absent source cell")
                    break
                if not cell.text:
                    continue
                if cell.height > 1 or cell.columns.start < columns.start or cell.columns.stop > columns.stop:
                    problems.append(f"{period} shares a source cell across rows or columns")
                    break
                if cell.columns.start == col:
                    parts.append(cell.text)
            else:
                # Some tables print units in independent, unheaded cells.
                for col, markers in ((columns.start - 1, _PREFIXES), (columns.stop, _SUFFIXES)):
                    unit = physical.get(col)
                    if col not in self.reserved and unit and unit.text in markers and len(unit.columns) == unit.height == 1:
                        if col < columns.start:
                            parts.insert(0, unit.text)
                        else:
                            parts.append(unit.text)
                value = _amount_in_cells(parts)
                if value is None:
                    problems.append(f"{period} contains competing amounts or units")
                else:
                    amounts[period] = value
        return amounts, problems


def _dated(text: str) -> bool:
    return bool(YEAR_RE.fullmatch(text) or DATE_RE.fullmatch(text) or
                (YEAR_RE.search(text) and is_period_header_line(text)))


def _is_header(tr: Tag, printed: list[_Cell], fund_header: bool) -> bool:
    if tr.find_parent("thead") is not None:
        return True
    if any(_is_amount(c.text) and not _dated(c.text) for c in printed):
        return False
    names = {c.text.casefold().rstrip(".") for c in printed}
    tags = tr.find_all(["td", "th"], recursive=False)
    return (fund_header or bool(names & (_NOTES | _DESCRIPTIONS))
            or all(_dated(c.text) or is_period_header_line(c.text) or _MONTH_DAY_HEADER.fullmatch(c.text)
                   for c in printed)
            or all(t.name == "th" and t.get("scope") != "row" for t in tags))


def _header_layout(trs: list[Tag], rows: list[list[_Cell]], start: int,
                   context: list[str], fund: bool) -> PeriodColumns:
    last = start - 1
    headers = []
    for index in range(start, len(rows)):
        printed = [c for c in rows[index] if c.row == index and c.text]
        if not printed:
            continue
        if _is_header(trs[index], printed, fund and _fund_header_row(rows[index], index)):
            headers.extend(printed)
            last = index
        elif any(_is_amount(c.text) or _dated(c.text) for c in printed):
            break
    last_row = rows[last] if last >= start else []
    return _period_columns(last, headers, context, last_row if fund else None)


def period_layouts(table: Tag, rows: list[list[_Cell]], context: list[str], kind: str,
                   previous: PeriodColumns | None = None) -> list[PeriodColumns]:
    """Return the printed date or share-class columns in effect at each source row."""
    trs = table.find_all("tr")
    fund = kind == "PartnersCapital"
    layout = _header_layout(trs, rows, 0, context, fund)
    if previous and layout.header_row < 0 and not table.find("caption") and not any(
            detect_statement_heading_type(cell.text) for cells in rows for cell in cells):
        width = max((cell.columns.stop for cells in rows for cell in cells), default=0)
        if previous.continuation(width):
            layout = PeriodColumns(-1, previous.periods, 0, range(0), previous.reserved, [])
    layouts = []
    for index, cells in enumerate(rows):
        if index > layout.header_row:
            printed = [c for c in cells if c.row == index and c.text]
            fund_header = fund and _fund_header_row(cells, index)
            dated_header = any(_dated(c.text) or is_period_header_line(c.text)
                               or c.text.casefold() in _NOTES | _DESCRIPTIONS for c in printed)
            if (fund_header or dated_header) and _is_header(trs[index], printed, fund_header):
                layout = _header_layout(trs, rows, index, context, fund)
        layouts.append(layout)
    return layouts


def _duration_headings(headers: list[_Cell], context: list[str],
                       label: int) -> tuple[list[tuple[_Cell, re.Match[str]]], list[re.Match[str]]]:
    local = [(cell, m) for cell in headers for m in _DURATION_RE.finditer(cell.text)]
    captions = [m for text in context for m in _DURATION_RE.finditer(text) if m["day"]]
    # Annual-only tables already identify their columns by date or year.
    if all(m["annual"] for _, m in local) and all(m["annual"] for m in captions):
        return [], []
    # Only a caption with a printed end day can supply a table-wide duration.
    shared = [m for cell, m in local if m["day"] and cell.columns == range(label, label + 1)]
    return local, shared or captions


def _end_day_key(text: str) -> tuple[str, int]:
    month, day = text.split()
    return month[:3].casefold(), int(day)


def _reporting_period(leaf: _Cell, year: str, local: list[tuple[_Cell, re.Match[str]]],
                      shared: list[re.Match[str]], day_headers: list[tuple[_Cell, str]],
                      multiple_durations: bool) -> tuple[str, str]:
    date = DATE_RE.search(leaf.text)
    leaf_day = date.group().rsplit(maxsplit=1)[0].rstrip(",") if date else ""
    scope = f"{leaf.text} in {leaf.column_location}"
    parents = [(cell, m) for cell, m in local if cell.row <= leaf.row and cell.overlaps(leaf)]
    if any(not cell.covers(leaf) for cell, _ in parents):
        return "", f"{scope} crosses reporting duration headings"
    groups = [m for _, m in parents] or [
        m for m in shared if not leaf_day or _end_day_key(m["day"]) == _end_day_key(leaf_day)
    ]
    if not groups:
        if not date and multiple_durations:
            return "", f"{year} has no unique reporting duration in {leaf.column_location}"
        return date.group() if date else year, ""
    if any(m["other_count"] for m in groups) or len({m["duration"].casefold() for m in groups}) != 1:
        return "", f"{scope} has no unique reporting duration"

    days = [m["day"] for m in groups if m["day"]]
    if leaf_day:
        days.append(leaf_day)
    if any(not m["day"] for m in groups):
        # A month and day may also occupy their own row above the printed year.
        for cell, day in day_headers:
            if cell.row < leaf.row and cell.overlaps(leaf):
                if not cell.covers(leaf):
                    return "", f"{scope} crosses reporting date headings"
                days.append(day)
    if not days:
        return "", f"{scope} has no printed month and day for {groups[0]['duration']}"
    if len({_end_day_key(day) for day in days}) != 1:
        return "", f"the reporting dates above {scope} disagree"
    return f"{groups[0]['duration']} {days[0]}, {year}", ""


def _period_columns(last: int, headers: list[_Cell], context: list[str],
                    fund_header_row: list[_Cell] | None) -> PeriodColumns:
    descriptions = {c.columns.start for c in headers if c.text.casefold().rstrip(".") in _DESCRIPTIONS}
    notes = {c.columns for c in headers if c.text.casefold().rstrip(".") in _NOTES}
    label = next(iter(descriptions), 0)
    note_columns = next(iter(notes), range(0))
    dated = [c for c in headers if _dated(c.text)]
    classes = [c for c in headers if _fund_heading(c.text)] if fund_header_row is not None else []
    # A dated table can include an extra Total. A Total below a spanning year
    # caption is itself the value column.
    if classes and all(c.text.casefold() == "total" for c in classes) and any(
            c.row >= classes[-1].row for c in dated):
        classes = []
    compact_class_width = 0
    # Some class headers omit the description cell. Each body row must then have
    # one description followed by exactly one physical cell per printed heading.
    if (classes and fund_header_row and classes[0].columns.start == 0 and label == 0 and not notes
            and classes == [c for c in fund_header_row if c.text]
            and all(c.height == 1 and c.columns == range(i, i + 1) for i, c in enumerate(fund_header_row))):
        compact_class_width = len(fund_header_row) + 1
        classes = [replace(c, columns=range(i, i + 1)) for i, c in enumerate(fund_header_row, 1) if c.text]
    value_headers = classes or dated
    leaves = [c for c in value_headers if not any(other.row > c.row and other.columns.start in c.columns
                                                  for other in value_headers)]
    issues = []
    if len(descriptions) > 1 or len(notes) > 1 or label in note_columns:
        return PeriodColumns(last, {}, label, note_columns, set(), ["description and note columns are ambiguous"])
    if any(label in c.columns or any(col in c.columns for col in note_columns) for c in leaves):
        return PeriodColumns(last, {}, label, note_columns, set(), ["reporting headers overlap the description or note column"])
    if not leaves:
        headings = "share-class or reporting-date headings" if fund_header_row is not None else "reporting dates"
        return PeriodColumns(last, {}, label, note_columns, set(), [f"no {headings} identify the amount columns"])

    local_groups, shared_groups = _duration_headings(headers, context, label)
    multiple_durations = len({m.group().casefold() for _, m in local_groups}) > 1
    day_headers = [(c, m["day"]) for c in headers if (m := _MONTH_DAY_HEADER.fullmatch(c.text))]
    candidates = []
    reserved = {label, *note_columns}
    for leaf in sorted(leaves, key=lambda cell: cell.columns.start):
        reserved.update(leaf.columns)
        if classes:
            candidates.append((leaf.text, leaf))
            continue
        years = YEAR_RE.findall(leaf.text)
        if len(years) != 1:
            issues.append(f"the header in {leaf.column_location} contains multiple reporting dates ({leaf.text})")
            continue
        if any(other.row < leaf.row and other.columns == leaf.columns and len(YEAR_RE.findall(other.text)) == 1
               and YEAR_RE.findall(other.text) != years for other in dated):
            issues.append(f"the reporting dates above {leaf.text} in {leaf.column_location} disagree")
            continue
        period, problem = _reporting_period(leaf, years[0], local_groups, shared_groups, day_headers, multiple_durations)
        if problem:
            issues.append(problem)
        else:
            candidates.append((period, leaf))

    positions = defaultdict(list)
    for period, leaf in candidates:
        positions[period.casefold()].append(leaf.columns.start + 1)
    periods = {}
    for period, leaf in candidates:
        named_columns = positions[period.casefold()]
        if len(named_columns) > 1:
            if leaf.columns.start + 1 == named_columns[0]:
                places = ", ".join(map(str, named_columns))
                issues.append(f"{period} labels multiple columns ({places})")
            continue
        conflicting = next((c for c in classes if c.row < leaf.row and c.overlaps(leaf)
                            and c.text.casefold() not in {"total", period.casefold()}), None)
        if conflicting:
            issues.append(f"{conflicting.text} and {period} give conflicting share-class headings")
        elif any(c.row > leaf.row and c.columns.start in leaf.columns and c.text not in _PREFIXES | _SUFFIXES
                 for c in headers):
            issues.append(f"{period} has additional column headings")
        else:
            periods[period] = leaf.columns
    # A heading such as Amount does not identify a share class. Notes and
    # explicit change measures can have their own numbers beside the balances.
    for cell in headers:
        if (not is_period_header_line(cell.text) and cell.text not in _PREFIXES | _SUFFIXES
                and (not classes or cell.text.casefold() in _CHANGE_HEADINGS)
                and not any(cell.overlaps(leaf) for leaf in leaves)):
            reserved.update(cell.columns)
    undated_columns = frozenset(col for cell, m in local_groups if not m["day"]
                                for col in cell.columns if col not in reserved)
    return PeriodColumns(last, periods, label, note_columns, reserved, list(dict.fromkeys(issues)),
                         compact_class_width, share_classes=bool(classes), undated_columns=undated_columns)
