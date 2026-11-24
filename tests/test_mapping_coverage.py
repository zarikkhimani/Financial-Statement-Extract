from scripts.compare_mapping_coverage import MEANING_FIELDS, VALUE_FIELDS, compare_cells


def test_repeated_source_labels_keep_each_period_occurrence_and_mapping_only_changes():
    row = dict.fromkeys(MEANING_FIELDS + VALUE_FIELDS, "")
    row.update(statement_type="IncomeStatement", source_page=4, raw_item="Basic EPS",
               period="2023", parsed_value=2.5, source_line=8)
    later = {**row, "source_line": 19}
    new = {**later, "internal_id": "IncomeStatement:basic_earnings_per_share"}
    changes = compare_cells([row, later], [row, new, {**row, "period": "2022"}])
    change, addition = changes
    assert (change["occurrence"], change["changed_fields"]) == (2, ["internal_id"])
    assert change["before"]["parsed_value"] == change["after"]["parsed_value"] == 2.5
    assert (addition["change"], addition["period"], addition["before"]) == ("added", "2022", None)
    removal, = compare_cells([row, later], [row])
    assert (removal["occurrence"], removal["change"], removal["after"]) == (2, "removed", None)
