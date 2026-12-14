"""Build order task 2: the original Zenodo file is read without third-party packages."""

import zipfile

import pytest

from scripts.ml import prepare_zenodo as Z

SHEET = """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>
<row r="2"><c r="A2"><v>45874</v></c><c r="B2" t="s"><v>2</v></c></row>
</sheetData></worksheet>"""
STRINGS = """<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<si><t>date_of_test</t></si><si><t>typ_pohonu</t></si><si><t>BEV</t></si></sst>"""


def test_reads_a_minimal_workbook(tmp_path):
    path = tmp_path / "t.xlsx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", SHEET)
        z.writestr("xl/sharedStrings.xml", STRINGS)
    columns, rows = Z.read_rows(path)
    assert columns == ["date_of_test", "typ_pohonu"]
    assert rows == [{"date_of_test": "45874", "typ_pohonu": "BEV"}]
    assert str(Z.excel_date(rows[0]["date_of_test"])) == "2025-08-05"


@pytest.mark.skipif(not Z.RAW.exists(), reason="original file not downloaded (data/raw is gitignored)")
def test_original_has_no_make_or_model_and_matches_the_processed_copy():
    columns, rows = Z.read_rows()
    assert len(columns) == 15 and len(rows) == 3171
    assert not [c for c in columns if any(w in c.lower() for w in Z.WANTED)]
    bev, processed, same = Z.check_processed(rows)
    assert (bev, processed, same) == (2742, 2742, True)
