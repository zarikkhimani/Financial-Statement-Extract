"""Recover PDF equity components from body-column geometry and source headers."""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
import re

import pdfplumber
import pandas as pd

from financial_statement_extract.normalization import parse_numeric_token
from financial_statement_extract.statements import VALUE_TOKEN, _match_desc_first
from financial_statement_extract.detection import is_section_boundary
from financial_statement_extract.structure import detect_statement_unit_note, infer_company_name
from financial_statement_extract.table_layout import SINGLE_NUMBER


class EquityLayoutError(ValueError):
    pass


def _key(values):
    return tuple((t.status, t.value) for t in map(parse_numeric_token, values))


def _label(text):
    # Superscript footnotes can occupy a separate word line. They do not change
    # row identity; dates, ordinary digits and all amount tokens remain intact.
    return re.sub(r"\s+", " ", re.sub(r"\(\d+\)", "", text)).strip().casefold()


def _end_of_statement(text):
    return (is_section_boundary(text)
            or re.match(r"^(?:see (?:accompanying )?notes|the accompanying notes)", text, re.I)
            or (re.match(r"^\(\d+\)\s+[A-Za-z]", text)
                and not re.search(rf"\s{VALUE_TOKEN}\s*$", text, re.I)))


PERIOD_CAPTION = re.compile(r"^(?:\d+|three|six|nine|twelve)\s+(?:months?|years?)\s+ended\s+.+\b(?:19|20)\d{2}:?$", re.I)


def _lines(words):
    lines = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        # Bold balance labels and regular amounts can differ slightly in font
        # ascent on the same baseline. Full text-vector validation follows.
        if not lines or abs(lines[-1][0]["top"] - word["top"]) > 3:
            lines.append([])
        lines[-1].append(word)
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _component_headers(header_lines, major, *, wrapped_parents=False):
    boundaries = [c[2] for c in major[:-1]]
    # The lowest header line supplies each leaf column. Upper text either belongs
    # to one leaf or spans leaves (for example Common Stock over Shares/Par Amount).
    leaf = [""] * len(major)
    parents = []
    for line_index, line in enumerate(header_lines):
        groups = []
        for word in line:
            if groups and word["x0"] - groups[-1]["x1"] <= 4:
                groups[-1]["text"] += " " + word["text"]
                groups[-1]["x1"] = word["x1"]
            else:
                groups.append(dict(word))
        for group in groups:
            # Centered statement captions can span component columns without
            # being parent headings. Keep them in source context, not the schema.
            if (re.fullmatch(r"\(?unaudited\)?", group["text"], re.I)
                    or detect_statement_unit_note([{"raw_text": group["text"]}])["raw_unit_note"]):
                continue
            if group["x0"] < major[0][2] - 2:
                continue
            left = bisect_right(boundaries, group["x0"] + 1)
            right = bisect_right(boundaries, group["x1"] - 1)
            if right >= len(major):
                raise EquityLayoutError("An equity header extends beyond the detected component columns.")
            if right > left and line_index < len(header_lines)-1:
                if wrapped_parents and any(p[:2] == (left, right) for p in parents):
                    for i, (start, end, text) in enumerate(parents):
                        if (start, end) == (left, right):
                            parents[i] = (start, end, f"{text} {group['text']}")
                            break
                else:
                    parents.append((left, right, group["text"]))
            elif right == left:
                leaf[left] = (leaf[left] + " " + group["text"]).strip()
            else:
                raise EquityLayoutError("A leaf equity header crosses component boundaries.")
    if not all(leaf[1:]):
        raise EquityLayoutError("Not every equity component has a source header.")
    paths = [" ".join(text for left, right, text in parents if left <= c <= right) + " " + v
             for c, v in enumerate(leaf) if c]
    if len({v.casefold() for v in paths}) != len(leaf)-1:
        raise EquityLayoutError("Equity component headers are not unique.")
    parent_row = [""] * len(major)
    occupied = set()
    for left, right, text in parents:
        if occupied & set(range(left, right+1)):
            raise EquityLayoutError("Equity parent headers overlap ambiguously.")
        occupied.update(range(left, right+1))
        parent_row[left] = text
    return leaf, parents, parent_row


def equity_component_grid(page, found):
    """Use a wide data table, never a small parent-header box, to anchor columns."""
    candidates = []
    for table in found:
        for row in table.rows:
            major = [c for c in row.cells if c and c[2] - c[0] >= 15]
            if len(major) >= 3 and major[0][2] - major[0][0] >= page.width * .25:
                candidates.append((table, major))
    if not candidates:
        raise EquityLayoutError("No reliable equity component column boundaries were found.")
    # Parent headers span several body columns. The leaf schema comes from
    # the most detailed rows, including rows below the first table header.
    width = max(len(major) for _, major in candidates)
    candidates = [(table, major) for table, major in candidates if len(major) == width]
    _, major = min(candidates, key=lambda pair: pair[0].bbox[1])
    boundaries = [c[2] for c in major[:-1]]
    for _, other in candidates:
        if len(other) != len(major) or any(abs(a[2]-b[2]) > 2 for a, b in zip(major, other)):
            raise EquityLayoutError("Equity table boxes disagree on component column boundaries.")
    lines = _lines(page.extract_words(x_tolerance=1, y_tolerance=2))
    stop = next((i for i, line in enumerate(lines) if _end_of_statement(" ".join(w["text"] for w in line))), len(lines))
    lines = lines[:stop]

    def cells(line):
        row = [""] * len(major)
        for word in line:
            col = bisect_right(boundaries, (word["x0"] + word["x1"]) / 2)
            row[col] = (row[col] + " " + word["text"]).strip()
        return row

    def is_data(row):
        return bool(row[0] and any(row[1:]) and all(
            parse_numeric_token(v).status in {"NUMERIC", "DASH", "NA", "NM", "BLANK"} for v in row[1:]))

    first_data = next((i for i, line in enumerate(lines) if is_data(cells(line))), None)
    if first_data is None:
        raise EquityLayoutError("No equity data rows were found under the source headers.")
    top = lines[first_data][0]["top"]
    header_lines = [line for line in lines[:first_data] if top - 60 <= line[0]["top"]]
    if not header_lines:
        raise EquityLayoutError("Equity component headers are missing above the data columns.")

    leaf, parents, parent_row = _component_headers(header_lines, major)
    rows = ([parent_row] if parents else []) + [leaf]
    kinds = (["parent_header"] if parents else []) + ["header"]
    sources = [[] for _ in rows]
    spans = [(0, left, 1, right-left+1) for left, right, _ in parents]
    captions = [(i, " ".join(w["text"] for w in line).rstrip(":")) for i, line in enumerate(lines)
                if PERIOD_CAPTION.fullmatch(" ".join(w["text"] for w in line))]
    sections = []
    current_caption = next((caption for i, caption in reversed(captions) if i < first_data), "")
    section_start = len(rows)
    in_header = False
    repeated_header = []
    for i, line in enumerate(lines[first_data:], first_data):
        caption = next((caption for index, caption in captions if index == i), None)
        if caption is not None:
            sections.append(dict(start=section_start, end=len(rows), caption=current_caption))
            if in_header:
                raise EquityLayoutError("An equity period caption has no data block.")
            current_caption, section_start, in_header = caption, len(rows), True
            repeated_header = []
            continue
        row = cells(line)
        if in_header:
            if not is_data(row):
                repeated_header.append(line)
                continue
            repeated = _component_headers(repeated_header, major)
            if repeated != (leaf, parents, parent_row):
                raise EquityLayoutError("Equity period blocks disagree on source component headings.")
            in_header = False
        if not row[0] and not is_data(row):
            if any(parse_numeric_token(v).status == "NUMERIC" for v in row[1:]) and i < len(lines)-1:
                raise EquityLayoutError("An equity row has an unresolved wrapped label.")
            continue
        if re.fullmatch(r"\(\d+\)", row[0]) and not any(row[1:]):
            continue
        if any(row[1:]):
            if not row[0]:
                raise EquityLayoutError("An equity row has missing component text or an unresolved wrapped label.")
            for value in row[1:]:
                token = parse_numeric_token(value)
                if token.status not in {"NUMERIC", "DASH", "NA", "NM", "BLANK"} or (token.status == "NUMERIC" and not SINGLE_NUMBER.fullmatch(value)):
                    raise EquityLayoutError("An equity component contains ambiguous numeric text.")
            kind = "data"
        else:
            kind = "section"
        rows.append(row)
        kinds.append(kind)
        sources.append([dict(text=w["text"], x0=w["x0"], x1=w["x1"], top=w["top"]) for w in line])
    if in_header:
        raise EquityLayoutError("An equity period caption has no data block.")
    if kinds.count("data") < 2:
        raise EquityLayoutError("Too few equity data rows to verify the component layout.")

    # Independently check row order and complete vectors against page text. This
    # catches dropped rows in gaps, combined numbers, and wrong geometric assignments.
    text_rows = []
    for text in (page.extract_text() or "").splitlines():
        if _end_of_statement(text):
            break
        matched = next((m for n in range(len(major)-1, 1, -1) if (m := _match_desc_first(text, n))), None)
        if matched:
            label, values = matched
            if re.search(r"[A-Za-z]", label):
                text_rows.append((_label(label), _key(values)))
    geometry_rows = [(_label(row[0]), _key(v for v in row[1:] if v))
                     for row, kind in zip(rows, kinds) if kind == "data"]
    if text_rows != geometry_rows:
        raise EquityLayoutError("Equity geometry has a missing component or does not match the complete source text rows in order.")
    if captions:
        sections.append(dict(start=section_start, end=len(rows), caption=current_caption))
    balances = [i for i, (row, kind) in enumerate(zip(rows, kinds))
                if kind == "data" and re.match(r"^Balance (?:at|as of)\b", row[0], re.I)]
    if not captions and len(balances) % 2 == 0:
        for start, end in zip(balances[::2], balances[1::2]):
            period = re.search(r"^Total .*? for the (.+)$", rows[end-1][0], re.I)
            if period:
                sections.append(dict(start=start, end=end+1, caption=period[1], caption_source_row=end-1))
    # Split only when the source establishes every block, including all data.
    if {i for section in sections for i in range(section["start"], section["end"])} != set(range(kinds.index("data"), len(rows))):
        sections = []
    return dict(rows=rows, row_kinds=kinds, row_sources=sources, spans=spans,
                period_sections=sections,
                component_labels=leaf[1:], column_bounds=[list(c[::2]) for c in major],
                header_words=[[dict(text=w["text"], x0=w["x0"], x1=w["x1"], top=w["top"])
                               for w in line] for line in header_lines])


def _word_cells(words, boundaries):
    cells = [[] for _ in range(len(boundaries) + 1)]
    for word in words:
        column = bisect_right(boundaries, (word["x0"] + word["x1"]) / 2)
        cells[column].append(word["text"])
    return [" ".join(parts) for parts in cells]


def _share_class_grid(page, tables):
    """Read class-by-class rollforwards from printed column and row boundaries."""
    lines = _lines(page.extract_words(x_tolerance=1, y_tolerance=2))
    for i, (parents, leaves) in enumerate(zip(lines, lines[1:])):
        classes = [j for j, w in enumerate(parents) if w["text"].casefold() == "class"]
        if (len(classes) >= 2 and classes[0] == 0 and len(leaves) == len(classes) + 1
                and leaves[-1]["text"].casefold() == "total"
                and all(w["text"].casefold() in {"units", "shares"} for w in leaves[:-1])):
            break
    else:
        return None
    anchors = [(w["x0"] + w["x1"]) / 2 for w in leaves]
    headings = []
    for j, end, anchor, leaf in zip(classes, [*classes[1:], len(parents)], anchors, leaves):
        group = parents[j:end]
        if len(group) < 2 or not group[0]["x0"] <= anchor <= group[-1]["x1"]:
            return None
        headings.append(" ".join(w["text"] for w in [*group, leaf]))
    if len(set(headings)) != len(headings):
        return None
    headings.append(leaves[-1]["text"])

    body = []
    for line in lines[i+2:]:
        raw = " ".join(w["text"] for w in line)
        if _end_of_statement(raw) or (raw.isdigit() and line[0]["top"] > page.height * .9):
            break
        body.append(line)
    if not body:
        return None
    # Shaded or ruled rows also delimit the alternating unboxed rows between them.
    rules = [r for t in tables for r in t.rows if r.cells and r.cells[0]
             and r.bbox[1] >= leaves[0]["top"] and r.bbox[1] <= body[-1][0]["bottom"]
             and r.cells[0][2] < anchors[0] and r.bbox[2] > anchors[-1]]
    if len(rules) < 2 or any(abs(r.cells[0][2] - rules[0].cells[0][2]) > 1 for r in rules):
        return None
    words = [w for line in body for w in line]
    edges = {c[2] for r in rules for c in r.cells if c}
    cuts = [rules[0].cells[0][2]]
    for left, right in zip(anchors, anchors[1:]):
        candidates = [x for x in edges if left < x < right
                      and not any(w["x0"] + .5 < x < w["x1"] - .5 for w in words)]
        if not candidates:
            return None
        cuts.append(min(candidates, key=lambda x: abs(x - (left + right) / 2)))
    y_edges = sorted({edge for r in rules for edge in (r.bbox[1], r.bbox[3])})
    bands = {}
    for line in body:
        mids = {bisect_right(y_edges, (w["top"] + w["bottom"]) / 2) for w in line}
        if len(mids) != 1:
            return None
        bands.setdefault(mids.pop(), []).append(line)

    rows, kinds, sources = [["", *headings]], ["header"], [[]]
    source_text = "".join((page.extract_text() or "").split())
    offset = 0
    for band in bands.values():
        parts = [_word_cells(line, cuts) for line in band]
        amount_lines = [r[1:] for r in parts if any(r[1:])]
        if len(amount_lines) > 1:
            return None
        label = " ".join(r[0] for r in parts if r[0])
        if not label or not re.search(r"[A-Za-z]", label):
            return None
        amounts = amount_lines[0] if amount_lines else [""] * len(headings)
        if amount_lines and not all(amounts):
            return None  # A sparse vector cannot independently confirm every class position.
        if any(v and not SINGLE_NUMBER.fullmatch(v) and parse_numeric_token(v).status not in {"DASH", "NA", "NM"}
               for v in amounts):
            return None
        row = [label, *amounts]
        # Verify each complete labeled vector against the independent page-text extraction.
        printed = "".join("".join(row).split())
        pos = source_text.find(printed, offset)
        if pos < 0:
            return None
        offset = pos + len(printed)
        rows.append(row)
        kinds.append("data" if amount_lines else "section")
        sources.append([dict(text=w["text"], x0=w["x0"], x1=w["x1"], top=w["top"]) for line in band for w in line])
    if kinds.count("data") < 2 or kinds[1] != "data":
        return None
    previous = " ".join(w["text"] for w in lines[i-1]) if i else ""
    context = [previous] if previous and re.search(r"\b(?:ended|ending|as of)\b", previous, re.I) else []
    return dict(rows=rows, row_kinds=kinds, row_sources=sources, component_labels=headings,
                column_bounds=[list(p) for p in zip([rules[0].bbox[0], *cuts], [*cuts, rules[0].bbox[2]])],
                spans=[], period_sections=[], source_context=context)


def _equity_context(lines, originals, *, title="", header_lines=None):
    """Keep original captions and the printed lines between title and component headings."""
    captions = []
    if title and header_lines is not None:
        heading = " ".join(title.casefold().split())
        for end in range(1, len(header_lines) + 1):
            if any(" ".join(" ".join(header_lines[start:end]).casefold().split()) == heading
                   for start in range(max(0, end - 3), end)):
                for line in header_lines[end:]:
                    if _end_of_statement(line):
                        break
                    if line and not re.fullmatch(r"\d+", line):
                        captions.append(line)
                break
    # The selection engine can establish captions independently of the recovered grid.
    captions.extend(c for table in originals for c in table.get("source_context", []) if c)
    unit = detect_statement_unit_note([{"raw_text": line} for line in lines])["raw_unit_note"]
    if unit and not any(unit.casefold() in c.casefold() for c in captions):
        captions.append(unit)
    captions.extend(line for line in lines[:20] if re.fullmatch(r"\(?unaudited\)?", line, re.I))
    return list(dict.fromkeys(captions))


def _continued_headers(prior, ends, body):
    if not prior:
        return []
    matches = [next((i for i, edge in enumerate(ends) if abs(old - edge) <= 1), None)
               for old in prior["_edges"]]
    if None in matches or len(set(matches)) != len(matches):
        return []
    # Preserve a separately boxed source dash between components. An amount in
    # a new position requires a printed heading for that new component.
    new_edges = [edge for i, edge in enumerate(ends) if i not in matches]
    for _, _, amounts in body:
        if any(edge in amounts and parse_numeric_token(amounts[edge]).status != "DASH" for edge in new_edges):
            return []
    header = [""] * (len(ends) + 1)
    for old, new in enumerate(matches, 1):
        header[new + 1] = prior["_headers"][0][old]
    return [header]


def _ruled_equity_blocks(page, tables, previous):
    """Preserve wrapped labels and sparse figures in their printed rule cells."""
    words = _lines(page.extract_words(x_tolerance=1, y_tolerance=2))
    blocks = []
    for table in tables:
        if not hasattr(table, "extract"):
            continue
        physical = list(zip(table.rows, table.extract(x_tolerance=1, y_tolerance=2)))
        body = []
        for rule, cells in physical:
            label = " ".join((cells[0] or "").split())
            values = {}
            currency = ""
            for i, value in enumerate(cells[1:], 1):
                if not value:
                    continue
                if value.strip() in {"$", "£", "€", "¥"}:
                    if currency:
                        return []
                    currency = value.strip()
                    continue
                if not SINGLE_NUMBER.fullmatch(value.strip()) and parse_numeric_token(value).status not in {"DASH", "NA", "NM"}:
                    break
                end = round(rule.cells[i][2], 1)
                if end in values:
                    return []
                values[end] = f"{currency} {value}" if currency else value
                currency = ""
            else:
                if currency:
                    return []
                if label and (values or body):
                    body.append((rule, label, values))
                    continue
            if body and any(cells):
                return []  # An interior row could not be associated safely.
        if not body:
            continue
        if not any(re.match(r"^balance (?:at|as of)\b", label, re.I) for _, label, _ in body):
            return []
        ends = sorted({end for _, _, values in body for end in values})
        if len(ends) < 4 or len(body) < 3:
            return []
        label_edge = body[0][0].cells[0][2]
        boundaries = [label_edge, *ends[:-1]]
        first_top = body[0][0].bbox[1]
        for rule, label, values in body:
            inside = [w for line in words for w in line if
                      rule.bbox[1] <= (w["top"] + w["bottom"]) / 2 < rule.bbox[3]
                      and table.bbox[0] <= (w["x0"] + w["x1"]) / 2 <= table.bbox[2]]
            printed = _word_cells(inside, boundaries)
            expected = [label, *(values.get(e, "") for e in ends)]
            if any("".join(a.split()) != "".join(b.split()) for a, b in zip(printed, expected)):
                return []
        # A date or unit caption is not a component label. Collect the contiguous
        # printed header lines immediately preceding the body, including open borders.
        headers = []
        header_lines = []
        before = [line for line in words if line[0]["top"] < first_top and first_top-line[0]["top"] < 65]
        opening = []
        if before:
            row = _word_cells(before[-1], boundaries)
            if all(SINGLE_NUMBER.fullmatch(v) or parse_numeric_token(v).status == "DASH" for v in row[1:]):
                before.pop()
                if before and all(w["x1"] <= label_edge for w in before[-1]):
                    prefix = " ".join(w["text"] for w in before[-1])
                    if re.match(r"^balance (?:at|as of)\b", prefix, re.I):
                        row[0] = prefix + " " + row[0]
                        before.pop()
                if not re.match(r"^balance (?:at|as of)\b", row[0], re.I):
                    return []
                opening.append(row)
        for line in reversed(before):
            raw = " ".join(w["text"] for w in line)
            if (not any(w["x0"] >= label_edge for w in line) or not re.search(r"[a-z]", raw, re.I)
                    or detect_statement_unit_note([{"raw_text": raw}])["raw_unit_note"]
                    or any(parse_numeric_token(w["text"]).status == "NUMERIC" and w["x0"] >= label_edge
                           and not re.fullmatch(r"\(\d\)", w["text"]) for w in line)):
                break
            headers.insert(0, _word_cells(line, boundaries))
            header_lines.insert(0, line)
        if headers and not re.search(r"\b(?:shares|capital|earnings|par|equity)\b",
                                     " ".join(cell for row in headers for cell in row), re.I):
            return []
        if not headers:
            headers = _continued_headers(blocks[-1] if blocks else previous, ends, body)
            if not headers:
                return []
        else:
            major = [(left, 0, right, 1) for left, right in zip([table.bbox[0], *boundaries], [label_edge, *ends])]
            try:
                leaf, parents, _ = _component_headers(header_lines, major, wrapped_parents=True)
            except EquityLayoutError:
                return []
            if headers[-1][0]:
                leaf[0] = headers[-1][0]
            for left, right, title in parents:
                for c in range(left, right+1):
                    leaf[c] = f"{title} {leaf[c]}"
            headers = [leaf]
        rows = [*headers, *opening, *([label, *(values.get(e, "") for e in ends)] for _, label, values in body)]
        blocks.append(dict(rows=rows, spans=[], flavor="equity_ruled", _edges=ends, _headers=headers,
                           _top=header_lines[0][0]["top"] if header_lines else first_top, _bottom=body[-1][0].bbox[3]))
    if blocks:
        blocks[0]["_header_context"] = [" ".join(w["text"] for w in line) for line in words
                                        if line[0]["top"] < blocks[0]["_top"] - 1]
        # A ruled box can start below an opening balance or end before the
        # closing balance. Only replace grids covering every source amount line.
        for line in words:
            raw = " ".join(w["text"] for w in line)
            if _end_of_statement(raw) or (line[0]["top"] >= blocks[-1]["_bottom"]
                                          and re.match(r"^\(\d+\)\s+[A-Za-z]", raw)):
                break
            if any(b["_top"]-1 <= line[0]["top"] <= b["_bottom"] for b in blocks):
                continue
            if sum(parse_numeric_token(w["text"]).status == "NUMERIC" for w in line) >= 2 and not PERIOD_CAPTION.fullmatch(raw):
                return []
    return blocks


def recover_pdf_equity_tables(pdf_path, tables, statements, page_plan):
    kinds = {"PartnersCapital", "StockholdersEquityStatement"}
    eligible = [p for p in page_plan.pages if p.page in page_plan.selected_pages and p.statement_type in kinds]
    ambiguous = [p for p in eligible if set(p.statement_types or (p.statement_type,)) != {p.statement_type}]
    failed = {p.statement_type for p in ambiguous}
    issues = [{"Check": "Equity component layout", "Scope": f"Page {p.page}", "Status": "WARN",
               "Detail": "Equity page ownership is ambiguous. Original grids retained; source review is required."}
              for p in ambiguous]
    pages = [p for p in eligible if p.statement_type not in failed]
    if not pages:
        return tables, issues
    replacements = {}
    ruled = {}
    previous = None
    title_context = []
    prior_page = None
    with pdfplumber.open(pdf_path) as pdf:
        for page in pages:
            originals = [t for t in tables if t["source_page"] == page.page and t["statement_type"] == page.statement_type]
            source = pdf.pages[page.page-1]
            lines = (source.extract_text() or "").splitlines()
            if not prior_page or (page.page, page.statement_type) != (prior_page.page + 1, prior_page.statement_type):
                title_context = []
            if page.role == "title":
                title_context = _equity_context(lines, originals, title=page.source_title, header_lines=lines)
            elif page.statement_types and prior_page and page.source_title != prior_page.source_title:
                title_context = []
            prior_page = page
            found = source.find_tables()
            try:
                try:
                    grid = equity_component_grid(source, found)
                except EquityLayoutError:
                    grid = _share_class_grid(source, found)
                    if grid is None:
                        raise
                # Raw engine spacer cells do not identify logical blanks. Source
                # geometry above fixes each blank's column and validates every
                # nonblank value against independent text in row order.
                actual = Counter(_key(v for v in row[1:] if v) for row, kind in zip(grid["rows"], grid["row_kinds"]) if kind == "data")
                for table in originals:
                    required = Counter()
                    for row in table["rows"]:
                        if not row[0].strip():
                            continue  # Unlabelled year/header rows are not amounts.
                        values = [v for v in row[1:] if v.strip() and v.strip() not in {"$", "€", "£", "¥"}]
                        if values and all(parse_numeric_token(v).status in {"NUMERIC", "DASH", "NA", "NM"} for v in values):
                            required[_key(values)] += 1
                    if required - actual:
                        raise EquityLayoutError("Recovered equity does not preserve all selected table amount vectors.")
                grid.update(table_id=f"P{page.page:04d}_EQUITY_GEOMETRY", source_page=page.page, source_order=0,
                            statement_type=page.statement_type, source_title=page.source_title, flavor="equity_geometry",
                            source_context=list(dict.fromkeys(title_context + _equity_context(lines, originals)
                                                              + grid.get("source_context", []))),
                            source_table_ids=[t["table_id"] for t in originals])
                grid["company_name"] = infer_company_name([{"raw_text": line} for line in lines])
                replacements[page.page] = grid
            except EquityLayoutError as exc:
                failed.add(page.statement_type)
                prior = previous[2] if previous and previous[:2] == (page.page-1, page.statement_type) else None
                grids = _ruled_equity_blocks(source, found, prior)
                if grids:
                    previous = page.page, page.statement_type, grids[-1]
                    source_amounts = Counter(parse_numeric_token(v).value for g in grids for row in g["rows"]
                                            for v in row[1:] if parse_numeric_token(v).status == "NUMERIC")
                    existing = Counter(parse_numeric_token(v).value for t in originals for row in t["rows"]
                                       for v in row[1:] if parse_numeric_token(v).status == "NUMERIC")
                    old_has_headers = any(re.search(r"\b(?:shares|capital|earnings|par|equity)\b", cell, re.I)
                                          for t in originals for row in t["rows"][:4] for cell in row[1:])
                    if not (existing - source_amounts) and (source_amounts - existing or not old_has_headers):
                        context = _equity_context(lines, originals, title=page.source_title,
                                                  header_lines=grids[0]["_header_context"])
                        for i,g in enumerate(grids):
                            g.update(table_id=f"P{page.page:04d}_EQUITY_RULED_{i+1:02d}", source_page=page.page,
                                     source_order=i, statement_type=page.statement_type, source_title=page.source_title,
                                     source_table_ids=[t["table_id"] for t in originals],
                                     source_context=list(dict.fromkeys(title_context + context)) if i == 0 else [])
                        ruled[page.page] = grids
                        issues.append({"Check": "Equity component layout", "Scope": f"Page {page.page}", "Status": "INFO",
                                       "Detail": "Recovered printed equity rows and numeric component cells from the source table rules."})
                        continue
                issues.append({"Check": "Equity component layout", "Scope": f"Page {page.page}", "Status": "WARN",
                               "Detail": f"{exc} Original equity grids retained; source review is required."})
    replacements = {p: t for p, t in replacements.items() if t["statement_type"] not in failed}
    result = [t for t in tables if not (t["source_page"] in replacements and t["statement_type"] in kinds)]
    result.extend(replacements.values())
    if ruled:
        result = [t for t in result if t["source_page"] not in ruled or t["statement_type"] not in kinds]
        for grids in ruled.values():
            result.extend({k:v for k,v in g.items() if not k.startswith("_")} for g in grids)
    result.sort(key=lambda t: (t.get("source_page") or 0, t.get("source_order") or 0))
    for kind in {t["statement_type"] for t in replacements.values()}:
        if kind not in statements:
            source = next(t for t in replacements.values() if t["statement_type"] == kind)
            statements[kind] = pd.DataFrame()
            statements[kind].attrs.update(company_name=source["company_name"], statement_title=source["source_title"],
                                          statement_type=kind, period_labels=[])
        statements[kind].attrs["source_tables"] = [t for t in result if t["statement_type"] == kind]
    for page, table in replacements.items():
        issues.append({"Check": "Equity component layout", "Scope": f"Page {page}", "Status": "INFO",
                       "Detail": f"Recovered {len(table['component_labels'])} source component headings and "
                       f"{table['row_kinds'].count('data')} rows with stable PDF column assignments. Raw tables retained."})
    for grids in ruled.values():
        kind = grids[0]["statement_type"]
        if kind in statements:
            statements[kind].attrs["source_tables"] = [t for t in result if t["statement_type"] == kind]
    return result, issues
