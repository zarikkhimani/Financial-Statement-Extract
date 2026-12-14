"""Cash-flow display blocks with local period headings and source-line provenance.

PDF table boxes can omit supplemental rows above a reconciliation. Read complete
text rows on unambiguous cash-flow pages, while checking retained table amounts.
This does not change the analytical concept mapping or any raw extraction grid.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

import pdfplumber

from financial_statement_extract.normalization import normalize_financial_text, parse_numeric_token
from financial_statement_extract.detection import is_section_boundary
from financial_statement_extract.statements import VALUE_TOKEN, _is_structural_header, _match_desc_first
from financial_statement_extract.structure import DATE_RE, detect_period_labels, detect_statement_unit_note


class CashFlowLayoutError(ValueError):
    pass


def _headers(rows):
    """Explicit period cues or standalone date lines establish value columns."""
    headers = []
    for i, row in enumerate(rows):
        text = row.get("raw_text", "").strip()
        dates = DATE_RE.findall(text)
        inline = re.fullmatch(
            r"(?:For\s+)?(?:the\s+)?years? ended\s+[A-Za-z]+\s+\d{1,2},?\s+"
            r"((?:19|20)\d{2}(?:\s+(?:19|20)\d{2}){1,5})", text, re.I)
        if inline:
            labels = inline.group(1).split()
            headers.append((i, i, labels, text[:inline.start(1)].strip()))
        elif dates and not DATE_RE.sub("", text).strip(" ,"):
            start = i - 1 if i and rows[i-1]["raw_text"].strip().lower() == "as of" else i
            headers.append((start, i, dates, "As of"))
        elif re.fullmatch(r"(?:19|20)\d{2}(?:\s+(?:19|20)\d{2}){1,5}", text):
            start = i
            if i and re.search(r"\b(?:months?|years?|quarters?|periods?) ended\b", rows[i-1]["raw_text"], re.I):
                start = i - 1
            elif headers or i > 12:
                # A values-only row can happen to contain year-sized amounts.
                # Inside a table, require a fresh period cue before treating it
                # as another header rather than part of a wrapped data row.
                continue
            labels = detect_period_labels(rows[start:i+1])
            headers.append((start, i, labels, ""))
    return headers


ACTIVITY_HEADING = re.compile(r"^(?:cash flows? from )?(operating|investing|financing) activities:?$", re.I)
SINGLE_DURATION = re.compile(
    rf"^(?:for (?:the )?)?(?:(?:[a-z]+|\d+) )?(?:months?|quarters?|years?|periods?) ended {DATE_RE.pattern}$", re.I
)


def _single_amount_layout(source, page_number, path):
    """Confirm a shared amount column below distinct activity headings on the physical PDF."""
    sections = [(i, match.group(1).casefold()) for i, row in enumerate(source)
                if (match := ACTIVITY_HEADING.fullmatch(row["raw_text"].strip()))]
    if len({kind for _, kind in sections}) < 2 or not path or not Path(path).is_file():
        return None
    start = sections[0][0]
    prefix = [r["raw_text"].strip() for r in source[:start]]
    period, header_start = "", start
    for i in range(max(0, start - 3), start):
        caption = " ".join(prefix[i:])
        if SINGLE_DURATION.fullmatch(caption):
            period, header_start = caption, i
            break
    # An incomplete or multi-column period cue must not be relabeled as an
    # undated single reporting period. Do not treat numbers in prose as dates.
    if any(re.search(r"\b(?:months?|quarters?|years?|periods?) ended\b|^(?:19|20)\d{2}\b",
                     line, re.I) or DATE_RE.search(line) for line in prefix[:header_start]):
        return None
    body = source[start:]
    if any(_match_desc_first(row["raw_text"], 2) for row in body):
        return None
    with pdfplumber.open(path) as pdf:
        lines = pdf.pages[page_number-1].extract_text_lines()
    verified = []
    ends, font_sizes = [], []
    for record in body:
        n = record["line_no"]
        if not n or n > len(lines):
            return None
        line = lines[n-1]
        text = record["raw_text"].strip()
        if "".join(line["text"].split()) != "".join(text.split()):
            return None
        match = _match_desc_first(text, 1)
        if not match:
            # A detached amount can be a footer, another column, or an unlabeled
            # row. Its relationship to the printed body cannot be recovered here.
            if re.fullmatch(VALUE_TOKEN, text, re.I):
                return None
            continue
        label, values = match
        chars = [char for char in line["chars"] if char["text"].strip()]
        label_text = "".join(label.split())
        boundary = len(label_text)
        # Require separately positioned label and value cells, including
        # accounting-style currencies and parentheses split across PDF glyphs.
        if (not 0 < boundary < len(chars)
                or "".join(c["text"] for c in chars[:boundary]) != label_text
                or "".join(c["text"] for c in chars[boundary:]) != "".join(values[0].split())
                or chars[boundary]["x0"] - chars[boundary-1]["x1"] < chars[-1]["size"]):
            return None
        ends.append(chars[-1]["x1"])
        font_sizes.append(chars[-1]["size"])
        verified.append((n, _amounts(values)))
    if len(verified) < 3 or max(ends) - min(ends) > min(font_sizes):
        return None
    return (header_start, start - 1, [period or "Period not stated"], ""), verified


def _page_blocks(source, page, title, *, source_path=None):
    stop = next((i for i, row in enumerate(source) if is_section_boundary(row.get("raw_text", ""))
                 or re.match(r"^see (?:accompanying )?notes", row.get("raw_text", ""), re.I)), len(source))
    source = source[:stop]
    headers = _headers(source)
    single_values = None
    if not headers:
        single = _single_amount_layout(source, page, source_path)
        if single:
            header, single_values = single
            headers = [header]
    if not headers:
        raise CashFlowLayoutError("No explicit cash-flow period headings were found.")
    if any(_match_desc_first(row.get("raw_text", ""), len(headers[0][2])) for row in source[:headers[0][0]]):
        raise CashFlowLayoutError("Cash-flow amounts precede the first usable period heading.")
    blocks = []
    for block_index, (start, end, periods, context) in enumerate(headers):
        if not periods or len(periods) != len(set(periods)):
            raise CashFlowLayoutError("Cash-flow period headings are ambiguous.")
        n = len(periods)
        rows, kinds, provenance = [], [], []
        pending, pending_sources = [], []

        def append(label, values, kind, sources):
            rows.append([label, *values])
            kinds.append(kind)
            provenance.append([{"source_page": page, "line_no": row.get("line_no")} for row in sources])

        def flush():
            if pending:
                # An unparsed numeric line must not quietly become a prose note.
                if any(re.search(rf"\s{VALUE_TOKEN}\s*$", text, re.I) for text in pending):
                    raise CashFlowLayoutError("A cash-flow line has unresolved trailing values.")
                append(" ".join(pending), [""] * n, "note", pending_sources[:])
                pending.clear()
                pending_sources.clear()

        stop = headers[block_index+1][0] if block_index+1 < len(headers) else len(source)
        for record in source[end+1:stop]:
            text = record.get("raw_text", "").strip()
            if not text or re.fullmatch(r"\d{1,4}", text):
                continue
            if re.match(r"^(?:see (?:accompanying )?notes|notes to (?:the )?(?:consolidated )?financial statements)", text, re.I):
                break
            if re.match(r"^\(\d+\)\s+[A-Za-z]", text):
                flush()
                append(text, [""] * n, "note", [record])
                continue
            combined = " ".join([*pending, text])
            if _is_structural_header(combined):
                append(combined, [""] * n, "section", [*pending_sources, record])
                pending.clear()
                pending_sources.clear()
                continue
            if _is_structural_header(text):
                flush()
                append(text, [""] * n, "section", [record])
                continue
            match = _match_desc_first(text, n)
            if match is None and pending:
                match = _match_desc_first(combined, n)
                already_joined = True
            else:
                already_joined = False
            if match is not None:
                label, values = match
                if not already_joined:
                    label = " ".join([*pending, label])
                if re.search(r"\s[+-]?\d[\d,]*(?:\.\d+)?$", label):
                    raise CashFlowLayoutError("More cash-flow values than period headings were found.")
                append(label, values, "data", [*pending_sources, record])
                pending.clear()
                pending_sources.clear()
            else:
                pending.append(text)
                pending_sources.append(record)
        flush()
        if "data" not in kinds:
            continue
        blocks.append(dict(table_id=f"P{page:04d}_CASH_FLOW_TEXT_{block_index+1:02d}",
                           source_page=page, source_order=start, statement_type="CashFlowStatement",
                           source_title=title, flavor="cash_flow_text", rows=rows, spans=[],
                           period_labels=periods, source_context=[context] if context else [],
                           row_kinds=kinds, row_sources=provenance,
                           header_sources=[{"source_page": page, "line_no": r.get("line_no")}
                                           for r in source[start:end+1]]))
    if not blocks:
        raise CashFlowLayoutError("No cash-flow data rows were recovered under source headings.")
    if single_values is not None:
        recovered = [(sources[-1]["line_no"], _amounts(row[1:])) for table in blocks
                     for row, kind, sources in zip(table["rows"], table["row_kinds"], table["row_sources"])
                     if kind == "data"]
        if recovered != single_values:
            raise CashFlowLayoutError("Recovered single-column rows disagree with the ordered PDF amounts.")
    return blocks


def _amounts(values):
    # A rejected source literal must survive comparison with the recovered row.
    return tuple(token.normalized_text if token.unsupported_separators else token.value
                 for token in map(parse_numeric_token, values))


def recover_cash_flow_tables(tables, text_rows, page_plan):
    """Return reviewed display grids, retaining original grids when recovery is uncertain."""
    if page_plan is None:
        return tables, []
    result, issues = list(tables), []
    for page in page_plan.pages:
        if page.page not in page_plan.selected_pages or page.statement_type != "CashFlowStatement":
            continue
        if set(page.statement_types or (page.statement_type,)) != {"CashFlowStatement"}:
            continue
        source = [row for row in text_rows if row.get("source_page") == page.page]
        originals = [table for table in result if table.get("source_page") == page.page
                     and table.get("statement_type") == "CashFlowStatement"]
        try:
            recovered = _page_blocks(source, page.page, page.source_title, source_path=page_plan.source_path)
            available = Counter(_amounts(row[1:]) for table in recovered
                                for row, kind in zip(table["rows"], table["row_kinds"]) if kind == "data")
            # Overlapping candidates are alternative observations, not extra source
            # occurrences. Verify each candidate independently, retaining duplicates
            # within a candidate and within the complete source transcription.
            for table in originals:
                required = Counter()
                for row in table["rows"]:
                    if not row[0]:
                        continue
                    if _headers([{"raw_text": " ".join(row)}]):
                        continue  # Source period labels, not financial amounts.
                    values = [v for v in row[1:] if v.strip() and v.strip() not in {"$", "€", "£", "¥"}]
                    if values and all(t.is_numeric_candidate or t.status in {"DASH", "NA", "NM"}
                                      for t in map(parse_numeric_token, values)):
                        # A lattice column may contain the label plus the first
                        # amount. Recover that complete vector before comparing;
                        # otherwise the remaining columns look like lost values.
                        widths = {len(t["period_labels"]) for t in recovered}
                        if len(widths) == 1 and len(values) < next(iter(widths)):
                            matched = _match_desc_first(normalize_financial_text(" ".join(row)), next(iter(widths)))
                            if matched:
                                values = matched[1]
                        required[_amounts(values)] += 1
                if required - available:
                    raise CashFlowLayoutError("Recovered cash-flow rows do not preserve every selected table amount.")
        except CashFlowLayoutError as exc:
            issues.append({"Check": "Cash flow layout", "Scope": f"Page {page.page}", "Status": "WARN",
                           "Detail": f"{exc} Original source grids retained; cash-flow completeness requires review."})
            continue
        unit = detect_statement_unit_note(source).get("raw_unit_note")
        for table in recovered:
            table["source_context"] = ([unit] if unit else []) + table["source_context"]
            table["source_table_ids"] = [t["table_id"] for t in originals]
        result = [table for table in result if table not in originals] + recovered
        has_period = all(t["period_labels"] != ["Period not stated"] for t in recovered)
        context = ("with section-specific source periods" if has_period
                   else "in one verified source column with no printed period")
        issues.append({"Check": "Cash flow layout", "Scope": f"Page {page.page}", "Status": "INFO",
                       "Detail": f"Recovered {sum(k == 'data' for t in recovered for k in t['row_kinds'])} "
                       f"cash-flow rows {context}. Raw table candidates remain unchanged."})
    if any(issue["Status"] == "WARN" for issue in issues):
        return tables, [issue for issue in issues if issue["Status"] == "WARN"]
    cash = [table for table in result if table.get("statement_type") == "CashFlowStatement"]
    if any(table.get("flavor") != "cash_flow_text" for table in cash):
        if any(table.get("flavor") == "cash_flow_text" for table in cash):
            return tables, [{"Check": "Cash flow layout", "Scope": "CashFlowStatement", "Status": "WARN",
                             "Detail": "Some cash-flow pages have ambiguous statement ownership. "
                             "Original grids retained for the entire statement; review is required."}]
    return sorted(result, key=lambda t: (t.get("source_page") or 0, t.get("source_order") or 0)), issues
