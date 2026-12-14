"""Recover issuer movement and accompanying swap grids from corroborated PDF column boundaries."""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from financial_statement_extract.detection import affiliate_sections, financial_rows, is_section_boundary
from financial_statement_extract.schedule_source_rows import _tokens
from financial_statement_extract.table_layout import selected_grids
from financial_statement_extract.structure import detect_statement_heading_type, detect_statement_unit_note

KIND = "ScheduleOfInvestments"
CURRENCY = re.compile(r"[$£€¥]")
AMOUNT = re.compile(r"(?:[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)|[-\u2013\u2014])")
COLUMN_NAMES = ("Company", "Portfolio Company", "Issuer", "Net Change In Unrealized Gain/(Loss)", "Realized Gain/(Loss)",
                "Transfers", "Interest Income", "Dividend Income", "Other Income", "Company Receives", "Company Pays",
                "Maturity Date", "Notional Amount", "Fair Market Value", "Upfront (Payments) / Receipts",
                "Change in Unrealized Gains / (Losses)")
COLS = {"".join(label.lower().split()): label for label in COLUMN_NAMES}


def _header(cell):
    key = "".join(cell.casefold().split())
    label = COLS.get(key)
    if label:
        return label
    if re.fullmatch(r"gross(?:additions|reductions)(?:\([a-z0-9]+\))?", key):
        label = "Gross Additions" if key.startswith("grossadditions") else "Gross Reductions"
        return (label + " " + key[key.index("("):]) if "(" in key else label
    date = re.fullmatch(r"fairvalueat([a-z]+)(\d{1,2}),(\d{4})", key)
    if date:
        return f"Fair Value at {date[1].title()} {date[2]}, {date[3]}"
    return ""


def _amount(cells):
    # Only join digits when the upper fragment has an unfinished thousands group.
    # Never join adjacent complete numbers or collapse an unprinted dash to zero.
    text = " ".join(v for v in cells if v).strip()
    currencies = CURRENCY.findall(text)
    if len(currencies) > 1:
        return None
    parts = CURRENCY.sub("", text).strip()
    parts = re.sub(r"\(\s+", "(", parts)
    parts = re.sub(r"\s+\)", ")", parts)
    found = re.fullmatch(r"(\(?\d{1,3}(?:,\d{3})*,\d{1,2})\s+(\d{1,2}\)?)", parts)
    if found:
        parts = found[1] + found[2]
    if not AMOUNT.fullmatch(parts):
        return None
    return (currencies[0] + " " if currencies else "") + parts


def _source_span(row, source, start, stop):
    wanted = _tokens(" ".join(row))
    matches = []
    depth = 1 + max(len(cell.splitlines()) for cell in row)
    for first in range(start, stop):
        seen = Counter()
        for end in range(first, min(first + depth, stop)):
            seen.update(_tokens(source[end]["raw_text"]))
            if seen == wanted:
                matches.append((first, end))
                break
            if seen - wanted:
                break
    return matches[0] if len(matches) == 1 else None


def _validated_grid(table, records, sections):
    rows = table["rows"]
    if not rows:
        return None
    first = rows[0]
    is_swap = any(re.search(r"\b(?:interest rate|currency) swaps? as of\b", v, re.I) for v in first)
    head = 1 if is_swap else 0
    if len(rows) < head + 3:
        return None
    headers = [(c, _header(v)) for c, v in enumerate(rows[head]) if v.strip()]
    if not headers or any(not label for _, label in headers):
        return None
    labels = [name for _, name in headers]
    if is_swap:
        if labels != list(COLUMN_NAMES[-7:]) or headers[0][0] == 0:
            return None
        headers.insert(0, (0, ""))
    elif not (headers[0][0] == 0 and labels[0] in COLUMN_NAMES[:3]
              and sum(label.startswith("Fair Value at ") for label in labels) == 2
              and any(label.startswith("Gross Additions") for label in labels)
              and any(label.startswith("Gross Reductions") for label in labels)):
        return None
    ends = [c for c, _ in headers[1:]] + [len(rows[head])]
    display = [[label for _, label in headers]]
    claims = [[]]
    seen_lines = set()
    section = None
    # A repeated wrap above and below one issuer can produce two apparent
    # matches. The following total pins the end of the issuer row.
    next_start = len(records)
    for row in reversed(rows[head + 1:]):
        span = _source_span(row, records, 0, next_start)
        if span is None or seen_lines.intersection(range(span[0], span[1] + 1)):
            return None
        next_start = span[0]
        if not is_swap:
            group = next((s for s in sections if s[0] < span[0] <= span[1] <= s[1]), None)
            if group is None or (section is not None and section != group):
                return None
            section = group
        data = []
        groups = [list(row[left:right]) for (left, _), right in zip(headers, ends)]
        for idx in range(1, len(groups) - 1):
            # A standalone currency cell may lie immediately left of its
            # printed heading. Shift the symbol only when both amounts validate.
            left, right = groups[idx], groups[idx + 1]
            if (left and CURRENCY.fullmatch(left[-1]) and not CURRENCY.search("".join(right))
                    and _amount(left[:-1]) is not None and _amount(right) is not None):
                right.insert(0, left.pop())
        for idx, cells in enumerate(groups):
            text = " ".join(" ".join(cells).split())
            if idx == 0 or (is_swap and idx < 4):
                data.append(text)
            else:
                value = _amount(cells)
                if value is None:
                    return None
                data.append(value)
        if not data[0]:
            return None
        seen_lines.update(range(span[0], span[1] + 1))
        display.append(data)
        claims.append([{"source_page": table["source_page"], "line_no": records[i]["line_no"]}
                       for i in range(span[0], span[1] + 1)])
    display[1:] = reversed(display[1:])
    claims[1:] = reversed(claims[1:])
    if not display[-1][0].casefold().startswith("total") or not any(
            re.search("[A-Za-z]", row[0]) and not row[0].casefold().startswith("total") for row in display[1:]):
        return None
    caption = next(v for v in first if v.strip()) if is_swap else records[section[0]]["raw_text"]
    return ({**table, "table_id": table["table_id"] + "_COLUMNS", "statement_type": KIND,
             "flavor": "schedule_movement_columns", "rows": display, "row_sources": claims,
             "spans": [], "column_bounds": [], "row_bounds": [], "source_table_ids": [table["table_id"]],
             "source_context": [caption]}, seen_lines, section)


def restore_affiliate_grids(blocks, cells, text_rows, page_plan, partial_issues):
    if not page_plan:
        return blocks, []
    excluded = {page for issue in partial_issues or () for page in issue.pages}
    owners = {p.page: p for p in page_plan.pages if p.page in page_plan.selected_pages and p.page not in excluded
              and p.statement_type == KIND and set(p.statement_types or (KIND,)) == {KIND}}
    source = defaultdict(list)
    for r in text_rows:
        if r.get("source_page") in owners:
            source[r["source_page"]].append(r)
    if not any("affiliated investments" in r["raw_text"].casefold() for records in source.values() for r in records):
        return blocks, []
    sections_by_page = {}
    last_unit = None
    units = {}
    for item in sorted(page_plan.pages, key=lambda p: p.page):
        page = item.page
        if page not in owners:
            if item.statement_type and item.statement_type != KIND:
                last_unit = None
            continue
        records = source[page]
        printed_unit = detect_statement_unit_note(records[:12]).get("raw_unit_note")
        has_title = any(detect_statement_heading_type(r["raw_text"]) == KIND for r in records[:12])
        if has_title and printed_unit:
            last_unit = (page, printed_unit)
        if last_unit or printed_unit:
            units[page] = (page, printed_unit) if printed_unit else last_unit
        lines = [r["raw_text"] for r in records]
        bound = next((i for i, v in enumerate(lines) if is_section_boundary(v, previous_line=lines[i-1] if i else "")), len(lines))
        sections = affiliate_sections(lines[:bound])
        if sections:
            sections_by_page[page] = sections
            source[page] = records[:bound]
        if bound < len(lines):
            last_unit = None
    observations = [dict(c, selected=True) for c in cells if c.get("source_page") in sections_by_page
                    and c.get("flavor") == "pdfplumber"]
    candidates = defaultdict(list)
    for table in selected_grids(observations):
        candidates[table["source_page"]].append(table)
    replacements, audit = {}, []
    for page, alternatives in candidates.items():
        if any(t.get("flavor") == "schedule_geometry" for t in blocks if t["source_page"] == page):
            continue
        records = source[page]
        sections = sections_by_page[page]
        verified = [_validated_grid(t, records, sections) for t in alternatives]
        if not all(verified) or {s for _, _, s in verified if s} != set(sections):
            continue
        seen = set()
        for _, line_numbers, _ in verified:
            if seen.intersection(line_numbers):
                break
            seen.update(line_numbers)
        else:
            # A second unrelated financial table could have fallen outside the
            # ruled candidates. Preserve the original selection in that case.
            header_lines = {i for start, end in sections for i in range(start, end + 1)
                            if not any(re.match(r"^(?:portfolio )?(?:company|issuer)\b", records[j]["raw_text"], re.I)
                                       for j in range(start, i))}
            if any(i not in seen and i not in header_lines and financial_rows(r["raw_text"])
                   and len(re.findall(r"(?:[$£€¥]\s*)?(?:\(?\d[\d,]*\)?|[-\u2013\u2014])(?=\s|$)", r["raw_text"])) >= 4
                   and not re.match(r"^\([a-z0-9]+\)\s", r["raw_text"], re.I)
                   for i, r in enumerate(records)):
                continue
            unit = units.get(page)
            grids = []
            for t, _, _ in verified:
                t["source_title"] = owners[page].source_title
                if unit:
                    t["source_context"].append(unit[1])
                    t["unit_source_page"] = unit[0]
                grids.append(t)
            replacements[page] = grids
            audit.append(dict(Check="Investment schedule movement columns", Scope=f"Page {page}", Status="INFO",
                              Detail="All issuer or trade rows and totals matched the original printed lines and their table columns."))
    if not replacements:
        return blocks, []
    kept = [t for t in blocks if t["source_page"] not in replacements or t["statement_type"] != KIND]
    kept.extend(t for grids in replacements.values() for t in grids)
    kept.sort(key=lambda t: (t["source_page"], t["source_order"]))
    return kept, audit
