"""Read ruled, banded PDF investment schedules whose last column is a NAV percentage."""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
import re

import pdfplumber

from financial_statement_extract.equity_layout import _lines
from financial_statement_extract.table_layout import SINGLE_NUMBER
from financial_statement_extract.normalization import parse_numeric_token
from financial_statement_extract.structure import DATE_RE, detect_statement_unit_note, infer_company_name

KIND = "ScheduleOfInvestments"
LEAF_HEADER = "investment asset geography fair value net assets"
HEADERS = ["investment", "asset", "geography", "fair value", "fair value as a percentage of net assets"]
PAIR = re.compile(r"(?<!\S)([$€£¥]?\s*\(?[\d,]+(?:\.\d+)?\)?)\s+(\(?[\d,]+(?:\.\d+)?\s*%\)?)\s*$")

NOTES_START = re.compile(r"^(?:[A-Z][A-Z/]{1,11}\s+\w.*\.$|\([a-z0-9]+\)\s+\w|(?i:see (?:accompanying )?notes)\b)")


class ScheduleGeometryError(ValueError):
    """The printed columns, band boundaries and source amounts could not be reconciled."""


def _cells(words, boundaries):
    cells = [[] for _ in range(len(boundaries) + 1)]
    for word in words:
        left = bisect_right(boundaries, word["x0"] + .1)
        if left != bisect_right(boundaries, word["x1"] - .1):
            raise ScheduleGeometryError("A source word crosses a schedule column boundary.")
        cells[left].append(word["text"])
    return [" ".join(parts) for parts in cells]


def _header(page, lines, index):
    # Adjacent painted fragments form one underline. White gaps distinguish the
    # logical columns, including the separate geography and fair-value columns.
    bottom = max(w["bottom"] for w in lines[index])
    rules = [r for r in page.rects if 0 < r["height"] < 1.5 and bottom - 2 <= r["top"] <= bottom + 4]
    for y in sorted({r["top"] for r in rules}):
        spans = []
        for r in sorted((r for r in rules if abs(r["top"] - y) < .15), key=lambda r: r["x0"]):
            if spans and r["x0"] <= spans[-1][1] + .5:
                spans[-1][1] = max(spans[-1][1], r["x1"])
            else:
                spans.append([r["x0"], r["x1"]])
        if len(spans) != len(HEADERS):
            continue
        boundaries = [(left[1] + right[0]) / 2 for left, right in zip(spans, spans[1:])]
        for start in range(index, max(-1, index - 5), -1):
            words = [w for line in lines[start:index + 1] for w in line]
            labels = _cells(words, boundaries)
            if [h.casefold() for h in labels] == HEADERS:
                return spans, boundaries, labels
    raise ScheduleGeometryError("The five printed column headings could not be bound to separate underlines.")


def _row_edges(page, spans, start):
    # Each full-width shading band marks one logical row. The unshaded interval
    # between consecutive bands is the next row, even when a label wraps.
    bands = defaultdict(list)
    for r in page.rects:
        if r["height"] > 3 and r["bottom"] > start:
            bands[r["top"], r["bottom"]].append(r)
    edges = set()
    for (top, bottom), rects in bands.items():
        if (any(abs(r["x0"] - spans[0][0]) < 1 and any(abs(r["x1"] - end) < 1 for _, end in spans[:2])
                for r in rects)
                and any(abs(r["x0"] - spans[-1][0]) < 1 for r in rects)):
            edges.update((top, bottom))
    if len(edges) < 4:
        raise ScheduleGeometryError("The printed row bands do not establish enough schedule row boundaries.")
    return sorted(edges)


def _page_grid(page, source, schema, header_index):
    lines = _lines(page.extract_words(x_tolerance=1, y_tolerance=2))
    words_text = [" ".join(w["text"] for w in line) for line in lines]
    source_lines = [r["raw_text"] for r in source]
    if ([re.sub(r"\s", "", t) for t in words_text] != [re.sub(r"\s", "", t) for t in source_lines]):
        raise ScheduleGeometryError("PDF word geometry and the source text disagree on schedule lines.")
    if header_index is not None:
        schema = _header(page, lines, header_index)
    spans, boundaries, labels = schema
    start = header_index + 1 if header_index is not None else 0
    if start >= len(lines):
        raise ScheduleGeometryError("The printed schedule header has no body rows.")
    edges = _row_edges(page, spans, lines[start][0]["top"])
    # Standalone footnotes and abbreviations follow the table. Keep their
    # literal text on the source grid, outside the analytical rows.
    groups = defaultdict(list)
    notes = []
    for i in range(start, len(lines)):
        line = lines[i]
        top = min(w["top"] for w in line)
        if top > edges[-1] and (notes or NOTES_START.match(words_text[i])):
            if not notes or not words_text[i].isdigit():
                notes.append(words_text[i])
            continue
        groups[bisect_right(edges, top)].append(i)
    rows = [labels] if header_index is not None else []
    prepared = []
    pairs = []
    for indices in groups.values():
        words = [w for i in indices for w in lines[i]]
        # A single unbroken sector caption can extend into an empty Asset cell.
        if (len(indices) == 1 and words[0]["x0"] < boundaries[0] and words[-1]["x1"] < boundaries[1]
                and all(right["x0"] - left["x1"] < 5 for left, right in zip(words, words[1:]))):
            contents = [words_text[indices[0]], "", "", "", ""]
        else:
            contents = _cells(words, boundaries)
        amount, percent = contents[-2:]
        if amount or percent:
            percent = re.sub(r"\s+%", "%", percent)
            if (not SINGLE_NUMBER.fullmatch(amount) or not SINGLE_NUMBER.fullmatch(percent)
                    or parse_numeric_token(amount).is_percent or not parse_numeric_token(percent).is_percent):
                raise ScheduleGeometryError("A band has ambiguous fair-value or percentage cells.")
            contents[-1] = percent
            pairs.append((re.sub(r"\s", "", amount), percent))
        elif any(contents[1:]):
            raise ScheduleGeometryError("A multi-column schedule row has no matching value and percentage.")
        rows.append(contents)
        label = contents[0]
        if not label:
            continue  # The source grid retains the unlabeled subtotal.
        item = dict(source[indices[0]], statement_type_hint=KIND, source_period_labels=labels[-2:])
        if amount:
            item.update(raw_text=" ".join(v for v in (label, amount, percent) if v),
                        source_amount_cells=[label, amount, percent])
        else:
            item.update(raw_text=label, row_type_hint="section")
        prepared.append(item)
    expected = [tuple(re.sub(r"\s", "", token) for token in m.groups())
                for text in source_lines[start:] if (m := PAIR.search(text))]
    if not pairs or pairs != expected:
        raise ScheduleGeometryError("The ordered value and percentage pairs do not match the PDF text.")
    rows.extend([[note, "", "", "", ""] for note in notes])
    return schema, rows, prepared


def prepare_banded_schedule(path, parser_rows, plan):
    """Use a verified source grid for presentation and its same cells for parsing."""
    pages = [p for p in plan.pages if p.page in plan.selected_pages and p.statement_type == KIND]
    if not pages or any(set(p.statement_types or (p.statement_type,)) != {KIND} for p in pages):
        return parser_rows, [], []
    by_page = defaultdict(list)
    for r in parser_rows:
        by_page[r.get("source_page")].append(r)
    headers = {p.page: next((i for i, r in enumerate(by_page[p.page][:30])
                             if r["raw_text"].casefold().strip() == LEAF_HEADER), None) for p in pages}
    if headers[pages[0].page] is None:
        return parser_rows, [], []
    grids, mapped = [], {}
    schema = None
    company = ""
    try:
        with pdfplumber.open(path) as pdf:
            for i, p in enumerate(pages):
                if i and headers[p.page] is None and (pages[i-1].page + 1 != p.page or pages[i-1].source_title != p.source_title):
                    raise ScheduleGeometryError("A continuation page lacks the preceding schedule's column evidence.")
                source = by_page[p.page]
                schema, rows, mapped[p.page] = _page_grid(pdf.pages[p.page-1], source, schema, headers[p.page])
                prefix = source[:headers[p.page]] if headers[p.page] is not None else []
                title_index = next((i for i, row in enumerate(prefix)
                                    if row["raw_text"].strip() == p.source_title), None)
                if title_index is not None:
                    issuer = infer_company_name(prefix[:title_index])
                    company = issuer if issuer != "Unknown Company" else ""
                captions = [r["raw_text"] for r in prefix if DATE_RE.fullmatch(r["raw_text"].strip())
                            or r["raw_text"].strip("() ").casefold() == "unaudited"]
                unit = detect_statement_unit_note(prefix)["raw_unit_note"]
                if unit:
                    captions.append(unit)
                grid_id = f"P{p.page:04d}_SCHEDULE_GEOMETRY"
                # This analytical header uses only the two source amount headings.
                # The presentation grid retains every descriptive source column.
                mapped[p.page].insert(0, dict(source[0], raw_text=" ".join(schema[2][-2:]), schedule_value_headers=True,
                                              statement_type_hint=KIND, source_title=p.source_title,
                                              source_period_labels=schema[2][-2:]))
                preamble = [dict(r, statement_type_hint=KIND, source_title=p.source_title) for r in prefix
                            if r["raw_text"] in (p.source_title, company, *captions)]
                mapped[p.page][:0] = preamble
                grids.append(dict(table_id=grid_id, source_page=p.page, source_order=0, statement_type=KIND,
                                  source_title=p.source_title, flavor="schedule_geometry", rows=rows,
                                  source_context=captions, company_name=company, spans=[]))
    except ScheduleGeometryError as exc:
        return parser_rows, [], [dict(Check="Investment schedule geometry", Scope=f"Page {p.page}",
                                     Status="WARN", Detail=f"{exc} Review the original schedule grids.")]
    result = []
    for row in parser_rows:
        p = row.get("source_page")
        if p in mapped:
            result.extend(mapped[p])
            mapped[p] = []
        else:
            result.append(row)
    return result, grids, [dict(Check="Investment schedule geometry", Scope=f"Page {g['source_page']}",
                                Status="PASS", Detail="Source row bands and five printed columns verified against the ordered fair-value and percentage pairs.")
                           for g in grids]
