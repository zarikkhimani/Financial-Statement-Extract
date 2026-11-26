from contextlib import closing

import pytest
from openpyxl import load_workbook

from financial_statement_extract import extract_filing


BALANCE = "Net Assets at December 31, 2025"


def row(tag, *values):
    return "<tr>" + "".join(f"<{tag}>{value}</{tag}>" for value in values) + "</tr>"


def headings(*classes):
    return row("th", "Description", *classes)


def table(header, values, label=BALANCE):
    return f"<table>{header}{row('td', label, *values)}</table>"


def extract_tables(tmp_path, *additional_tables):
    first = table(headings("Class A", "Class B"), ["11", "22"])
    source = tmp_path / "fund.htm"
    source.write_text("<h2>Statements of Changes in Net Assets</h2>" + first + "".join(additional_tables),
                      encoding="utf-8")
    return extract_filing(source, output_dir=tmp_path)


def balances_by_source(result):
    table_by_line = {r["line_no"]: r["source_table_id"] for r in result.raw_text_rows if "source_table_id" in r}
    return [(table_by_line[c["source_line"]], c["period"], c["parsed_value"]) for c in result.parsed_cells
            if c["statement_type"] == "PartnersCapital"]


def test_reordered_and_repeated_classes_keep_each_source_balance(tmp_path):
    result, _ = extract_tables(tmp_path, table(headings("Class B", "Class A"), ["33", "44"]),
                               table(headings("Class C", "Class B"), ["55", "0"]))
    assert balances_by_source(result) == [
        ("HTML_0001", "Class A", 11), ("HTML_0001", "Class B", 22),
        ("HTML_0002", "Class B", 33), ("HTML_0002", "Class A", 44),
        ("HTML_0003", "Class C", 55), ("HTML_0003", "Class B", 0),
    ]
    fund = result.statements["PartnersCapital"]
    classes = fund.attrs["period_labels"]
    assert classes == ["Class A", "Class B", "Class C"]
    assert [r.dropna().to_dict() for _, r in fund.loc[fund["RawItem"] == BALANCE, classes].iterrows()] == [
        {"Class A": 11, "Class B": 22}, {"Class A": 44, "Class B": 33}, {"Class B": 0, "Class C": 55},
    ]
    assert not any(r["Check"] == "HTML reporting-period alignment" for r in result.extraction_audit_rows)


@pytest.mark.parametrize(("header", "label", "printed", "saved", "known", "detail"), [
    pytest.param(headings("Class C", "", "Class D"), BALANCE, ["44", "(7)", "55"], [44, -7, 55],
                 {"Class C": 44, "Class D": 55}, "column 3", id="missing-middle"),
    pytest.param(headings("Amount", "Class D"), BALANCE, ["44", "55"], [44, 55], {"Class D": 55},
                 "column 2", id="amount-without-a-class-name"),
    pytest.param(row("th", "Class C", "", "Class D"), BALANCE, ["44", "(7)", "55"], [44, -7, 55],
                 {"Class C": 44, "Class D": 55}, "column 3", id="compact-missing-middle"),
    pytest.param(row("th", "Class C", "Class D"), BALANCE, ["44", "(7)", "55"], [44, -7, 55], {},
                 "one cell per heading", id="compact-extra-amount"),
    pytest.param(headings("Class C", "CLASS C", "Class D", "Total"), BALANCE, ["44", "(7)", "0", "55"],
                 [44, -7, 0, 55], {"Class D": 0, "Total": 55}, "multiple columns (2, 3)", id="duplicate-with-total"),
    pytest.param(headings("Class C", "Class C"), BALANCE, ["44", "55"], [44, 55], {},
                 "multiple columns", id="all-duplicate"),
    pytest.param("", BALANCE, ["44", "55"], [44, 55], {}, "share-class", id="no-header"),
    pytest.param("", "Contributions", ["0"], [0], {}, "share-class", id="one-unheaded-amount"),
    pytest.param("", "Redemptions", ["(7)"], [-7], {}, "share-class", id="one-unheaded-redemption"),
    pytest.param('<tr><th>Description</th><th colspan="2">Class C / Class D</th><th>Class E</th></tr>',
                 BALANCE, ["44", "55", "66"], [44, 55, 66], {"Class E": 66}, "column", id="shared-heading"),
    pytest.param('<tr><th rowspan="2">Description</th><th>Class A</th><th rowspan="2">Class D</th></tr>'
                 '<tr><th>Class C</th></tr>', BALANCE, ["44", "55"], [44, 55], {"Class D": 55},
                 "Class A", id="conflicting-headings"),
    pytest.param(headings("", "Class C", "", "Class D"), BALANCE, ["(", "44", ")", "55"], ["(", 44, ")", 55],
                 {"Class D": 55}, "sign", id="sign-in-unheaded-cells"),
])
def test_uncertain_classes_keep_known_balances_and_original_workbook_cells(tmp_path, header, label, printed, saved,
                                                                          known, detail):
    result, output = extract_tables(tmp_path, table(header, printed, label))
    source_row = header.count("<tr>") + 1
    assert balances_by_source(result) == [
        ("HTML_0001", "Class A", 11), ("HTML_0001", "Class B", 22),
        *(("HTML_0002", name, value) for name, value in known.items()),
    ]
    fund = result.statements["PartnersCapital"]
    amounts = fund.loc[fund["RowType"] == "Data", fund.attrs["period_labels"]]
    assert [r.dropna().to_dict() for _, r in amounts.iterrows()] == [
        {"Class A": 11, "Class B": 22}, *([known] if known else []),
    ]
    assert [c["raw_text"] for c in result.raw_table_cells
            if c["table_id"] == "HTML_0002" and c["row_index"] == source_row - 1] == [label, *printed]
    warning, = (r for r in result.extraction_audit_rows if r["Check"] == "HTML reporting-period alignment")
    assert warning["Status"] == "WARN" and warning["Scope"] == f"HTML_0002 row {source_row}"
    assert label in warning["Detail"] and detail in warning["Detail"]
    assert all(name in warning["Detail"] for name in known)
    with closing(load_workbook(output, read_only=True)) as book:
        assert any(r[2:3 + len(saved)] == (label, *saved) for r in book.worksheets[0].values)
        assert any(r[2:6] == ("WARN", warning["Check"], warning["Scope"], warning["Detail"])
                   for r in book["Review"].values)


def test_unrelated_one_amount_table_below_a_fund_statement_is_excluded(tmp_path):
    result, _ = extract_tables(tmp_path, table("", ["1"], "Director of Operations"))
    assert {c["table_id"] for c in result.raw_table_cells} == {"HTML_0001"}


def test_named_change_and_note_columns_do_not_supply_class_balances(tmp_path):
    result, _ = extract_tables(tmp_path, table(headings("Class D", "% Change", "Notes"), ["55", "10%", "7"]))
    assert balances_by_source(result) == [
        ("HTML_0001", "Class A", 11), ("HTML_0001", "Class B", 22), ("HTML_0002", "Class D", 55),
    ]
    assert not any(r["Check"] == "HTML reporting-period alignment" for r in result.extraction_audit_rows)
    fund = result.statements["PartnersCapital"]
    assert fund.loc[fund.RawItem == BALANCE, "Note"].tolist() == ["", "7"]
