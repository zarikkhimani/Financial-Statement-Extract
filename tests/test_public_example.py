import csv
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

from financial_statement_extract import extract_filing
from scripts.regression_gate import layout_issues


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "equinix-2023"
SOURCE_SHA256 = "c9abf3cc4bd66d272f69e02855fccb23d481a8c0b36f6c7416fc416e0d435943"


def populated_cells(sheet):
    return {
        cell.coordinate: (cell.value, cell.data_type, cell.number_format)
        for row in sheet for cell in row if cell.value is not None
    }


def test_equinix_income_statement_matches_workbook_and_source_mappings(tmp_path):
    filing = EXAMPLE / "filing.pdf"
    assert sha256(filing.read_bytes()).hexdigest() == SOURCE_SHA256
    result, actual_file = extract_filing(filing, pages="93", page_policy="exact", output_dir=tmp_path)
    assert result.status == "completed"
    assert list(result.page_plan.selected_pages) == [93]
    assert set(result.statements) == {"IncomeStatement"}

    with ZipFile(actual_file) as archive:
        assert layout_issues(archive) == []
    with closing(load_workbook(EXAMPLE / "expected.xlsx", read_only=True)) as expected, \
            closing(load_workbook(actual_file, read_only=True)) as actual:
        assert actual.sheetnames == expected.sheetnames
        for sheet in expected:
            assert populated_cells(actual[sheet.title]) == populated_cells(sheet), sheet.title

    with (EXAMPLE / "expected-mappings.csv").open(encoding="utf-8", newline="") as stream:
        mappings = list(csv.DictReader(stream))
    assert len({row["raw_item"] for row in mappings}) == len(mappings) == 8
    for row in mappings:
        label = row["raw_item"]
        cells = [c for c in result.parsed_cells if c["raw_item"] == label]
        assert [c["period"] for c in cells] == ["2023", "2022", "2021"], label
        for cell in cells:
            assert (cell["statement_type"], cell["source_page"], cell["parse_status"]) == (
                "IncomeStatement", 93, "NUMERIC",
            ), label
            for field in ("standard_item", "internal_id", "mapping_relationship", "reported_unit_label"):
                assert cell[field] == row[field], (label, field)
            assert cell["reported_scale_factor"] == int(row["reported_scale_factor"]), label
            assert cell["parsed_value"] == float(row[cell["period"]]), (label, cell["period"])
