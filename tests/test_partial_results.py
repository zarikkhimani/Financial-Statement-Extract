"""Explicit partial outcomes do not turn warnings or failed writes into success."""
from copy import deepcopy
from types import SimpleNamespace

from openpyxl import load_workbook
import pytest

from financial_statement_extract import pipeline
from financial_statement_extract.excel_writer import write_extraction_workbook
from financial_statement_extract import PartialExtractionIssue, extract_filing
from financial_statement_extract import cli
from financial_statement_extract.ui.results import summarize_result
from test_pipeline_progress import HTML, workbook_content


def issue(**changes):
    values = dict(code="schedule_overlap", section="Schedule of Investments",
                  detail="Conflicting candidates remain unresolved.", pages=(3,), table_ids=("a", "b"))
    return PartialExtractionIssue(**(values | changes))


def result():
    return pipeline.parse_text_to_result(
        "Example Company\nIncome Statements\nYears Ended December 31, 2026 2025\nRevenue 300 250\nNet income 30 20"
    )


@pytest.mark.parametrize("status", ["WARN", "FAIL", "ERROR", "NOT_TESTED"])
def test_audit_findings_do_not_implicitly_enable_partial_recovery(status):
    extracted = result()
    extracted.extraction_audit_rows.append(dict(Status=status, Check="Existing finding"))
    assert extracted.status == "completed"
    assert extracted.partial_review_rows() == []


@pytest.mark.parametrize("changes", [
    {"code": ""}, {"section": " "}, {"detail": None}, {"pages": (0,)},
    {"pages": (True,)}, {"pages": (3, 3)}, {"pages": "3"},
    {"table_ids": ("a", "a")}, {"table_ids": (None,)},
])
def test_invalid_issue_descriptions_are_rejected(changes):
    with pytest.raises(ValueError):
        issue(**changes)


@pytest.mark.parametrize("pages", [(), (4,)])
def test_pdf_partial_result_requires_affected_selected_pages(pages):
    extracted = result()
    extracted.page_plan = SimpleNamespace(selected_pages=(2, 3))
    extracted.partial_issues.append(issue(pages=pages))
    with pytest.raises(ValueError, match="selected PDF pages"):
        _ = extracted.status


def test_malformed_issue_list_is_not_silently_reported_as_completed(tmp_path):
    extracted = result()
    extracted.partial_issues = None
    with pytest.raises(ValueError, match="PartialExtractionIssue"):
        write_extraction_workbook(extracted, tmp_path / "invalid.xlsx")
    assert not list(tmp_path.glob("*.xlsx"))


def test_partial_workbook_reports_scope_without_changing_statements_or_adding_sheets(tmp_path):
    extracted = result()
    ordinary = write_extraction_workbook(extracted, tmp_path / "ordinary.xlsx")
    before = deepcopy(extracted.extraction_audit_rows)
    extracted.partial_issues.append(issue())
    partial = write_extraction_workbook(extracted, tmp_path / "partial.xlsx")
    assert workbook_content(ordinary)[0] == workbook_content(partial)[0]
    with_books = [load_workbook(path) for path in (ordinary, partial)]
    try:
        assert with_books[0].sheetnames == with_books[1].sheetnames
        review = with_books[1]["Review"]
        assert review["C4"].value == "PARTIAL EXPORT; source review required"
        assert review["C9"].value == "PARTIAL"
        assert review["E9"].value == "Schedule of Investments; PDF pages 3"
        assert "Source tables: a, b" in review["F9"].value
        for sheet in with_books[1]:
            assert not sheet.merged_cells.ranges and sheet.freeze_panes is None
            assert not any(d.hidden for d in sheet.row_dimensions.values())
            assert not any(d.hidden for d in sheet.column_dimensions.values())
            assert all(c.value is None for row in sheet.iter_rows(max_row=3) for c in row)
            assert all(c.value is None for row in sheet.iter_rows(max_col=2) for c in row)
    finally:
        for book in with_books:
            book.close()
    assert extracted.extraction_audit_rows == before
    assert extracted.status == "partial"


def test_api_preserves_partial_outcome_from_writer_and_cli_reports_nonzero_code(tmp_path, monkeypatch, capsys):
    source = tmp_path / "sample.html"
    source.write_text(HTML, encoding="utf-8")
    original = pipeline.write_extraction_workbook

    def partial_writer(extracted, *args, **kwargs):
        extracted.partial_issues.append(issue(pages=()))
        return original(extracted, *args, **kwargs)

    monkeypatch.setattr(pipeline, "write_extraction_workbook", partial_writer)
    extracted, output = extract_filing(source, output_dir=tmp_path / "api")
    assert output.is_file() and extracted.status == "partial"
    assert cli.main([str(source), "--output-dir", str(tmp_path / "cli")]) == 3
    captured = capsys.readouterr()
    assert captured.out.strip().endswith(".xlsx")
    assert "PARTIAL:" in captured.err and "Schedule of Investments" in captured.err
    assert "Source tables: a, b" in captured.err


def test_cli_normal_completion_keeps_stdout_and_zero_exit(tmp_path, capsys):
    source = tmp_path / "sample.html"
    source.write_text(HTML, encoding="utf-8")
    assert cli.main([str(source), "--output-dir", str(tmp_path / "normal")]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip().endswith(".xlsx") and not captured.err


def test_partial_description_cannot_hide_a_write_failure(tmp_path, monkeypatch, capsys):
    source = tmp_path / "sample.html"
    source.write_text(HTML, encoding="utf-8")

    def failed_writer(extracted, *_args, **_kwargs):
        extracted.partial_issues.append(issue(pages=()))
        raise PermissionError("Synthetic write failure")

    monkeypatch.setattr(pipeline, "write_extraction_workbook", failed_writer)
    with pytest.raises(PermissionError, match="write failure"):
        extract_filing(source)
    with pytest.raises(SystemExit) as error:
        cli.main([str(source)])
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out and "write failure" in captured.err
    assert not list(tmp_path.glob("*.xlsx"))


def test_desktop_partial_headline_preserves_other_findings():
    extracted = result()
    extracted.partial_issues.append(issue())
    extracted.financial_audit_rows = [dict(Status="PASS", Check="Arithmetic", Detail="Passed")]
    summary = summarize_result(extracted)
    assert summary.headline == "Partial workbook saved · review required"
    assert summary.needs_review and "1 unresolved sections" in summary.overview
    assert summary.checks[0][0] == "PARTIAL" and "pages 3" in summary.checks[0][2]
    assert any(row[0] == "PASS" for row in summary.checks)
