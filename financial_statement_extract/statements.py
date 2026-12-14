from __future__ import annotations

import re
from dataclasses import replace
from itertools import groupby, takewhile
from typing import Iterable

import pandas as pd

from financial_statement_extract.config import EPS_HEADING, SECTION_HINTS
from financial_statement_extract.fund_balances import dated_balance_roles, fund_source_blocks, is_dated_net_assets
from financial_statement_extract.mapper import map_concept
from financial_statement_extract.models import MappingResult, ParsedToken
from financial_statement_extract.normalization import SOURCE_NUMBER_BODY, normalize_financial_text, parse_numeric_token
from financial_statement_extract.structure import (
    DATE_RE,
    detect_partners_capital_value_headers,
    detect_period_labels,
    detect_schedule_value_headers,
    detect_statement_heading_type,
    detect_statement_type,
    detect_statement_unit_note,
    infer_company_name,
    section_hint_for_line,
    split_statement_sections,
)

# Source tokens only. Dashes remain missing-status tokens rather than zeros.
_SIGNED_AMOUNT = rf"[-+\u2212]?{SOURCE_NUMBER_BODY}(?:%|[xX])?"
VALUE_TOKEN = (rf"(?:[$€£¥]\s*)?(?:\(\s*(?:[$€£¥]\s*)?{_SIGNED_AMOUNT}\s*\)|{_SIGNED_AMOUNT}"
               r"|N/?A|N\.A\.?|NM|N\.M\.?|-|\u2013|\u2014|\u2212)")

BOUNDARY_ONLY_STATEMENT_TYPES = frozenset({"StockholdersEquityStatement"})


def _is_structural_header(text: str, *, following_text: str = "") -> bool:
    normalized = normalize_financial_text(text)
    cleaned = normalized.upper().rstrip(":")
    if normalized.endswith(":") and not re.search(r"\d", normalized):
        return True
    if cleaned in SECTION_HINTS or EPS_HEADING.fullmatch(cleaned):
        return True
    if any(cleaned.startswith(prefix) for prefix in (
        "CASH FLOWS FROM OPERATING ACTIVITIES",
        "CASH FLOWS FROM INVESTING ACTIVITIES",
        "CASH FLOWS FROM FINANCING ACTIVITIES",
        "LIABILITIES AND STOCKHOLDERS",
        "LIABILITIES AND SHAREHOLDERS",
        "LIABILITIES AND PARTNERS",
    )):
        return True
    if cleaned.startswith("CASH FLOWS ") and cleaned.endswith("ACTIVITIES"):
        return True
    if cleaned.startswith("ADJUSTMENTS TO RECONCILE") and "OPERATING ACTIVITIES" in cleaned:
        return True
    if cleaned.startswith("CHANGES IN OPERATING ASSETS AND LIABILITIES"):
        return True
    if cleaned.startswith("NET INCOME") and "PER COMMON SHARE" in cleaned and "SHAREHOLDER" in cleaned:
        return True
    if re.fullmatch(r"(?:TOTAL )?WEIGHTED[ -]AVERAGE (?:NUMBER OF )?(?:COMMON |ORDINARY )?SHARES(?: OUTSTANDING)?", cleaned):
        # A wrapped share-count label can finish on the line with its figures.
        return not (cleaned.endswith("SHARES") and re.match(r"outstanding\b", following_text, re.I))
    if cleaned.startswith("COMMITMENTS AND CONTINGENCIES"):
        return True
    return False


def _is_non_data_header(text: str) -> bool:
    normalized = normalize_financial_text(text)
    low = normalized.lower()
    if not low:
        return True
    if detect_statement_type(text):
        return True
    if any(x in low for x in ("years ended", "year ended", "months ended", "quarters ended", "quarter ended", "period ended")):
        return True
    if low.startswith("as of "):
        return True
    if "sec.gov/" in low or low.startswith(("http://", "https://")):
        return True
    if re.fullmatch(r"(?:19|20)\d{2}(?:\s+(?:19|20)\d{2}){0,4}", normalized):
        return True
    if re.match(r"^(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+(?:19|20)\d{2}$", normalized, re.IGNORECASE):
        return True
    if len(DATE_RE.findall(normalized)) >= 2 and not DATE_RE.sub("", normalized).strip():
        return True
    if re.fullmatch(r"(?:\(\s*Note\s+\d+\s*\)\s*)+", normalized, re.IGNORECASE):
        return True
    if "fair value" in low and "cost" in low and not re.search(r"\d", low):
        return True
    if "fair value" in low and "net assets" in low and not re.search(r"\d", low):
        return True
    if len(re.findall(r"\bclass\s+[a-z0-9]+(?:-[a-z0-9]+)*\b", low)) >= 2:
        return True
    if len(re.findall(r"\bunits\b", low)) >= 2 and low.endswith("total"):
        return True
    if any(x in low for x in ("in thousands", "in millions", "in billions", "except per share", "unaudited")):
        return True
    return False


def _match_desc_first(line: str, n_periods: int):
    if n_periods <= 0:
        return None
    # A wrapped description can contain full dates (for example, an equity
    # authorization sentence ending in "as of December 31, 2025..."). Do not
    # mistake the day/year components for statement values unless a complete
    # set of values actually follows the final date.
    date_matches = list(DATE_RE.finditer(line))
    if date_matches:
        tail = line[date_matches[-1].end():].strip(" ,")
        tail_values = re.findall(VALUE_TOKEN, tail, flags=re.IGNORECASE)
        if len(tail_values) < n_periods:
            return None
    groups = r"\s+".join([f"({VALUE_TOKEN})" for _ in range(n_periods)])
    pattern = re.compile(rf"^(.*?)\s+{groups}\s*$", re.IGNORECASE)
    match = pattern.match(line)
    if not match:
        return None
    groups_out = match.groups()
    raw_values = list(groups_out[1:])
    if raw_values and all(re.fullmatch(r"(?:19|20)\d{2},?", value.strip()) for value in raw_values):
        if len(DATE_RE.findall(line)) >= len(raw_values):
            return None
    return groups_out[0].strip(), raw_values


def _match_value_first(line: str, n_periods: int):
    if n_periods <= 0:
        return None
    groups = r"\s+".join([f"({VALUE_TOKEN})" for _ in range(n_periods)])
    pattern = re.compile(rf"^{groups}\s+(.*?)\s*$", re.IGNORECASE)
    match = pattern.match(line)
    if not match:
        return None
    groups_out = match.groups()
    return groups_out[-1].strip(), list(groups_out[:-1])


def _is_values_only(line: str, n_periods: int) -> bool:
    if n_periods <= 0:
        return False
    groups = r"\s+".join([f"(?:{VALUE_TOKEN})" for _ in range(n_periods)])
    return bool(re.fullmatch(groups, line, re.IGNORECASE))


def _infer_unlabeled_balance_total(
    current_context: str,
    inferred_counts: dict[str, int],
) -> tuple[str, str] | None:
    """Label source total rows whose description cell is visually blank."""
    if current_context == "CURRENT_ASSET":
        inferred_counts["CURRENT_ASSET"] = inferred_counts.get("CURRENT_ASSET", 0) + 1
        return "Total current assets", "ASSET"
    if current_context in {"ASSET", "NONCURRENT_ASSET"} and not inferred_counts.get("ASSET"):
        inferred_counts["ASSET"] = 1
        return "Total assets", "ASSET"
    if current_context == "CURRENT_LIABILITY":
        inferred_counts["CURRENT_LIABILITY"] = inferred_counts.get("CURRENT_LIABILITY", 0) + 1
        return "Total current liabilities", "LIABILITY"
    if current_context in {"LIABILITY", "NONCURRENT_LIABILITY"} and not inferred_counts.get("LIABILITY"):
        inferred_counts["LIABILITY"] = 1
        return "Total liabilities", "LIABILITY"
    if current_context == "EQUITY":
        equity_count = inferred_counts.get("EQUITY", 0)
        inferred_counts["EQUITY"] = equity_count + 1
        if equity_count == 0:
            return "Total stockholders' equity", "EQUITY"
        if equity_count == 1:
            return "Total liabilities and stockholders' equity", "EQUITY"
    return None


def _extract_note_from_description(desc: str) -> tuple[str, str]:
    # Conservative note extraction: a final parenthesized 1-3 digit note only.
    match = re.match(r"^(.*?)(?:\s+\((\d{1,3})\))$", desc.strip())
    if match:
        return match.group(1).strip(), match.group(2)
    return desc.strip(), ""


def _income_amounts_in_label(description: str) -> bool:
    """Flag excess trailing amount tokens without consuming legitimate label notes."""
    remaining, tokens = description, []
    while len(tokens) < 2:
        match = re.search(rf"(?:^|\s)({VALUE_TOKEN})\s*$", remaining, re.IGNORECASE)
        if not match:
            break
        token = match.group(1).strip()
        prefix = remaining[:match.start()].rstrip()
        if not tokens and re.fullmatch(r"\(\d{1,3}\)", token):
            remaining = prefix
            continue
        if not tokens and re.search(r"\b(?:note|notes)\s*$", prefix, re.I):
            return False
        tokens.append(token)
        remaining = prefix
    return len(tokens) > 1 or bool(tokens and not re.fullmatch(r"(?:19|20)\d{2}", tokens[0]))


def _condense_lines(section_rows: list[dict], n_periods: int, statement_type: str) -> list[dict]:
    output: list[dict] = []
    acc_text: list[str] = []
    acc_sources: list[dict] = []
    balance_context = "GENERAL"
    inferred_balance_totals: dict[str, int] = {}

    def flush_acc():
        nonlocal acc_text, acc_sources
        if acc_text:
            output.append({
                "raw_text": " ".join(acc_text),
                "source_page": acc_sources[0].get("source_page") if acc_sources else None,
                "line_no": acc_sources[0].get("line_no") if acc_sources else None,
            })
        acc_text, acc_sources = [], []

    for row in section_rows:
        text = normalize_financial_text(row.get("raw_text", ""))
        if not text:
            continue
        if row.get("row_type_hint") == "unresolved_periods":
            flush_acc()
            continue
        if statement_type == "BalanceSheet":
            balance_context = section_hint_for_line(text, balance_context)
        if "source_amount_cells" in row or (statement_type == "IncomeStatement" and "income_value_tokens" in row):
            flush_acc()
            output.append(row)
            continue
        if _is_non_data_header(text):
            flush_acc()
            header_row = dict(row)
            header_row.pop("row_type_hint", None)
            output.append(header_row)
            continue
        if row.get("row_type_hint") == "section":
            flush_acc()
            output.append(row)
            continue
        if _is_structural_header(text):
            if acc_text and _is_structural_header(" ".join(acc_text)):
                flush_acc()
            acc_text.append(text)
            acc_sources.append(row)
            continue
        if _is_values_only(text, n_periods):
            if acc_text:
                output.append({
                    "raw_text": f"{' '.join(acc_text)} {text}",
                    "source_page": acc_sources[0].get("source_page") if acc_sources else row.get("source_page"),
                    "line_no": acc_sources[0].get("line_no") if acc_sources else row.get("line_no"),
                })
                acc_text, acc_sources = [], []
                continue
            if statement_type == "BalanceSheet":
                inferred = _infer_unlabeled_balance_total(balance_context, inferred_balance_totals)
                if inferred:
                    label, balance_context = inferred
                    output.append({
                        "raw_text": f"{label} {text}",
                        "inferred_label": True,
                        "source_page": row.get("source_page"),
                        "line_no": row.get("line_no"),
                    })
            continue

        has_values = bool(_match_desc_first(text, n_periods) or _match_value_first(text, n_periods)) if n_periods else False
        if has_values:
            prefix = " ".join(acc_text)
            if prefix and _is_structural_header(prefix, following_text=text):
                output.append({
                    "raw_text": prefix,
                    "source_page": acc_sources[0].get("source_page") if acc_sources else row.get("source_page"),
                    "line_no": acc_sources[0].get("line_no") if acc_sources else row.get("line_no"),
                })
                prefix = ""
            output.append({
                "raw_text": f"{prefix} {text}".strip(),
                "source_page": acc_sources[0].get("source_page") if acc_sources else row.get("source_page"),
                "line_no": acc_sources[0].get("line_no") if acc_sources else row.get("line_no"),
            })
            acc_text, acc_sources = [], []
        else:
            if acc_text and _is_structural_header(" ".join(acc_text), following_text=text):
                flush_acc()
            acc_text.append(text)
            acc_sources.append(row)

    flush_acc()
    return output


def _match_source_amounts(row: dict, text: str, n_periods: int):
    if "source_amount_cells" in row:
        label, *values = row["source_amount_cells"]
        return (label, values) if len(values) == n_periods else None
    return _match_desc_first(text, n_periods)


def _schedule_unit_conflict(headings: list[str], tokens: list[ParsedToken]) -> str:
    for heading, token in zip(headings, tokens):
        column = heading.casefold()
        if token.is_percent and column in {"principal amount", "par amount", "cost", "fair value"}:
            return f"Percentage '{token.raw_text}' aligns with the amount column '{heading}'."
        if token.currency and column.endswith("of net assets"):
            return f"Currency amount '{token.raw_text}' aligns with the percentage column '{heading}'."
    return ""


def _is_dated_balance_row(row: dict) -> bool:
    cells = row.get("source_amount_cells")
    return is_dated_net_assets(cells[0] if cells else row["raw_text"])


def _fund_rollforward_rows(source_rows: list[dict], periods: list[str], issues: list[dict]) -> list[dict]:
    if not any(_is_dated_balance_row(row) for row in source_rows):
        return _condense_lines(source_rows, len(periods), "PartnersCapital")
    condensed = []
    for source in fund_source_blocks(source_rows):
        source_periods = source[0].get("source_period_labels", periods)
        n_periods = len(source_periods)
        column_heading = " ".join(source_periods).casefold()
        header = [r["raw_text"] for r in takewhile(lambda r: not _is_dated_balance_row(r), source)]
        header.extend(r["raw_text"] for r in source[len(header):]
                      if re.search(r"\b(?:years?|quarters?|months?|weeks?|periods?) (?:ended|ending|from)\b", r["raw_text"], re.I))
        body = [r for r in source if normalize_financial_text(r["raw_text"]).casefold() != column_heading
                and not re.match(r"^(?:for (?:the )?)?period from\b", r["raw_text"], re.I)]
        rows = _condense_lines(body, n_periods, "PartnersCapital")
        labels, positions = [], []
        for i, row in enumerate(rows):
            text = row["raw_text"]
            if row.get("row_type_hint") == "section" or _is_non_data_header(text) or _is_structural_header(text):
                continue
            matched = _match_source_amounts(row, text, len(row.get("source_period_labels", source_periods)))
            if matched or is_dated_net_assets(text):
                labels.append(_extract_note_from_description(matched[0])[0] if matched else text)
                positions.append(i)

        dates = [label for label in labels if is_dated_net_assets(label)]
        if dates:
            roles = dated_balance_roles(labels, " ".join(header))
            for i, alias in roles.items():
                rows[positions[i]] = {**rows[positions[i]], "fund_balance_alias": alias}
            if not roles:
                scope = source[0].get("source_table_id") or (f"Page {source[0]['source_page']}"
                        if source[0].get("source_page") is not None else "PartnersCapital")
                issues.append({"Check": "Dated net-asset balances", "Scope": scope,
                               "Status": "WARN", "Detail": "Opening and closing roles are uncertain. "
                               "Review the reporting dates and the intervening activity for " + ", ".join(dates) + "."})
        condensed.extend(rows)
    return condensed


def _statement_header_periods(statement_type: str, rows: list[dict]) -> list[str]:
    if statement_type == "PartnersCapital":
        headings = list(takewhile(lambda r: not _is_dated_balance_row(r), rows))
        return detect_partners_capital_value_headers(headings) or detect_period_labels(headings)
    return detect_period_labels(rows)


def _parse_statement_section(statement_type: str, section_rows: list[dict], company_name: str,
                             *, recover_income_periods: bool = True) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    income_layout = None
    source_headers = any("source_period_labels" in row for row in section_rows)
    if statement_type == "ScheduleOfInvestments":
        physical = next((r["source_period_labels"] for r in section_rows if r.get("schedule_value_headers")), [])
        period_labels = physical or detect_schedule_value_headers(section_rows) or detect_period_labels(section_rows)
    elif source_headers:
        table_periods = []
        for _, group in groupby(section_rows, key=lambda r: r.get("source_table_id")):
            rows = list(group)
            if "source_period_labels" in rows[0]:
                table_periods.extend(rows[0]["source_period_labels"])
            else:
                table_periods.extend(_statement_header_periods(statement_type, rows))
        period_labels = list(dict.fromkeys(table_periods))
    elif statement_type == "IncomeStatement" and recover_income_periods:
        from financial_statement_extract.income_periods import resolve_income_periods
        income_layout = resolve_income_periods(section_rows)
        period_labels = income_layout.labels
    else:
        period_labels = _statement_header_periods(statement_type, section_rows)
    unit_info = detect_statement_unit_note(section_rows)
    statement_title = next((
        str(row.get("raw_text", ""))
        for row in section_rows[:20]
        if not row.get("synthetic_heading") and detect_statement_heading_type(row.get("raw_text", "")) == statement_type
    ), "")
    statement_title = next((row["source_title"] for row in section_rows if row.get("source_title")), statement_title)
    parsed_rows: list[dict] = []
    parsed_cells: list[dict] = []
    unparsed_amounts: dict[int, dict[str, str]] = {}
    issues: list[dict] = []
    if income_layout and income_layout.warning:
        issues.append({"Check": "Statement period detection", "Scope": statement_type, "Status": "WARN",
                       "Detail": income_layout.warning})
    for row in section_rows:
        if row.get("income_row_warning"):
            issues.append({"Check": "Period-count alignment", "Scope": f"Page {row.get('source_page')} line {row.get('line_no')}",
                           "Status": "WARN", "Detail": row["income_row_warning"] + " " + row["raw_text"]})

    if not period_labels:
        issues.append({
            "Check": "Statement period detection",
            "Scope": statement_type,
            "Status": "FAIL",
            "Detail": "No source-derived period labels detected. No periods were invented.",
        })
        return pd.DataFrame(), parsed_cells, issues

    n_periods = len(period_labels)
    current_context = "GENERAL"
    skip_rows = set(income_layout.header_indices) if income_layout else set()
    if skip_rows and not statement_title:
        # Without a title, an issuer or running navigation line before the
        # period columns must not become part of the first financial row.
        first_period = min(skip_rows)
        skip_rows.update(index for index, row in enumerate(section_rows[:first_period])
                         if normalize_financial_text(row.get("raw_text", "")).casefold()
                         in {"table of contents", company_name.casefold()})
    body_rows = [row for index, row in enumerate(section_rows) if index not in skip_rows]
    if statement_type == "PartnersCapital":
        condensed = _fund_rollforward_rows(body_rows, period_labels, issues)
    else:
        condensed = _condense_lines(body_rows, n_periods, statement_type)

    table_by_line = {r["line_no"]: r["source_table_id"] for r in section_rows
                     if "source_table_id" in r and r.get("line_no") is not None}
    previous_block = None
    for row_idx, row in enumerate(condensed, start=1):
        text = normalize_financial_text(row.get("raw_text", ""))
        if not text:
            continue

        source_block = table_by_line.get(row.get("line_no"), row.get("source_page"))
        if current_context == "EARNINGS_PER_SHARE" and (
                source_block != previous_block or detect_statement_heading_type(text)):
            current_context = "GENERAL"
        previous_block = source_block
        if row.get("row_type_hint") == "section" or _is_structural_header(text):
            prior = "GENERAL" if current_context == "EARNINGS_PER_SHARE" else current_context
            current_context = section_hint_for_line(text, prior)
            parsed_rows.append({
                "RowType": "Section",
                "Category": "",
                "SubCategory": "",
                "RawItem": text,
                "StandardItem": text.rstrip(":"),
                "MappingConfidence": 1.0,
                "MappingRule": "section",
                "Context": current_context,
                "Note": "",
                "SourcePage": row.get("source_page"),
                "SourceLine": row.get("line_no"),
            })
            continue
        current_context = section_hint_for_line(text, current_context)

        if _is_non_data_header(text):
            continue

        row_periods = row.get("source_period_labels", period_labels)
        source_order = "description_first"
        if income_layout and "income_value_tokens" in row and "source_amount_cells" not in row:
            matched = (row["income_label"], row["income_value_tokens"])
        else:
            matched = _match_source_amounts(row, text, len(row_periods))
            if not matched and statement_type == "CashFlowStatement" and "source_amount_cells" not in row:
                matched = _match_value_first(text, len(row_periods))
                source_order = "value_first"

        if not matched:
            # If a line ends in numeric-looking tokens but does not match the period count, flag it.
            trailing = re.findall(VALUE_TOKEN, text, flags=re.IGNORECASE)
            if trailing:
                issues.append({
                    "Check": "Period-count alignment",
                    "Scope": f"{statement_type} row {row_idx}",
                    "Status": "WARN",
                    "Detail": f"Detected numeric-looking tokens but could not align exactly to {len(row_periods)} period(s): {text}",
                })
            continue

        raw_desc, raw_values = matched
        if income_layout and "source_amount_cells" not in row and _income_amounts_in_label(raw_desc):
            issues.append({"Check": "Period-count alignment", "Scope": f"{statement_type} row {row_idx}",
                           "Status": "WARN", "Detail": f"Possible extra source amounts remain in the label; "
                           f"the {n_periods} detected reporting columns require review: {text}"})
        mapping_desc, note = _extract_note_from_description(raw_desc)
        if not raw_desc:
            continue

        allow_digit_spaces = "source_period_labels" not in row
        tokens = [parse_numeric_token(value, allow_digit_spaces=allow_digit_spaces) for value in raw_values]
        if statement_type == "ScheduleOfInvestments":
            conflict = _schedule_unit_conflict(period_labels, tokens)
            if conflict:
                scope = f"{statement_type} row {row_idx}"
                if row.get("source_page") is not None:
                    scope += f", page {row['source_page']}"
                issues.append({"Check": "Investment schedule column alignment",
                               "Scope": scope,
                               "Status": "WARN", "Detail": f"{conflict} Review the source row. {text}"})
                continue
            mapping = MappingResult(raw_desc, raw_desc, "Investment Schedule", "Investment", 1.0, "investment_row")
        elif statement_type == "PartnersCapital" and is_dated_net_assets(mapping_desc):
            alias = row.get("fund_balance_alias")
            if alias:
                mapping = replace(map_concept(statement_type, alias), raw_item=mapping_desc, confidence=0.90,
                                  rule="dated_rollforward_balance", relationship="inferred")
            else:
                mapping = MappingResult(mapping_desc, mapping_desc, "", "", 0.0, "unmapped")
        else:
            mapping = map_concept(statement_type, mapping_desc, current_context)
        if current_context == "EARNINGS_PER_SHARE" and mapping.category != "Per Share":
            current_context = "GENERAL"
        # A reported equity balance can follow liabilities without a separate equity heading.
        if (statement_type == "BalanceSheet" and mapping.standard_item == "Total Equity"
                and mapping.relationship == "exact_concept"):
            current_context = section_hint_for_line(mapping_desc, "EQUITY")
        out = {
            "RowType": "Data",
            "Category": mapping.category or current_context.replace("_", " ").title(),
            "SubCategory": mapping.subcategory,
            "RawItem": "" if row.get("inferred_label") else raw_desc,
            "StandardItem": mapping.standard_item,
            "MappingConfidence": mapping.confidence,
            "MappingRule": mapping.rule,
            "InternalID": mapping.internal_id,
            "AnalyticalFamily": mapping.analytical_family,
            "MappingRelationship": "inferred" if row.get("inferred_label") else mapping.relationship,
            "Context": current_context,
            "Note": row.get("source_note") or note,
            "SourcePage": row.get("source_page"),
            "SourceLine": row.get("line_no"),
        }

        per_share_exception = mapping.category == "Per Share" and re.search(
            r"\bper[ -]share\b", unit_info.get("unit_exceptions", ""))
        for period, raw_value, token in zip(row_periods, raw_values, tokens):
            out[period] = token.value if token.status == "NUMERIC" else pd.NA
            parsed_cells.append({
                "statement_type": statement_type,
                "row_index": row_idx,
                "source_page": row.get("source_page"),
                "source_line": row.get("line_no"),
                "source_order": source_order,
                "raw_item": "" if row.get("inferred_label") else raw_desc,
                "internal_id": mapping.internal_id,
                "analytical_family": mapping.analytical_family,
                "mapping_relationship": out["MappingRelationship"],
                "standard_item": mapping.standard_item,
                "mapping_confidence": mapping.confidence,
                "mapping_rule": mapping.rule,
                "context": current_context,
                "period": period,
                "raw_value": raw_value,
                "normalized_value": token.normalized_text,
                "parsed_value": token.value,
                "parse_status": token.status,
                "currency": token.currency,
                "is_percent": token.is_percent,
                "is_ratio": token.is_ratio,
                "precision": token.precision,
                "reported_unit_label": "per share" if per_share_exception else unit_info["unit_label"],
                "reported_scale_factor": 1 if per_share_exception else unit_info["scale_factor"],
            })
            if token.status == "PARSE_ERROR":
                if token.unsupported_separators:
                    unparsed_amounts.setdefault(len(parsed_rows), {})[period] = raw_value
                issues.append({
                    "Check": "Numeric parsing",
                    "Scope": f"{statement_type}: {raw_desc} / {period}",
                    "Status": "WARN",
                    "Detail": (f"Unsupported numeric separators in '{raw_value}'."
                               if token.unsupported_separators else f"Could not parse source token '{raw_value}'."),
                })

        parsed_rows.append(out)

        # Totals close the current sub-section so later grand totals are not
        # accidentally treated as current-asset/current-liability components.
        if mapping.standard_item == "Total Current Assets":
            current_context = "ASSET"
        elif mapping.standard_item == "Total Current Liabilities":
            current_context = "LIABILITY"

    df = pd.DataFrame(parsed_rows)
    if not df.empty:
        if statement_type == "PartnersCapital" and source_headers:
            # A printed class stays visible even if none of its amounts could be attributed.
            descriptive_columns = [col for col in df.columns if col not in period_labels]
            df = df.reindex(columns=descriptive_columns + period_labels)
        if unparsed_amounts:
            df.attrs["unparsed_amounts"] = unparsed_amounts
        df.attrs.update({
            "company_name": company_name,
            "statement_title": statement_title,
            "statement_type": statement_type,
            "period_labels": period_labels,
            **unit_info,
        })
        if income_layout and income_layout.evidence:
            df.attrs["period_header_evidence"] = income_layout.evidence
        row_evidence = [r["income_row_evidence"] for r in section_rows if r.get("income_row_evidence")]
        if row_evidence:
            df.attrs["period_row_evidence"] = row_evidence
    return df, parsed_cells, issues


def parse_financial_statements(text_rows: Iterable[dict] | str, *, recover_income_periods: bool = True
                              ) -> tuple[dict[str, pd.DataFrame], list[dict], list[dict], list[dict]]:
    if isinstance(text_rows, str):
        lines = [
            {"source_page": None, "line_no": idx, "raw_text": line, "normalized_text": normalize_financial_text(line)}
            for idx, line in enumerate(text_rows.splitlines(), start=1)
        ]
    else:
        lines = list(text_rows)

    company_name = infer_company_name(lines)
    sections = split_statement_sections(lines)
    statements: dict[str, pd.DataFrame] = {}
    parsed_cells: list[dict] = []
    issues: list[dict] = []
    unmapped: list[dict] = []

    for statement_type, section_rows in sections.items():
        if statement_type in BOUNDARY_ONLY_STATEMENT_TYPES:
            issues.append({"Check": "Equity column layout", "Scope": statement_type, "Status": "NOT_TESTED",
                           "Detail": "Equity requires source table columns; the text-only parser does not infer them from dates."})
            continue
        df, cells, section_issues = _parse_statement_section(statement_type, section_rows, company_name,
                                                           recover_income_periods=recover_income_periods)
        parsed_cells.extend(cells)
        issues.extend(section_issues)
        if df.empty:
            continue
        statements[statement_type] = df
        for _, row in df.iterrows():
            if row.get("RowType", "Data") != "Data":
                continue
            if row.get("MappingRule") == "unmapped" or float(row.get("MappingConfidence", 0) or 0) < 0.75:
                unmapped.append({
                    "statement_type": statement_type,
                    "source_page": row.get("SourcePage"),
                    "source_line": row.get("SourceLine"),
                    "raw_item": row.get("RawItem"),
                    "proposed_item": row.get("StandardItem"),
                    "mapping_confidence": row.get("MappingConfidence"),
                    "mapping_rule": row.get("MappingRule"),
                    "context": row.get("Context"),
                })

    return statements, parsed_cells, issues, unmapped
