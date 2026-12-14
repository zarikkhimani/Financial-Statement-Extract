from __future__ import annotations

import re
from difflib import SequenceMatcher

from financial_statement_extract.config import EPS_MEASURE, RULES_BY_STATEMENT, ConceptRule
from financial_statement_extract.models import MappingResult
from financial_statement_extract.normalization import normalize_financial_text


_EPS_BASIS = r"(?:basic and diluted|basic|diluted)"
_EPS_LABEL = re.compile(rf"({_EPS_BASIS})[\s-]+{EPS_MEASURE}|{EPS_MEASURE}[\s-]+({_EPS_BASIS})")
_PER_SHARE = re.compile(r"\b(?:eps|per[ -](?:(?:common|ordinary) )?share)\b")
_TRAILING_NOTE = re.compile(r"\(\s*note\s+\d+\s*\)\s*$", re.IGNORECASE)
_AMOUNT_AFTER_FUND_LABEL = re.compile(
    r"^(?:total liabilities and (?:total )?net assets|net investment (?:income|loss)(?: \((?:income|loss)\))?)"
    r"\s+\(?-?\d"
)


def _norm(text: str) -> str:
    text = normalize_financial_text(text).lower()
    text = text.replace("’", "'")
    text = re.sub(r"[^a-z0-9%/()'& -]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _context_matches(rule: ConceptRule, context: str) -> bool:
    return context not in rule.excluded_contexts and (
        not rule.contexts or any(allowed in context for allowed in rule.contexts)
    )


def map_concept(statement_type: str, raw_item: str, context: str = "") -> MappingResult:
    rules = RULES_BY_STATEMENT.get(statement_type, ())
    raw_norm = _norm(raw_item)
    normalized_context = (context or "").strip().upper()
    # A reported amount inside one of these labels can carry text from later PDF rows.
    # Matching a shorter alias would assign the wrong meaning to the remaining column.
    if not raw_norm or (statement_type in {"BalanceSheet", "IncomeStatement"} and _AMOUNT_AFTER_FUND_LABEL.match(raw_norm)):
        return MappingResult(raw_item, raw_item, "", "", 0.0, "unmapped")

    eps_from_heading = False
    if statement_type == "IncomeStatement" and (_PER_SHARE.search(raw_norm) or normalized_context == "EARNINGS_PER_SHARE"):
        label = re.sub(r" \((?:note )?\d+\)$", "", raw_norm)
        label = label.replace(" & ", " and ").replace("basic/diluted", "basic and diluted")
        if _PER_SHARE.search(label):
            label = re.sub(rf" \(({_EPS_BASIS})\)$", r" \1", label)
            eps = _EPS_LABEL.fullmatch(label)
            if not eps:
                return MappingResult(raw_item, raw_item, "", "", 0.0, "unmapped")
            raw_norm = (eps[1] or eps[2]) + " earnings per share"
        elif re.fullmatch(_EPS_BASIS, label):
            raw_norm = label + " earnings per share"
            eps_from_heading = True
        elif label in {"net income", "net earnings", "net loss"}:
            return MappingResult(raw_item, raw_item, "", "", 0.0, "unmapped")

    # A shared analytical role does not make these two accounting terms synonyms.
    operation_result = re.fullmatch(
        r"net (?:increase|decrease|increase \(decrease\)|decrease \(increase\)) "
        r"in net assets (?:resulting )?from operations", raw_norm,
    )
    if operation_result and statement_type in {
        "IncomeStatement", "CashFlowStatement", "PartnersCapital", "StockholdersEquityStatement",
    }:
        return MappingResult(
            raw_item, "Investment-company change in net assets from operations",
            "Investment Results", "Period Result", 1.0, "exact_alias",
            "investment_company_net_increase_from_operations", "period_result", "exact_concept",
        )

    best = None
    best_score = 0.0
    best_rule_name = "unmapped"

    for rule in rules:
        if not _context_matches(rule, normalized_context):
            continue

        exact_label = raw_norm
        if rule.allow_trailing_note:
            exact_label = _norm(_TRAILING_NOTE.sub("", str(raw_item)))
        allow_partial = not rule.exact_only and (
            rule.partial_match_exclusion is None or not rule.partial_match_exclusion.search(raw_norm)
        )
        for alias in rule.aliases:
            alias_norm = _norm(alias)
            if not alias_norm:
                continue

            score = 0.0
            rule_name = "unmapped"
            if exact_label == alias_norm:
                score = 1.0
                rule_name = "exact_alias"
            elif allow_partial:
                raw_tokens = set(raw_norm.split())
                alias_tokens = set(alias_norm.split())
                if alias_tokens and alias_tokens.issubset(raw_tokens):
                    score = 0.90
                    rule_name = "token_subset_context"
                elif alias_norm in raw_norm:
                    score = 0.86
                    rule_name = "substring_context"
                else:
                    ratio = SequenceMatcher(None, raw_norm, alias_norm).ratio()
                    if ratio >= 0.90:
                        score = min(0.79, ratio * 0.82)
                        rule_name = "fuzzy"

            if rule.contexts and score > 0:
                score = min(1.0, score + 0.03)

            if score > best_score:
                best_score = score
                best = rule
                best_rule_name = rule_name

    if best is None or best_score < 0.70:
        return MappingResult(raw_item, raw_item, "", "", 0.0, "unmapped")

    corporate_result = best.standard_name == "Net Income (Loss)"
    internal_id = (
        "corporate_net_income" if corporate_result
        else statement_type + ":" + re.sub(r"[^a-z0-9]+", "_", best.standard_name.lower()).strip("_")
    )
    return MappingResult(
        raw_item=raw_item,
        standard_item=best.standard_name,
        category=best.category,
        subcategory=best.subcategory,
        confidence=round(best_score, 3),
        rule="eps_heading" if eps_from_heading else best_rule_name,
        internal_id=internal_id,
        analytical_family="period_result" if corporate_result else best.category,
        relationship="exact_concept" if best_rule_name == "exact_alias" else "related",
    )
