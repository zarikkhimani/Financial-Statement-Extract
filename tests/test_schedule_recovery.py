"""Only explicit schedule conflicts can produce a partial PDF workbook."""
from copy import deepcopy

from openpyxl import load_workbook
import pytest

from financial_statement_extract import pipeline
from financial_statement_extract import cli, extract_filing
from financial_statement_extract import schedule_layout as layout
from financial_statement_extract.table_layout import organize_source_tables
from test_pipeline_progress import workbook_content
from test_schedule_layout import grid


def cells_for(tables):
    return [dict(table_id=t["table_id"], source_page=t["source_page"], selected=True,
                 flavor=t["flavor"], statement_type_hint=t["statement_type"], source_title=t["source_title"],
                 order=t["source_order"], row_index=r, column_index=c, raw_text=value,
                 row_bounds=t["row_bounds"][r], column_bounds=t["column_bounds"][c])
            for t in tables for r, row in enumerate(t["rows"]) for c, value in enumerate(row)]


def test_conflict_is_typed_and_strict_merging_still_raises():
    with pytest.raises(layout.ScheduleOverlapConflict) as error:
        layout.merge_overlapping_schedule_tables([grid("a", [["A", "100"]]), grid("b", [["A", "101"]])])
    assert isinstance(error.value, ValueError) and error.value.page == 8
    assert "a and b. No values were chosen." in str(error.value)


def test_recovery_excludes_whole_schedule_page_keeps_other_types_and_all_original_candidates():
    same_page = grid("unrelated", [["Other investment", "90"]], [600])
    other_method = grid("lattice", [["A", "102"]])
    other_method["flavor"] = "lattice"
    income = grid("income", [["Revenue", "300"]])
    income["statement_type"] = "IncomeStatement"
    good = [grid("good", [["B", "200"]], page=9), grid("good-copy", [["B", "200"]], page=9)]
    tables = [grid("a", [["A", "100"]]), grid("b", [["A", "101"]]), same_page, other_method, income] + good
    before = deepcopy(tables)
    merged, issues, partial = layout.recover_overlapping_schedule_tables(tables)
    expected, expected_issues = layout.merge_overlapping_schedule_tables([income] + good)
    assert merged == expected and issues == expected_issues
    assert partial[0].pages == (8,)
    assert partial[0].table_ids == ("a", "b", "unrelated", "lattice")
    assert "excluded from the formatted schedule" in partial[0].detail
    assert tables == before


@pytest.mark.parametrize("changed", [["A", "101"], ["Wrong label", "100"], ["", "100"], ["Header", "Date"]])
def test_recovery_never_selects_a_winner_for_amount_label_or_header_conflicts(changed):
    merged, _, partial = layout.recover_overlapping_schedule_tables([
        grid("a", [["A", "100"]]), grid("b", [changed])])
    assert merged == [] and len(partial) == 1


def test_multiple_conflict_pages_and_conflicts_after_a_merge_keep_complete_scope():
    tables = [grid("a", [["A", "100"]]), grid("same", [["A", "100"]]),
              grid("conflict", [["A", "101"]]), grid("second-a", [["B", "200"]], page=9),
              grid("second-b", [["B", "201"]], page=9), grid("good", [["C", "300"]], page=10)]
    merged, _, partial = layout.recover_overlapping_schedule_tables(tables)
    assert [table["table_id"] for table in merged] == ["good"]
    assert [issue.pages for issue in partial] == [(8,), (9,)]
    assert partial[0].table_ids == ("a", "same", "conflict")


def test_nonconflicting_recovery_is_identical_to_existing_merging():
    tables = [grid("a", [["A", "100"], ["B", "200"]]),
              grid("b", [["B", "200"], ["C", "300"]], [688, 676])]
    merged, issues, partial = layout.recover_overlapping_schedule_tables(tables)
    assert (merged, issues) == layout.merge_overlapping_schedule_tables(tables)
    assert partial == []


@pytest.mark.parametrize("problem", ["ambiguous", "spans", "many_to_one"])
def test_other_geometry_errors_still_fail_clearly(problem):
    first, second = grid("a", [["A", "100"]]), grid("b", [["A", "100"]])
    if problem == "ambiguous":
        first = grid("a", [["A", "100"], ["A", "100"]], [700, 699])
    elif problem == "spans":
        first["spans"] = [(0, 0, 1, 2)]
    else:
        second = grid("b", [["A", "100"], ["A", "100"]], [700, 699])
    with pytest.raises(ValueError):
        layout.recover_overlapping_schedule_tables([first, second])


@pytest.mark.parametrize("error", [ValueError("Conflicting overlapping schedule tables"),
                                   RuntimeError("Unexpected parser failure"), PermissionError("Cannot read source")])
def test_recovery_does_not_catch_unrelated_errors_or_match_error_text(monkeypatch, error):
    def fail(_tables):
        raise error

    monkeypatch.setattr(layout, "merge_overlapping_schedule_tables", fail)
    with pytest.raises(type(error)) as caught:
        layout.recover_overlapping_schedule_tables([grid("a", [["A", "100"]])])
    assert caught.value is error


@pytest.mark.parametrize("keep_good_page", [True, False])
def test_organization_cannot_reintroduce_conflicted_values_from_text(keep_good_page):
    tables = [grid("a", [["Unresolved", "100", "101"]]), grid("b", [["Unresolved", "102", "101"]])]
    if keep_good_page:
        tables.append(grid("good", [["Good investment", "200", "201"]], page=9))
    cells = cells_for(tables)
    original = deepcopy(cells)
    rows = [{"source_page": 8, "raw_text": text} for text in
            ["Schedule of Investments", "Cost Fair Value", "Unresolved 100 101"]]
    statements, _, _, _ = pipeline.parse_financial_statements(rows)
    assert "ScheduleOfInvestments" in statements
    with pytest.raises(layout.ScheduleOverlapConflict):
        organize_source_tables(cells, rows, deepcopy(statements))
    partial = []
    blocks, _ = organize_source_tables(cells, rows, statements, partial_issues=partial)
    assert len(partial) == 1 and cells == original
    assert all(block["source_page"] != 8 for block in blocks)
    if keep_good_page:
        frame = statements["ScheduleOfInvestments"]
        assert list(frame["RawItem"]) == ["Good investment"]
        assert "Cost" not in frame and "Fair Value" not in frame
    else:
        assert "ScheduleOfInvestments" not in statements


def fake_pdf(tmp_path, monkeypatch, *, include_income=True, include_good=True):
    source = tmp_path / "filing.pdf"
    source.write_bytes(b"Synthetic source; PDF extraction is stubbed")
    text = ([(1, line) for line in ["Example Company", "Income Statements", "2026 2025",
                                   "Revenue 300 250", "Net income 30 20"]] if include_income else [])
    text += [(8, line) for line in ["Schedule of Investments", "Cost Fair Value", "Unresolved 100 101"]]
    if include_good:
        text += [(9, "Schedule of Investments"), (9, "Cost Fair Value"), (9, "Good investment 200 201")]
    rows = [dict(source_page=page, line_no=i, raw_text=text) for i, (page, text) in enumerate(text)]
    tables = [grid("a", [["Unresolved", "100", "101"]]), grid("b", [["Unresolved", "102", "101"]])]
    if include_good:
        tables.append(grid("good", [["Good investment", "200", "201"]], page=9))
    raw = cells_for(tables)
    monkeypatch.setattr(pipeline, "get_page_count", lambda _path: 9)
    monkeypatch.setattr(pipeline, "get_pdf_document_type", lambda _path: "10K")
    monkeypatch.setattr(pipeline, "extract_page_text_pdfplumber", lambda *_args: (deepcopy(rows), []))
    monkeypatch.setattr(pipeline, "extract_tables_pdfplumber", lambda *_args: ([], [], []))
    monkeypatch.setattr(pipeline, "extract_tables_pdfplumber_experimental", lambda *_args: ([], [], []))
    monkeypatch.setattr(pipeline, "extract_tables_camelot", lambda *_args: (deepcopy(raw), deepcopy(raw), []))
    return source, raw


def test_pdf_api_cli_and_real_workbook_preserve_usable_output_and_raw_conflicts(tmp_path, monkeypatch, capsys):
    source, raw = fake_pdf(tmp_path, monkeypatch)
    original = deepcopy(raw)
    result, path = extract_filing(source, pages="1,8-9", output_dir=tmp_path / "partial", page_policy="exact")
    assert result.status == "partial" and result.partial_issues[0].pages == (8,)
    assert result.page_plan.selected_pages == (1, 8, 9)
    assert result.raw_table_cells == result.normalized_table_cells == original
    assert all(row["statement_type"] != "ScheduleOfInvestments" for row in result.parsed_cells + result.unmapped_rows)
    assert any(row["Scope"] == "Page 8 / ScheduleOfInvestments" and row["Status"] == "FAIL"
               for row in result.extraction_audit_rows)
    book = load_workbook(path)
    try:
        schedule = {cell.value for row in book["Schedule of Investments"] for cell in row}
        assert {"Good investment", 200, 201} <= schedule and "Unresolved" not in schedule
        stream = {cell.value for row in book["Stream"] for cell in row}
        assert {"Unresolved", "100", "102", "101"} <= stream
        assert book["Review"]["C4"].value == "PARTIAL EXPORT; source review required"
        for sheet in book:
            assert not sheet.merged_cells.ranges and sheet.freeze_panes is None
            assert not any(d.hidden for d in sheet.row_dimensions.values())
            assert not any(d.hidden for d in sheet.column_dimensions.values())
    finally:
        book.close()
    assert cli.main([str(source), "--pages", "1,8-9", "--page-policy", "exact",
                     "--output-dir", str(tmp_path / "cli")]) == 3
    output = capsys.readouterr()
    assert output.out.strip().endswith(".xlsx") and "PDF pages 8" in output.err
    # Remove the conflicting candidate to compare the unaffected income sheet
    # with the ordinary completed path, using the same real writer.
    raw[:] = [cell for cell in raw if cell["table_id"] != "b"]
    complete, complete_path = extract_filing(source, pages="1,8-9", output_dir=tmp_path / "complete")
    assert complete.status == "completed"
    assert workbook_content(path)[0] == workbook_content(complete_path)[0]


def test_unresolved_schedule_alone_does_not_enable_raw_only_export(tmp_path, monkeypatch):
    source, _ = fake_pdf(tmp_path, monkeypatch, include_income=False, include_good=False)
    with pytest.raises(ValueError, match="No financial statements were extracted"):
        extract_filing(source, pages="8", output_dir=tmp_path)
    assert not list(tmp_path.glob("*.xlsx"))
