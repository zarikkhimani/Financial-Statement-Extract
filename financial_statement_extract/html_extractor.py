from __future__ import annotations

import re
import warnings
from pathlib import Path

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning

from financial_statement_extract.config import STATEMENT_TITLES
from financial_statement_extract.fund_balances import is_fund_line_item
from financial_statement_extract.html_periods import period_layouts, physical_rows
from financial_statement_extract.normalization import normalize_financial_text, parse_numeric_token
from financial_statement_extract.structure import detect_statement_heading_type


HTML_SUFFIXES = {".html", ".htm", ".xhtml"}
_FINANCIAL_NUMBER_RE = re.compile(
    r"\(?\s*\$?\s*-?\d[\d,]*(?:\.\d+)?%?\s*\)?|(?<!\w)[\u2013\u2014\u2212-](?!\w)"
)


def _is_hidden(tag: Tag) -> bool:
    for current in (tag, *tag.parents):
        if not isinstance(current, Tag):
            continue
        name = str(current.name or "").lower()
        attrs = current.attrs or {}
        style = re.sub(r"\s+", "", str(attrs.get("style") or "").lower())
        classes = {str(item).lower() for item in attrs.get("class", [])}
        if (
            name in {"ix:hidden", "xbrli:context", "xbrli:unit"}
            or "hidden" in attrs
            or str(attrs.get("aria-hidden") or "").lower() == "true"
            or "display:none" in style
            or "visibility:hidden" in style
            or classes.intersection({"hidden", "hide", "d-none"})
        ):
            return True
    return False


def _find_ix_fact(soup: BeautifulSoup, suffix: str) -> str:
    matches: list[Tag] = []
    suffix_lower = suffix.lower()
    for tag in soup.find_all(True):
        fact_name = str(tag.attrs.get("name") or "").lower()
        if fact_name.endswith(suffix_lower):
            matches.append(tag)
    for tag in sorted(matches, key=_is_hidden):
        text = normalize_financial_text(tag.get_text(" ", strip=True) or tag.attrs.get("content"))
        if text:
            return text
    return ""


def _document_metadata(soup: BeautifulSoup) -> dict:
    client_name = _find_ix_fact(soup, "entityregistrantname")
    document_type = _find_ix_fact(soup, "documenttype")
    year = _find_ix_fact(soup, "documentfiscalyearfocus")
    period_focus = _find_ix_fact(soup, "documentfiscalperiodfocus").upper()
    if not year:
        period_end = _find_ix_fact(soup, "documentperiodenddate")
        match = re.search(r"(?<!\d)((?:19|20|21)\d{2})(?!\d)", period_end)
        year = match.group(1) if match else ""
    period = {"FY": "Annual", "Q1": "Q1", "Q2": "Q2", "Q3": "Q3", "Q4": "Q4"}.get(period_focus, "")
    return {
        key: value
        for key, value in {
            "client_name": client_name,
            "document_type": document_type,
            "year": year,
            "period": period,
        }.items()
        if value
    }


def _clean_dom(soup: BeautifulSoup) -> None:
    for tag in list(soup.find_all(["script", "style", "noscript", "template", "svg"])):
        tag.decompose()
    for tag in list(soup.find_all(True)):
        if tag.parent is not None and _is_hidden(tag):
            tag.decompose()


def _table_grid(table: Tag) -> tuple[list[str], list[list[str]], dict]:
    lines: list[str] = []
    cell_rows: list[list[str]] = []
    occupied = set()
    spans = {}
    for row in table.find_all("tr"):
        if row.find_parent("table") is not table:
            continue
        cells = row.find_all(["th", "td"], recursive=False)
        r = len(cell_rows)
        values = []
        c = 0
        for cell in cells:
            while (r, c) in occupied:
                values.append("")
                c += 1
            try:
                rs = max(1, min(10000, int(cell.get("rowspan", 1))))
                cs = max(1, min(1000, int(cell.get("colspan", 1))))
            except (TypeError, ValueError) as exc:
                raise ValueError("Invalid HTML table span") from exc
            values.extend([normalize_financial_text(cell.get_text(" ", strip=True))] + [""] * (cs - 1))
            spans[(r, c)] = (rs, cs)
            occupied.update((rr, cc) for rr in range(r, r + rs) for cc in range(c, c + cs))
            c += cs
        cell_rows.append(values)
        line = normalize_financial_text(" ".join(value for value in values if value))
        line = re.sub(r"(?<=\d)\s+%", "%", line)
        line = re.sub(r"(?<=\d)\s+[xX]\b", "x", line)
        lines.append(line)
    width = max((len(row) for row in cell_rows), default=0)
    for row in cell_rows:
        row.extend([""] * (width - len(row)))
    return lines, cell_rows, spans


def _table_rows(table: Tag) -> tuple[list[str], list[list[str]]]:
    lines, rows, _ = _table_grid(table)
    return lines, rows


def _source_heading(element: Tag, spaced_text: str) -> tuple[str, str]:
    from financial_statement_extract.detection import is_section_boundary
    # An inline filing anchor can split one printed word across two spans.
    for text in dict.fromkeys((spaced_text, normalize_financial_text(element.get_text()))):
        if is_section_boundary(text):
            return "__supporting__", text
        kind = detect_statement_heading_type(text)
        if kind:
            return kind, text
    return "", ""


def _table_context(table: Tag) -> list[str]:
    """Preserve period/unit captions outside the grid, up to its source heading."""
    context = []
    for element in table.find_all_previous(["table", "p", "div", "h1", "h2", "h3"], limit=30):
        if element.name == "table":
            break
        if element.find("table") is not None:
            continue
        text = normalize_financial_text(element.get_text(" ", strip=True))
        if not text or len(text) > 220:
            continue
        if _source_heading(element, text)[0]:
            break
        if re.search(r"unaudited|in (?:thousands|millions|billions)|except.*share|(?:19|20)\d{2}", text, re.I):
            if text not in context:
                context.append(text)
    return list(reversed(context))


def _financial_line_count(lines: list[str]) -> int:
    return sum(
        1
        for line in lines
        if re.search(r"[A-Za-z]", line) and len(_FINANCIAL_NUMBER_RE.findall(line)) >= 2
    )


def _is_schedule_statement_grid(lines: list[str]) -> bool:
    header = next((line.lower() for line in lines if line), "")
    if "valuation techniques" in header or "unobservable inputs" in header:
        return False
    has_value_column = "fair value" in header or ("cost" in header and "value" in header)
    has_investment_column = any(
        token in header
        for token in ("investment", "portfolio", "security", "cash equivalents")
    )
    has_schedule_metric = any(
        token in header
        for token in ("percentage of net assets", "% of net assets", "cost")
    )
    return has_value_column and has_investment_column and has_schedule_metric


def _table_caption(table: Tag) -> str:
    caption = table.find("caption", recursive=False)
    previous = table.find_previous_sibling()
    if caption or (previous and previous.name in {"h1", "h2", "h3", "h4", "h5", "h6"}):
        return normalize_financial_text((caption or previous).get_text(" ", strip=True))
    return ""


def _nearby_statement_heading(table: Tag) -> tuple[str, str]:
    for element in table.find_all_previous(["h1", "h2", "h3", "h4", "h5", "h6", "p", "div"], limit=30):
        if element.find("table") is not None:
            continue
        text = normalize_financial_text(element.get_text(" ", strip=True))
        if not text or len(text) > 220:
            continue
        statement_type, title = _source_heading(element, text)
        if statement_type:
            return statement_type, title
    return "", ""


def _detect_statement_table(table: Tag, lines: list[str], cell_rows: list[list[str]], spans: dict,
                            context: tuple[str, str] | None = None) -> tuple[str, str, int]:
    from financial_statement_extract.detection import infer_statement_type, is_section_boundary
    data_lines = _financial_line_count(lines)
    nearby_type, nearby_heading = context if context is not None else _nearby_statement_heading(table)
    if nearby_type == "__supporting__" or any(is_section_boundary(line, html_cells=row)
                                              for line, row in zip(lines[:3], cell_rows)):
        return "", "", data_lines
    # Links in a filing index point to page numbers, which also look like single-period amounts.
    if any(line.casefold() in {"page", "page number"} for line in lines[:4]) and table.find("a", href=True):
        return "", "", data_lines
    inferred = None
    if data_lines < 2:
        inferred = infer_statement_type(lines)
    if inferred:
        # A single-period table can have exactly one figure per row.
        labeled_rows = sum(1 for row in cell_rows if row and re.search(r"[A-Za-z]", row[0])
                           and any(parse_numeric_token(cell).is_numeric_candidate for cell in row[1:] if cell))
        data_lines = max(data_lines, labeled_rows)
    if not data_lines and nearby_type in {"IncomeStatement", "BalanceSheet", "CashFlowStatement", "PartnersCapital"}:
        # A statement can have just one printed amount across several reporting years.
        source_rows = physical_rows(cell_rows, spans)
        layouts = period_layouts(table, source_rows, [], nearby_type)
        for i, columns in enumerate(layouts):
            if i <= columns.header_row or not columns.is_data_row(source_rows[i]):
                continue
            label = cell_rows[i][columns.label]
            if columns.header_row >= 0 or (nearby_type == "PartnersCapital" and is_fund_line_item(label)):
                data_lines += 1
    if data_lines < (1 if nearby_type else 2):
        return "", "", data_lines
    for line in lines[:25]:
        statement_type = detect_statement_heading_type(line)
        if statement_type and len(line) <= 220:
            return statement_type, line, data_lines
    low = " ".join(lines).lower()
    if "total assets" in low and "total liabilities" in low:
        return "BalanceSheet", "Consolidated Statements of Assets and Liabilities", data_lines
    if (
        "operating activities" in low
        and "financing activities" in low
        and ("net cash used" in low or "net cash provided" in low)
    ):
        return "CashFlowStatement", "Consolidated Statements of Cash Flows", data_lines
    if (
        "net assets at" in low
        and "capital unit transactions" in low
        and ("contributions for units issued" in low or "net assets resulting from operations" in low)
    ):
        return "PartnersCapital", "Statements of Changes in Net Assets", data_lines
    if (
        "investment income" in low
        and "expenses" in low
        and ("net investment income" in low or "net investment loss" in low)
    ):
        return "IncomeStatement", "Consolidated Statement of Operations", data_lines
    if ("revenue" in low or "net sales" in low) and ("net income" in low or "net earnings" in low):
        return "IncomeStatement", STATEMENT_TITLES["IncomeStatement"][0], data_lines
    if "partners' capital" in low and ("contributions" in low or "distributions" in low):
        return "PartnersCapital", STATEMENT_TITLES["PartnersCapital"][0], data_lines
    if _is_schedule_statement_grid(lines):
        return "ScheduleOfInvestments", "Schedule of Investments", data_lines
    if inferred is None:
        inferred = infer_statement_type(lines)
    if inferred == "FinancialStatement" and nearby_type:
        caption = _table_caption(table)
        if not caption or detect_statement_heading_type(caption):
            return nearby_type, nearby_heading, data_lines
    if inferred:
        return inferred, "", data_lines
    if nearby_type:
        return nearby_type, nearby_heading, data_lines
    return "", "", data_lines


def _select_statement_candidates(candidates: list[dict]) -> list[dict]:
    selected: list[dict] = []
    statement_types = {candidate["statement_type"] for candidate in candidates}
    for statement_type in statement_types:
        matching = sorted(
            (candidate for candidate in candidates if candidate["statement_type"] == statement_type),
            key=lambda item: item["table_index"],
        )
        if statement_type == "FinancialStatement":
            # These tables may describe different statements. Keep each evidenced source grid.
            selected.extend(matching)
            continue
        groups: list[list[dict]] = []
        for candidate in matching:
            if not groups or candidate["table_index"] != groups[-1][-1]["table_index"] + 1:
                groups.append([candidate])
            else:
                groups[-1].append(candidate)
        selected.extend(max(groups, key=lambda group: sum(item["data_lines"] for item in group)))
    return sorted(selected, key=lambda item: item["table_index"])


def _cell_records(table_index: int, cell_rows: list[list[str]]) -> tuple[list[dict], list[dict]]:
    raw_cells: list[dict] = []
    normalized_cells: list[dict] = []
    table_id = f"HTML_{table_index:04d}"
    for row_index, row in enumerate(cell_rows):
        for column_index, raw in enumerate(row):
            token = parse_numeric_token(raw, allow_digit_spaces=False)
            raw_cells.append({
                "source_page": None,
                "table_id": table_id,
                "flavor": "html",
                "selected": True,
                "table_score": None,
                "accuracy": None,
                "whitespace": None,
                "order": table_index,
                "row_index": row_index,
                "column_index": column_index,
                "raw_text": raw,
            })
            normalized_cells.append({
                "source_page": None,
                "table_id": table_id,
                "flavor": "html",
                "row_index": row_index,
                "column_index": column_index,
                "raw_text": raw,
                "normalized_text": normalize_financial_text(raw),
                "parsed_value": token.value,
                "parse_status": token.status,
                "currency": token.currency,
                "is_percent": token.is_percent,
                "is_ratio": token.is_ratio,
                "precision": token.precision,
            })
    return raw_cells, normalized_cells


def extract_html_filing(path: str | Path) -> tuple[list[dict], list[dict], list[dict], list[dict], dict]:
    source = Path(path)
    if source.suffix.lower() not in HTML_SUFFIXES:
        raise ValueError(f"Unsupported HTML extension: {source.suffix or '(none)'}")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(source.read_bytes(), "lxml")
    detected_metadata = _document_metadata(soup)
    _clean_dom(soup)

    candidates: list[dict] = []
    leaf_tables = [table for table in soup.find_all("table") if table.find("table") is None]
    context = ("", "")
    for table_index, table in enumerate(leaf_tables, start=1):
        lines, cell_rows, spans = _table_grid(table)
        nearby = _nearby_statement_heading(table)
        if nearby[0]:
            context = nearby
        statement_type, heading, data_lines = _detect_statement_table(table, lines, cell_rows, spans, context)
        if statement_type:
            candidates.append({
                "table_index": table_index,
                "statement_type": statement_type,
                "heading": heading,
                "data_lines": data_lines,
                "lines": lines,
                "cell_rows": cell_rows,
                "spans": spans,
            })

    selected = _select_statement_candidates(candidates)

    raw_text_rows: list[dict] = []
    raw_cells: list[dict] = []
    normalized_cells: list[dict] = []
    alignment_warnings: list[dict] = []
    line_number = 1

    def append_line(text: str, row_type_hint: str = "", **hints) -> None:
        nonlocal line_number
        normalized = normalize_financial_text(text)
        if not normalized:
            return
        record = {
            "source_page": None,
            "line_no": line_number,
            "raw_text": text,
            "normalized_text": normalized,
            "machine_readable": True,
            "page_status": "HTML_EXTRACTED",
        }
        record.update(hints)
        if row_type_hint:
            record["row_type_hint"] = row_type_hint
        raw_text_rows.append(record)
        line_number += 1

    if detected_metadata.get("client_name"):
        append_line(detected_metadata["client_name"])
    previous_table = previous_kind = previous_columns = None
    for candidate in selected:
        source_title = next((
            line for line in candidate["lines"][:25]
            if detect_statement_heading_type(line) == candidate["statement_type"]
        ), "")
        table = leaf_tables[candidate["table_index"] - 1]
        if not source_title:
            source_title = _table_caption(table)
        if not source_title:
            nearby_type, nearby_title = _nearby_statement_heading(table)
            if nearby_type == candidate["statement_type"]:
                source_title = nearby_title
        table_hints = {"statement_type_hint": candidate["statement_type"], "source_title": source_title,
                       "source_table_id": f"HTML_{candidate['table_index']:04d}"}
        source_context = _table_context(table)
        layouts = []
        kind = candidate["statement_type"]
        if kind not in {"StockholdersEquityStatement", "ScheduleOfInvestments"}:
            source_rows = physical_rows(candidate["cell_rows"], candidate["spans"])
            sibling = next((node for node in table.previous_siblings if isinstance(node, Tag) or str(node).strip()), None)
            prior = previous_columns if sibling is previous_table and kind == previous_kind else None
            layouts = period_layouts(table, source_rows, source_context, kind, prior)
        previous_table, previous_kind = table, kind
        previous_columns = layouts[-1] if layouts else None
        if layouts:
            table_hints["source_period_labels"] = list(dict.fromkeys(p for layout in layouts for p in layout.periods))
        if source_title and source_title not in candidate["lines"]:
            append_line(source_title, **table_hints)
        for caption in source_context:
            append_line(caption, "section", **table_hints)
        for index, (line, cell_row) in enumerate(zip(candidate["lines"], candidate["cell_rows"])):
            if layouts:
                columns = layouts[index]
                if index <= columns.header_row or not columns.is_data_row(source_rows[index]):
                    append_line(line, "section", **table_hints)
                    continue
                label = cell_row[columns.label]
                if label:
                    amounts, problems = columns.read_row(source_rows[index])
                else:
                    amounts, problems = {}, ["no description identifies the row"]
                if problems:
                    detail = f"Withheld amounts for {label or 'an unlabeled row'} because {', '.join(problems)}."
                    if amounts and columns.share_classes:
                        detail += f" The parsed results retain {', '.join(amounts)}."
                    alignment_warnings.append({
                        "Check": "HTML reporting-period alignment", "Status": "WARN",
                        "Scope": f"{table_hints['source_table_id']} row {index + 1}",
                        "Detail": detail + " Review the original cells on the statement sheet.",
                    })
                if amounts:
                    hints = dict(table_hints, source_period_labels=list(amounts),
                                 source_amount_cells=[label, *amounts.values()])
                    if columns.note_columns:
                        hints["source_note"] = columns.note_text(source_rows[index])
                    append_line(line, **hints)
                else:
                    append_line(line, "unresolved_periods", **table_hints)
                continue
            tokens = [parse_numeric_token(value) for value in cell_row[1:]]
            has_values = any(t.is_numeric_candidate or t.status in {"DASH", "NA", "NM"} for t in tokens)
            hints = {}
            if (cell_row[0] and any(t.unsupported_separators for t in tokens)
                    and all(t.is_numeric_candidate or t.status in {"BLANK", "DASH", "NA", "NM"} for t in tokens)):
                hints["source_amount_cells"] = cell_row
            append_line(line, "" if has_values else "section", **table_hints, **hints)
        table_raw, table_normalized = _cell_records(candidate["table_index"], candidate["cell_rows"])
        for cell in table_raw:
            cell["statement_type_hint"] = candidate["statement_type"]
            cell["source_title"] = source_title
            cell["source_context"] = source_context
            cell["rowspan"], cell["colspan"] = candidate["spans"].get(
                (cell["row_index"], cell["column_index"]), (1, 1))
        raw_cells.extend(table_raw)
        normalized_cells.extend(table_normalized)

    audit = [{
        "Check": "HTML statement table detection",
        "Scope": "Document",
        "Status": "PASS" if selected else "NO_TABLE_FOUND",
        "Detail": (
            f"Selected {len(selected)} table(s) covering "
            f"{len({item['statement_type'] for item in selected})} statement(s) "
            f"from {len(leaf_tables)} HTML table(s): "
            + ", ".join(dict.fromkeys(item["statement_type"] for item in selected))
            if selected
            else f"No financial-statement tables were detected among {len(leaf_tables)} HTML table(s)."
        ),
    }]
    return raw_text_rows, raw_cells, normalized_cells, audit + alignment_warnings, detected_metadata
