"""Identify the two dated balances that bracket a fund's capital transactions."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from itertools import groupby
import re

from financial_statement_extract.config import PARTNERS_CAPITAL_RULES
from financial_statement_extract.structure import DATE_RE, MONTH_RE, detect_statement_heading_type


_BALANCE = re.compile(rf"^(?:total )?net assets (?:as of|at)\s+(?={MONTH_RE}\s|\d)", re.I)
_DATE = rf"(?:{DATE_RE.pattern}|\b(?:19|20)\d{{2}}-\d{{2}}-\d{{2}}\b)"
_DATE_OR_YEAR = rf"(?:{_DATE}|\b(?:19|20)\d{{2}}\b)"
_MOVEMENT = re.compile(r"\b(?:contributions?|distributions?|subscriptions?|redemptions?|operations|units (?:issued|redeemed))\b", re.I)
_FUND_ITEMS = {alias.casefold() for rule in PARTNERS_CAPITAL_RULES for alias in rule.aliases}
_DURATIONS = {word: n for n, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}


def is_dated_net_assets(label: str) -> bool:
    return bool(_BALANCE.match(label))


def is_fund_line_item(label: str) -> bool:
    """Require a recognizable row label when a sparse fund table has no headers."""
    return is_dated_net_assets(label) or label.casefold() in _FUND_ITEMS or _MOVEMENT.fullmatch(label) is not None


def fund_source_blocks(rows: list[dict]):
    """Keep distinct tables apart and follow explicitly continued PDF statements."""
    block = []
    last_page = None
    for (table, page), group in groupby(rows, key=lambda r: (r.get("source_table_id"), r.get("source_page"))):
        source = list(group)
        continuation = (table is None and page is not None and last_page is not None and page == last_page + 1
                        and any("continued" in r["raw_text"].casefold()
                                and detect_statement_heading_type(r["raw_text"]) == "PartnersCapital" for r in source[:12]))
        if block and not continuation:
            yield block
            block = []
        for row in source:
            text = row["raw_text"]
            if not table and block and "continued" not in text.casefold() and detect_statement_heading_type(text) == "PartnersCapital":
                yield block
                block = []
            block.append(row)
        last_page = page
    if block:
        yield block


def _date(text: str) -> date | None:
    try:
        if DATE_RE.fullmatch(text):
            month, day, year = text.replace(",", "").split()
            months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
            return date(int(year), months.index(month[:3].lower()) + 1, int(day))
        if re.fullmatch(r"(?:19|20)\d{2}-\d{2}-\d{2}", text):
            return date.fromisoformat(text)
    except ValueError:
        pass
    return None


def _fits_duration(opening: date, closing: date, months: int) -> bool:
    # Filings can show the prior period end or the first day of the new period.
    for prior in (opening, opening - timedelta(days=1)):
        span = (closing.year - prior.year) * 12 + closing.month - prior.month
        both_month_ends = (prior.day == monthrange(prior.year, prior.month)[1]
                           and closing.day == monthrange(closing.year, closing.month)[1])
        if span == months and (prior.day == closing.day or both_month_ends):
            return True
    return False


def dated_balance_roles(labels: list[str], header: str) -> dict[int, str]:
    """Map row positions only when one chronological pair encloses reported activity."""
    indices = [i for i, label in enumerate(labels) if is_dated_net_assets(label)]
    if indices != [0, len(labels) - 1]:
        return {}
    if not any(_MOVEMENT.search(label) and not re.search(r"\bper[ -](?:(?:common|ordinary) )?(?:share|unit)\b", label, re.I)
               for label in labels[1:-1]):
        return {}
    opening, closing = (_date(_BALANCE.sub("", labels[i])) for i in indices)
    if opening is None or closing is None or opening >= closing:
        return {}

    # The dated balances can establish the interval when there is no caption.
    # An explicit reporting interval must agree with the two source rows.
    ends = re.finditer(rf"\b(?:ended|ending|through|to)\s+({_DATE_OR_YEAR}|\d[\d/.-]*)", header, re.I)
    starts = re.findall(rf"\b(?:from|beginning|commencing)\s+({_DATE}|\d[\d/.-]*)", header, re.I)
    for match in ends:
        end = match[1]
        if end != str(closing.year) and _date(end) != closing:
            return {}
        if re.match(rf"(?:,?\s+(?:(?:and|or|&)\s+)?){_DATE_OR_YEAR}", header[match.end():], re.I):
            return {}  # A comparative caption names more than one reporting interval.
    if any(_date(value) not in {opening, opening + timedelta(days=1)} for value in starts):
        return {}
    durations = re.findall(rf"\b(?:({'|'.join(_DURATIONS)}|\d{{1,3}})\s+)?(year|quarter|month|week)(s?) "
                           rf"(?:ended|ending)\s+{_DATE_OR_YEAR}", header.lower(), re.I)
    for number, unit, plural in durations:
        if plural and not number:
            return {}
        count = int(number) if number.isdigit() else _DURATIONS.get(number, 1)
        if unit == "week":
            if (closing - opening).days not in {7 * count, 7 * count - 1}:
                return {}
        elif not _fits_duration(opening, closing, count * {"year": 12, "quarter": 3, "month": 1}[unit]):
            return {}
    return {indices[0]: "net assets, beginning", indices[1]: "net assets, ending"}
