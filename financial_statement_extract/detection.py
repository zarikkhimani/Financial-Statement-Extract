"""Evidence-based statement blocks; never fill the span between distant pages.

Classification keys are internal only. Source headings remain verbatim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from financial_statement_extract.models import StatementPage, StatementPagePlan
from financial_statement_extract.normalization import SOURCE_NUMBER_BODY, normalize_financial_text
from financial_statement_extract.structure import DATE_RE, YEAR_RE, detect_statement_heading_type

CORE = {"IncomeStatement", "BalanceSheet", "CashFlowStatement"}
NUMBER = rf"(?:[$€£]?\s*\(?[-+\u2212]?{SOURCE_NUMBER_BODY}(?:\s*\))?%?|[\u2014\u2013-])"
TRAILING_VALUES = re.compile(rf"(?:\s+{NUMBER})+\s*$")
BOUNDARY = re.compile(
    r"^(?:notes? to (?:the )?(?:(?:condensed|consolidated|combined) )*(?:financial statements|financials)|"
    r"notes? to (?:the )?schedule[s]? of investments|"
    r"(?:report of |independent ).*(?:auditor|accounting firm)|"
    r"(?:item\s+\d+[a-z]?\.?\s+)?management[’']?s discussion|financial highlights|"
    r"(?:item\s+\d+[a-z]?\.?\s+)?(?:controls and procedures|signatures)|"
    r"note\s+\d+[.:\s]|\d+\.\s+(?:organization|significant accounting policies))", re.I,
)
CUES = {
    "IncomeStatement": r"income|earnings|revenue|expenses?|profit|loss|per share|weighted.average",
    "BalanceSheet": r"assets?|liabilit|equity|capital|receivable|payable|cash|debt",
    "CashFlowStatement": r"cash|operating activities|investing activities|financing activities|depreciation|supplemental|reinvestment|distributions|PIK|interest paid",
    "PartnersCapital": r"net assets|capital|contributions|distributions|balance|operations",
    "StockholdersEquityStatement": r"equity|shares|capital|balance|earnings|repurchases|dividends",
    "ScheduleOfInvestments": r"fair value|principal|maturity|interest rate|portfolio|investments|cost|\d[.]\d+%",
}


def is_section_boundary(line: str, *, html_cells: list[str] | None = None, previous_line: str = "") -> bool:
    if re.search(r"\b(?:see(?: also)?|refer(?:red)? to)\s*$", previous_line, re.I) and re.match(r"^note\b", line, re.I):
        return False
    if not BOUNDARY.search(normalize_financial_text(line)):
        return False
    if html_cells:
        # A separate Note column followed by year headings is part of the
        # statement. A heading such as "Note 7. Revenue" still ends it.
        headers = [cell for cell in html_cells if cell]
        if (len(headers) > 1 and headers[0].casefold() == "note" and YEAR_RE.match(headers[1])
                and all(YEAR_RE.fullmatch(cell) or DATE_RE.fullmatch(cell) or len(YEAR_RE.findall(cell)) > 1
                        or cell.casefold() in {"description", "item", "line item"} for cell in headers[1:])):
            return False
    return True


def financial_rows(text: str) -> list[str]:
    result = []
    for line in text.splitlines():
        candidate = re.sub(r"\s+Note\s+\d+\s*$", "", line, flags=re.I)
        without_note = re.sub(r"\s+(?:\(\d+\))+\s*$", "", candidate)
        if without_note != candidate and TRAILING_VALUES.search(without_note):
            candidate = without_note
        match = TRAILING_VALUES.search(candidate)
        if not match or not re.search(r"[A-Za-z]", line[:match.start()]):
            continue
        prefix = line[:match.start()].strip()
        if re.search(r"years? ended|months? ended|december|january|june|september|march|as of", prefix, re.I):
            # Dates embedded in equity row labels are genuine data.
            if not re.search(r"net assets|balance|capital", prefix, re.I):
                continue
        if len(prefix.split()) > 28 or re.search(r"\b(?:we|our|the company)\b.*\b(?:was|were|increased|decreased)\b", prefix, re.I):
            continue
        result.append(line)
    return result


_HOLDING_INSTRUMENT = re.compile(
    r"\b(?:(?:first|second|senior|subordinated)[- ](?:lien[- ]|secured[- ]|unsecured[- ])?"
    r"(?:(?:revolving|term)[- ])?(?:loan|note|debt)|structured credit|(?:class|series) [\w-]+ (?:units|shares)"
    r"|term loans?|revolvers?|(?:common|preferred) (?:shares|stock|units)|(?:corporate|government|municipal) bonds?)\b", re.I)
_HOLDING_AMOUNT = rf"(?:[$£€]?\s*\(?[-+\u2212]?{SOURCE_NUMBER_BODY}(?:\s*\))?|[-\u2013\u2014])"
_HOLDING_VALUES = re.compile(rf"\s{_HOLDING_AMOUNT}\s+{_HOLDING_AMOUNT}\s+\(?[-+\u2212]?{SOURCE_NUMBER_BODY}\s*%\)?\s*$")


def _holding_row(line: str) -> bool:
    """A security, transaction date, two amounts and portfolio percentage on the same row."""
    return bool(_HOLDING_INSTRUMENT.search(line)
                and (re.search(r"\b(?:\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})\b", line)
                     or DATE_RE.search(line))
                and _HOLDING_VALUES.search(line))



def affiliate_sections(lines: list[str]) -> list[tuple[int, int]]:
    """Locate named-issuer movement tables between the portfolio footnotes."""
    sections = []
    for start, caption in enumerate(lines):
        if not re.match(r"^[\w ,()-]{0,65}\baffiliated investments\b", caption, re.I):
            continue
        for i in range(start + 1, min(start + 12, len(lines))):
            if not re.match(r"^(?:portfolio )?(?:company|issuer)\b", lines[i], re.I):
                continue
            header = " ".join(lines[start + 1:i + 1]).casefold()
            if not (header.count("fair") >= 2 and header.count("value") >= 2
                    and header.count("gross") >= 2 and re.search(r"\badditions?\b", header)
                    and re.search(r"\breductions?\b", header) and "unrealized" in header):
                continue
            found_issuer = False
            for end in range(i + 1, len(lines)):
                text = lines[end]
                if is_section_boundary(text) or re.match(r"^\([a-z0-9]+\)\s+[A-Za-z]", text, re.I):
                    break
                # An issuer and a total each need several printed amounts.
                if not re.search(r"[A-Za-z]", text) or len(re.findall(r"[$£€¥]|-?\d[\d,]*|[\u2013\u2014]", text)) < 4:
                    continue
                if re.match(r"^total\b", text, re.I):
                    if found_issuer:
                        sections.append((start, end))
                    break
                found_issuer = True
            break
    return sections


def _portfolio_subtable(lines: list[str], rows: list[str]) -> bool:
    """Identify holdings-related commitment and FX grids by their printed columns and trade rows."""
    for i, line in enumerate(lines):
        if "portfolio company" in line.casefold() and len(rows) >= 2:
            # Wrapped PDF column headings can put "Market" or "Fair" above
            # "Value", and put footnote numbers at the end of the header row.
            header = " ".join(lines[max(0, i - 2):i + 2]).casefold()
            if (re.search(r"\b(?:investment type|security)\b", header)
                    and re.search(r"\b(?:fair|market)\b", header)
                    and re.search(r"\bvalue\b", header) and re.search(r"\bcost\b", header)
                    and re.search(r"\b(?:interest|principal|par amount)\b", header)
                    and any(re.search(r"\b(?:loans?|bonds?|treasury bill|money market|equity interest|"
                                      r"common (?:stock|shares)|preferred (?:stock|shares)|revolvers?)\b", text, re.I)
                            for text in lines[i + 1:])):
                return True
        if not re.search(r"counterparty|commitment type", line, re.I):
            continue
        header = " ".join(lines[max(0, i - 3):i + 2]).casefold()
        if ("counterparty" in header and "notional" in header and "settlement" in header
                and re.search(r"unrealized|appreciation|depreciation", header)
                and sum(bool(re.search(r"\b(?:interest rate|currency) swap\b", row, re.I)) for row in rows) >= 2):
            return True
        if "portfolio company" in header and "commitment type" in header and "funded" in header:
            if len(rows) >= 2 and any(re.search(r"\b(?:loan|revolver|lien|commitment)\b", row, re.I) for row in rows):
                return True
        if ("counterparty" in header and "purchased" in header and "sold" in header
                and re.search(r"appreciation|depreciation|fair value", header)):
            trades = sum(1 for row in lines[i+1:] if _TRADE_CURRENCY.search(row) and TRAILING_VALUES.search(row))
            if trades >= 2:
                return True
    return False


_TRADE_CURRENCY = re.compile(r"[$£€]|\b(?:USD|CAD|EUR|AUD|GBP|NOK|SEK|DKK|CHF|JPY|NZD)\b")


def infer_statement_type(lines: list[str], rows: list[str] | None = None) -> str:
    """Classify a table by its labeled amounts and column headings, independent of the caption."""
    if sum(1 for line in lines if _holding_row(line)) >= 2:
        return "ScheduleOfInvestments"
    if rows is None:
        rows = financial_rows("\n".join(lines))
    if _portfolio_subtable(lines, rows) or affiliate_sections(lines):
        return "ScheduleOfInvestments"
    if len(rows) < 2:
        return ""
    # Short grid labels and column headings may wrap across several PDF lines.
    # Do not use prose or titles as evidence of the rows underneath them.
    labels = "\n".join(rows).casefold()
    grid = " ".join(line for line in lines if len(line.split()) <= 16 and not line.endswith(".")).casefold()
    labels = labels.replace("’", "'")
    grid = grid.replace("’", "'")
    if (re.search(r"\b(?:net cash|cash flows?)\b.{0,45}\b(?:operating|investing|financing) activities", labels)
            and (len(set(re.findall(r"\b(operating|investing|financing) activities\b", grid))) >= 2
                 or re.search(r"\bcash\b.{0,65}\b(?:beginning|ending|end of|at end)\b", labels))):
        return "CashFlowStatement"
    if re.search(r"\btotal assets\b", labels) and re.search(r"\btotal (?:current |noncurrent )?liabilities\b", labels):
        return "BalanceSheet"
    movements = re.search(r"\b(?:contributions?|distributions?|subscriptions?|redemptions?|units (?:issued|redeemed))\b", labels)
    if movements and (re.search(r"\bnet assets (?:at|as of|at the|beginning|end)\b", labels)
                      or re.search(r"\b(?:partners'|members') capital\b", labels)):
        return "PartnersCapital"
    equity_accounts = re.search(r"\b(?:retained earnings|paid.in capital|treasury stock|common stock|stockholders' equity|shareholders' equity)\b", grid)
    if (equity_accounts and re.search(r"\b(?:balance|beginning equity|ending equity)\b", labels)
            and re.search(r"\b(?:net income|net earnings|dividends?|repurchases?|issuance|issued)\b", labels)):
        return "StockholdersEquityStatement"
    if (re.search(r"^(?:total )?(?:revenues?|net sales|investment income|interest income|premiums earned)\b", labels, re.M)
            and re.search(r"^net (?:income|earnings|profit|loss|investment (?:income|loss))\b", labels, re.M)):
        return "IncomeStatement"
    # Require both investment identity and valuation evidence. A notes table of
    # fair value hierarchy levels is an aggregate disclosure, not a holdings list.
    if not re.search(r"\b(?:unobservable inputs|valuation techniques|fair value hierarchy)\b", grid):
        # A single aggregate line such as "investments at fair value (cost ...)"
        # in a NAV reconciliation is not a set of portfolio column headings.
        data_rows = set(rows)
        first_value = next((i for i, line in enumerate(lines) if line in data_rows), len(lines))
        headers = " ".join(line.casefold() for line in lines[max(0, first_value - 8):first_value]
                           if len(line.split()) <= 16 and not line.endswith("."))
        valuation = re.search(r"\b(?:fair value|market value|principal amount|par value)\b", headers)
        securities = re.search(r"\b(?:issuer|security|securities|portfolio compan(?:y|ies)|investment type|investments?|debt instrument)\b", headers)
        metric = re.search(r"\b(?:cost|maturity|interest rate|coupon|net assets|par value|principal amount|geography)\b", headers)
        if valuation and metric and (securities or re.search(r"\bcost\b", headers)):
            return "ScheduleOfInvestments"
    # Keep an otherwise unclassified table when a subtotal/total, monetary unit
    # and several labeled amounts establish that this is a financial table.
    if len(rows) >= 4 and re.search(r"^total\b", labels, re.M):
        data_rows = set(rows)
        first_value = next((i for i, line in enumerate(lines) if line in data_rows), len(lines))
        # A subtotal in the middle of a long disclosure is evidence of a
        # supporting table. It cannot by itself establish a new statement.
        if not _printed_caption(lines) and sum(len(line.split()) > 12 for line in lines[:first_value]) >= 4:
            return ""
        # A financing note can contain totals, multiple years and currency
        # columns. Its own introduction identifies the grid as a breakdown.
        introduction = " ".join(lines[:first_value]).casefold()
        if (re.search(r"\b(?:the following table|the table (?:below|that follows))\s+"
                      r"(?:summari[sz]es|presents|details|sets forth|shows)\b"
                      r".{0,120}\b(?:interest expense|financing costs?|loan fees?|borrowing costs?)\b", introduction)
                and re.search(r"\b(?:credit facilit(?:y|ies)|borrowings?|debt|loans?)\b", introduction)):
            return ""
        source = " ".join(lines).casefold()
        if ("reconciliation of cash" in source and "restricted cash" in source
                and "statements of cash flows" in source):
            return ""
        amounts = re.search(r"[$£€]\s*\(?[-\d]", labels) or re.search(
            r"\b(?:in (?:thousands|millions|billions)|(?:amounts? in )?(?:u\.s\. )?dollars)\b", grid)
        financial = re.search(r"\b(?:assets?|liabilities|revenues?|expenses?|income|cash|capital|premiums?|reserves?|benefits|obligations?|costs?|funds?|debt|deposits?)\b", labels)
        if amounts and financial:
            return "FinancialStatement"
    return ""


def _printed_caption(lines: list[str]) -> str:
    """Retain an identifiable table caption; ordinary source rows cannot supply an inferred title."""
    for line in lines[:10]:
        if not line or len(line) > 185:
            continue
        short_uppercase_caption = (line.isupper() and len(line.split()) <= 10
                                   and re.search(r"\bOF (?:CASH FLOWS|CHANGES IN NET ASSETS|FINANCIAL POSITION|INVESTMENTS)\s*$", line))
        if short_uppercase_caption or re.match(r"^(?:(?:interim|audited|unaudited|condensed|consolidated|combined|comparative)\s+)*(?:statements?|schedules?|roll[- ]?forwards?|reconciliation|portfolio)\s+(?:of|for|at)\b", line, re.I):
            if not re.search(r"[.:]{2,}|\s\d{1,3}\s*$", line):
                return line
    return ""


_CONTENTS_LABEL = re.compile(r"table of contents|index to (?:consolidated )?financial statements", re.I)


def _contents_evidence(lines: list[str]) -> tuple[bool, tuple[tuple[str, str], ...]]:
    if not any(_CONTENTS_LABEL.fullmatch(line) for line in lines[:8]):
        return False, ()
    references = []
    entries = {}
    for i, line in enumerate(lines):
        reference = re.fullmatch(r"(.*?)\s*(?:\.{2,}|\s)\s*((?:[A-Z]-)?\d{1,3})", line)
        if reference:
            caption = reference[1].strip()
            printed = line
        elif i and re.fullmatch(r"(?:[A-Z]-)?\d{1,3}", line):
            caption = lines[i - 1]
            printed = caption + " " + line
        else:
            continue
        references.append(printed)
        kind = detect_statement_heading_type(caption)
        if not kind and YEAR_RE.search(caption):
            # Contents entries can spell out several reporting periods.
            title = re.split(r"\s+(?:as (?:of|at)|for (?:the )?)\b", caption, maxsplit=1, flags=re.I)[0]
            kind = detect_statement_heading_type(title)
        if kind:
            entries.setdefault(kind, printed)
    page_column = any(line.casefold() in {"page", "pages", "page number"} for line in lines[:12])
    dotted = any(re.search(r"\.{2,}\s*(?:[A-Z]-)?\d+\s*$", line) for line in references)
    is_contents = (len(entries) >= 2 or (entries and page_column) or dotted
                   or (page_column and len(references) >= 2) or len(lines) == 1)
    return bool(is_contents), tuple(entries.items()) if is_contents else ()


def _disclosure_starts(lines: list[str]) -> bool:
    return any(re.match(r"^(?:(?:item\s+\d+\.?\s+)?management[’']?s discussion|notes? to|note\s+\d|financial highlights|signatures)",
                        line, re.I) for line in lines)


def fingerprint(line: str) -> str:
    return re.sub(r"[^a-z0-9-]", "", line.casefold().replace(",", "").replace("—", "-"))


def source_headings(lines: list[str]) -> list[tuple[int, str, str]]:
    result = []
    covered = -1
    for index, line in enumerate(lines[:40]):
        if index <= covered or line.rstrip().endswith(".") or _CONTENTS_LABEL.fullmatch(line):
            continue
        for size in range(1, 4):
            parts = lines[index:index + size]
            if len(parts) != size:
                break
            title = "\n".join(parts)
            kind = detect_statement_heading_type(title)
            if kind:
                # An issuer on its own line precedes the title. Attaching that
                # line to the section can displace a period in a wrapped header.
                if size > 1 and re.search(r"\band (?:its )?subsidiaries$", line, re.I):
                    break
                result.append((index, kind, title))
                covered = index + size - 1
                break
    return result


@dataclass
class PageEvidence:
    page: int
    lines: list[str]
    headings: list[tuple[int, str, str]]
    rows: list[str]
    boundary: bool
    blank: bool
    unreadable: bool
    inferred_type: str = ""
    inferred_title: str = ""
    contents_entries: tuple[tuple[str, str], ...] = ()

    @property
    def begins_disclosure(self) -> bool:
        if self.contents_entries:
            return False
        return any(is_section_boundary(line, previous_line=self.lines[i-1] if i else "")
                   and _disclosure_starts([line]) for i, line in enumerate(self.lines))

    @property
    def opens_statement_section(self) -> bool:
        return bool(self.headings or any(re.match(
            r"^(?:item\s+[18]\.?\s+)?financial statements(?:\s*\(unaudited\))?$", line, re.I)
            for line in self.lines[:10]))

    @property
    def schedule_explanation_only(self) -> bool:
        if self.headings or self.inferred_type or len(self.rows) >= 2 or any(_holding_row(line) for line in self.lines):
            return False
        if any(len(re.findall(NUMBER, match.group())) >= 2 for line in self.rows
               if (match := TRAILING_VALUES.search(line))):
            return False
        # A restricted-securities table can identify each position by its
        # acquisition date without printing cost or fair value on this page.
        if sum(bool(re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}$", line) or DATE_RE.search(line)
                    and DATE_RE.search(line).end() == len(line)) for line in self.lines) >= 2:
            return False
        return (any(re.match(r"^\(\d+\)\s*[a-z]", line, re.I) and len(line) > 40 for line in self.lines)
                or any(re.match(r"^(?:a|the) (?:cap|floor) is (?:the|a) (?:maximum|minimum) rate\b", line, re.I)
                       for line in self.lines[:2]))

    def infer_owner(self, current_type: str) -> str:
        """An untitled rollforward can span pages while its row labels change."""
        if current_type and not self.inferred_title:
            equity_types = {"PartnersCapital", "StockholdersEquityStatement"}
            if self.inferred_type in equity_types and current_type in equity_types:
                return current_type
            if (self.inferred_type == "FinancialStatement" and self.supports(current_type)
                    and re.search(CUES.get(current_type, r"(?!)"),
                                  "\n".join(self.lines[:20] + self.rows if current_type == "ScheduleOfInvestments"
                                            else self.rows), re.I)):
                return current_type
        return self.inferred_type

    def supports(self, kind: str, *, heading: bool = False, guided: set[str] | None = None) -> bool:
        if not self.boundary and not self.unreadable and not heading and kind == "ScheduleOfInvestments":
            if any(_holding_row(line) for line in self.lines):
                return True
        if self.boundary or self.unreadable or not self.rows:
            return False
        if guided and len({fingerprint(row) for row in self.rows} & guided) >= 2:
            return True
        cue_text = self.lines[:20] + self.rows if kind == "ScheduleOfInvestments" else self.rows
        cue = bool(re.search(CUES.get(kind, r"(?!)"), "\n".join(cue_text), re.I))
        if heading:
            return len(self.rows) >= 2 or cue
        density = len(self.rows) / max(1, len(self.lines))
        return len(self.rows) >= 2 and (cue or (kind not in CORE and density >= .45))


def page_evidence(page: int, text: str, unreadable: bool) -> PageEvidence:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    boundary_at = next((i for i, line in enumerate(lines) if is_section_boundary(line, previous_line=lines[i-1] if i else "")), len(lines))
    # A note section beginning after a statement on the same page cannot make
    # the preceding statement disappear or provide continuation evidence.
    data_lines = lines[:boundary_at]
    blank = not unreadable and (not lines or (len(lines) == 1 and bool(re.fullmatch(r"\d{1,4}|[—–_.-]+", lines[0]))))
    headings = source_headings(data_lines)
    rows = financial_rows("\n".join(data_lines))
    contents, entries = _contents_evidence(lines)
    boundary = contents or (boundary_at < len(lines) and not headings and len(rows) < 2)
    inferred = infer_statement_type(data_lines, rows) if not (headings or boundary or unreadable) else ""
    caption = _printed_caption(data_lines) if inferred else ""
    return PageEvidence(page, lines, headings, rows, boundary, blank, unreadable, inferred, caption, entries)


def _group_types(group: list[StatementPage]) -> set[str]:
    return {kind for item in group for kind in (item.statement_types or (item.statement_type,))}


def _independent_generic_table(page: PageEvidence) -> bool:
    """Require printed units, a financial total and repeated amount columns for an uncaptained table."""
    if len(page.rows) < 4:
        return False
    first_row = page.lines.index(page.rows[0])
    has_units = any(len(line.split()) <= 12 and re.search(
        r"\b(?:in (?:thousands|millions|billions|dollars)|amounts? in (?:USD|EUR|GBP)|(?:USD|EUR|GBP) (?:thousands|millions|billions))\b",
        line, re.I) for line in page.lines[:first_row])
    financial_total = any(re.match(r"^total\b.*\b(?:assets?|liabilities|funds?|obligations?|expenses?|"
                                   r"claims?|premiums?|reserves?|benefits?|revenues?|costs?|capital|debt|income|cash)\b",
                                   line, re.I) for line in page.rows)
    if not (has_units and financial_total):
        return False
    widths = [len(re.findall(NUMBER, match.group())) for row in page.rows if (match := TRAILING_VALUES.search(row))]
    return any(width > 0 and widths.count(width) >= max(4, len(page.rows) * .75) for width in set(widths))


def _group_issuers(group: list[StatementPage], evidence: list[PageEvidence]) -> set[str]:
    """Use only recognizable issuer captions above a table, never individual holdings."""
    issuers = set()
    for item in group:
        if item.confidence < .9:
            continue
        page = evidence[item.page - 1]
        for line in page.lines[:5]:
            if line in page.rows or detect_statement_heading_type(line):
                break
            name = re.sub(r"\s+and (?:its )?subsidiaries\.?$", "", line.strip(), flags=re.I)
            if (not re.search(r"[\d:$%]|^portfolio company$", name, re.I)
                    and re.fullmatch(r"[\w .,&'’()-]{2,110}\s(?:inc\.?|corp\.?|corporation|company|incorporated|"
                                     r"limited|ltd\.?|l\.?p\.?|l\.?l\.?c\.?|plc|trust|fund)\.?", name, re.I)):
                issuers.add(fingerprint(name))
                break
    return issuers


def _complementary_groups(groups: list[list[StatementPage]], primary: list[StatementPage],
                          evidence: list[PageEvidence]) -> list[list[StatementPage]]:
    """Supplement the best section with unique, independently identified statement types."""
    if len(groups) <= 1:
        return []
    primary_kinds = _group_types(primary)
    issuers = _group_issuers(primary, evidence)
    neighbors = sorted(groups, key=lambda g: g[0].page)
    index = neighbors.index(primary)
    candidates = []
    for direction in (reversed(neighbors[:index]), iter(neighbors[index + 1:])):
        preceding = primary
        for group in direction:
            left, right = sorted((preceding, group), key=lambda g: g[0].page)
            gap = evidence[left[-1].page:right[0].page - 1]
            if (evidence[left[-1].page - 1].begins_disclosure
                    or any(p.boundary or p.begins_disclosure for p in gap)):
                break
            kinds = _group_types(group)
            group_issuers = _group_issuers(group, evidence)
            if (kinds & primary_kinds or (issuers and group_issuers and issuers.isdisjoint(group_issuers))):
                break
            # A section-specific row fingerprint, a known heading over data, or a
            # separate HTML match is needed for every new kind. Generic subtotals
            # and ordinary continuation cues alone cannot open a detached section.
            anchored = set()
            for item in group:
                page = evidence[item.page - 1]
                if item.role != "data" or len(page.rows) < 2:
                    continue
                anchored.update(t for _, t, _ in page.headings)
                if page.inferred_type and (page.inferred_type != "FinancialStatement" or page.inferred_title
                                           or _independent_generic_table(page)):
                    anchored.add(page.inferred_type)
                if "HTML" in " ".join(item.evidence):
                    anchored.add(item.statement_type)
            if not kinds.issubset(anchored):
                break
            candidates.append((kinds, group))
            preceding = group
    return [group for kinds, group in candidates
            if all(other is group or kinds.isdisjoint(other_kinds) for other_kinds, other in candidates)]


def detect_statement_plan(
    texts: list[str], source_path: str = "", *, unreadable_pages: set[int] | None = None,
    guidance: dict[str, set[str]] | None = None, guidance_source: str = "",
    guidance_warnings: tuple[str, ...] = (),
) -> StatementPagePlan:
    guidance = guidance or {}
    evidence = [page_evidence(i, text, i in (unreadable_pages or set())) for i, text in enumerate(texts, 1)]
    records = {p.page: StatementPage(p.page, "unknown" if p.unreadable else "blank" if p.blank else "excluded",
                                   evidence=("No statement evidence",)) for p in evidence}
    blocks: list[list[StatementPage]] = []
    current: list[StatementPage] = []
    kind = title = ""
    gaps: list[PageEvidence] = []
    warnings = list(guidance_warnings)
    in_disclosure = False
    for index, page in enumerate(evidence):
        if page.boundary:
            if page.begins_disclosure:
                in_disclosure = True
            kind = title = ""
            current = []
            gaps = []
            records[page.page] = StatementPage(page.page, "supporting", evidence=("TOC, notes, auditor or narrative section boundary",))
            continue
        headings = page.headings
        if page.opens_statement_section:
            in_disclosure = False
        page_keys = {fingerprint(row) for row in page.rows}
        overlaps = sorted(((len(page_keys & keys), t) for t, keys in guidance.items()), reverse=True)
        guided_kind = overlaps[0][1] if overlaps and overlaps[0][0] >= 2 and (
            len(overlaps) == 1 or overlaps[0][0] > overlaps[1][0]) else ""
        inferred = page.infer_owner(kind) if not in_disclosure else ""
        if headings or guided_kind or inferred:
            new_kind, new_title = (headings[0][1], headings[0][2]) if headings else (
                guided_kind or inferred, page.inferred_title)
            supported = page.supports(new_kind, heading=True, guided=guidance.get(new_kind))
            prose = sum(len(line) > 100 for line in page.lines)
            footnotes = any(re.match(r"^\(\d+\)\s+\w", line) and len(line) > 80 for line in page.lines)
            if new_kind == "ScheduleOfInvestments" and footnotes and len(page.rows) / max(1, len(page.lines)) < .15 and not _portfolio_subtable(page.lines, page.rows):
                records[page.page] = StatementPage(page.page, "supporting", new_kind, new_title, .85,
                                                  ("Schedule explanatory footnotes without a statement table",))
                kind = title = ""
                current = []
                gaps = []
                continue
            if not supported:
                # A title-only page may lead a statement across conversion blanks.
                for following in ([] if prose > 2 else evidence[index + 1:index + 4]):
                    if following.boundary or following.unreadable:
                        break
                    if following.blank:
                        continue
                    supported = (not following.headings or following.headings[0][1] == new_kind) and following.supports(new_kind)
                    break
            if not supported:
                kind = title = ""
                current = []
                gaps = []
                continue
            if new_kind != kind or not current:
                current = []
                blocks.append(current)
            title = new_title or (title if new_kind == kind else "")
            kind = new_kind
            reason = ("Source heading and statement data" if headings else
                      "Matched HTML statement rows and PDF data" if guided_kind else
                      "Financial row and column evidence")
            if guided_kind:
                reason += "; corroborated by matching HTML"
            item = StatementPage(page.page, "data" if page.rows else "title", kind, title, .95, (reason,),
                                 tuple(dict.fromkeys(t for _, t, _ in headings)) or (kind,))
        elif kind == "ScheduleOfInvestments" and any(re.match(r"^\(\d+\)\s+\w", line) for line in page.lines[:8]) and len(page.rows) / max(1, len(page.lines)) < .15:
            records[page.page] = StatementPage(page.page, "supporting", kind, title, .85,
                                              ("Schedule explanatory footnotes; retained as section context, not table input",))
            gaps = []
            continue
        elif kind and (page.blank or page.unreadable) and len(gaps) < 2:
            gaps.append(page)
            continue
        elif kind and page.supports(kind, guided=guidance.get(kind)):
            item = StatementPage(page.page, "data", kind, title, .8, ("Contiguous statement-like table continuation",))
        elif kind and len(page.lines) >= 2 and all(re.fullmatch(r"[\d.,()$€£%\s—–-]+", line) for line in page.lines):
            item = StatementPage(page.page, "unknown", kind, title, .2,
                                 ("Numeric-only continuation lacks labels; review required",))
        else:
            kind = title = ""
            current = []
            gaps = []
            continue
        for gap in gaps:
            if gap.unreadable:
                unknown = StatementPage(gap.page, "unknown", kind, title, 0., ("Unreadable page between statement pages; review required",))
                current.append(unknown)
                records[gap.page] = unknown
            else:
                records[gap.page] = StatementPage(gap.page, "blank", kind, title, .9, ("Conversion gap between statement pages; excluded",))
        gaps = []
        current.append(item)
        records[page.page] = item
        if any(is_section_boundary(line, previous_line=page.lines[i - 1] if i else "") for i, line in enumerate(page.lines)):
            in_disclosure = page.begins_disclosure
            kind = title = ""
            current = []

    # Score contiguous groups, not individual core pages. A 200-page investment
    # schedule does not separate its surrounding balance sheet and cash flows.
    groups: list[list[StatementPage]] = []
    for block in blocks:
        if not block:
            continue
        between = range(groups[-1][-1].page + 1, block[0].page) if groups else ()
        linked = groups and all(records[p].role == "blank" or
                                (records[p].role == "supporting" and records[p].statement_type == "ScheduleOfInvestments")
                                for p in between)
        if groups and (block[0].page - groups[-1][-1].page <= 4 or linked):
            groups[-1].extend(block)
        else:
            groups.append(list(block))
    def score(group):
        kinds = _group_types(group)
        corroborated = sum("HTML" in " ".join(item.evidence) for item in group)
        return (len(kinds & CORE), len(kinds), min(corroborated, 5), min(len(group), 10))
    groups.sort(key=score, reverse=True)
    chosen = groups[0] if groups else []
    tied = [group for group in groups[1:] if score(group) == score(chosen)]
    additional = [] if any(_group_types(chosen) & _group_types(group) for group in tied) else (
        _complementary_groups(groups, chosen, evidence))
    ambiguous = any(group not in additional for group in tied)
    if ambiguous:
        warnings.append("Equally supported statement sections found at pages " + ", ".join(str(group[0].page) for group in [chosen, *tied]) + "; review the proposed selection.")
    for group in additional:
        chosen = chosen + group
        for item in group:
            records[item.page] = replace(item, evidence=item.evidence + ("Distinct statement type in the same financial section",))
    selected = tuple(sorted({item.page for item in chosen}))
    for number, item in records.items():
        if item.role in {"title", "data"} and number not in selected:
            records[number] = replace(item, role="excluded", evidence=item.evidence + ("Outside the best-supported statement section",))
    if any(item.role == "unknown" for item in chosen):
        warnings.append("Unreadable or unclassified numeric pages interrupt a statement; OCR or manual review is required.")
    chosen_types = _group_types(chosen)
    for page in evidence:
        for kind, entry in page.contents_entries:
            if kind not in chosen_types:
                warnings.append(f'Contents page {page.page} lists "{entry}". No corresponding statement was selected.')
    missing = CORE - chosen_types
    if missing:
        warnings.append("Not all core statement types were detected: " + ", ".join(sorted(missing)) + ". Verify completeness.")
    return StatementPagePlan(source_path, "auto_html_guided" if guidance_source else "auto", selected, selected, selected,
                             tuple(records.values()), ambiguous or any(item.role == "unknown" for item in chosen),
                             tuple(warnings), guidance_source=guidance_source)
