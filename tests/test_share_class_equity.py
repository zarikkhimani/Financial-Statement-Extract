from types import SimpleNamespace

import pytest

from financial_statement_extract.equity_layout import _share_class_grid


def share_class_page(*, missing=False, source_differs=False):
    words = []

    def add(text, x, y):
        words.append(dict(text=text, x0=x, x1=x + len(text) * 3, top=y, bottom=y + 4))

    for x, name in [(120, "A"), (185, "B")]:
        add("Class", x, 20)
        add(name, x + 17, 20)
        add("Units", x + 3, 27)
    add("Total", 255, 27)
    add("Opening net assets", 10, 36)
    for x, value in [(122, "$ 10"), (187, "$ 20"), (257, "$ 30")]:
        add(value, x, 36)
    add("Servicing", 10, 45)
    add("fees", 14, 51)
    add("(5)", 126, 51)
    if not missing:
        add("-", 190, 51)
    add("(5)", 260, 51)
    add("Capital activity", 10, 65)
    add("Units issued", 10, 75)
    for x, value in [(126, "2"), (190, "4"), (260, "6")]:
        add(value, x, 75)
    add("See accompanying notes", 10, 88)
    bounds = [5, 100, 163, 230, 295]
    tables = []
    for top, bottom in [(34, 43), (62, 72)]:
        rect = (5, top, 295, bottom)
        cells = [(x, top, y, bottom) for x, y in zip(bounds, bounds[1:])]
        tables.append(SimpleNamespace(rows=[SimpleNamespace(bbox=rect, cells=cells)]))
    page_text = "\n".join([
        "Class A Class B", "Units Units Total", "Opening net assets $ 10 $ 20 $ 30", "Servicing",
        "fees (5) - (4)" if source_differs else "fees (5) - (5)", "Capital activity", "Units issued 2 4 6",
        "See accompanying notes",
    ])
    return SimpleNamespace(height=100, extract_words=lambda **_: words, extract_text=lambda: page_text), tables


def test_recovers_wrapped_share_class_rows_without_statement_title_or_date():
    page, rules = share_class_page()
    grid = _share_class_grid(page, rules)
    assert grid["source_context"] == []
    assert grid["rows"] == [
        ["", "Class A Units", "Class B Units", "Total"],
        ["Opening net assets", "$ 10", "$ 20", "$ 30"],
        ["Servicing fees", "(5)", "-", "(5)"],
        ["Capital activity", "", "", ""],
        ["Units issued", "2", "4", "6"],
    ]
    assert grid["row_kinds"] == ["header", "data", "data", "section", "data"]


@pytest.mark.parametrize("options", [{"missing": True}, {"source_differs": True}])
def test_refuses_unverified_share_class_vectors(options):
    page, rules = share_class_page(**options)
    assert _share_class_grid(page, rules) is None
