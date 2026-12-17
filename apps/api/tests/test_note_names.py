"""Names inside technician notes (FULL_PLAN step 12). Every name and note here is made up."""

import json
from pathlib import Path

import pytest

from apps.api.app.platform import apc, notes, ro_extract

NOTES = Path(__file__).resolve().parents[3] / "data" / "sandbox" / "ro_notes_labelled.jsonl"


@pytest.mark.parametrize("note, kept", [
    ("Spoke with John Smith about range.", "Spoke with [name] about range."),
    ("SPOKE WITH JOHN SMITH RE RANGE", "SPOKE WITH [name]"),
    ("Mr. O'Brien declined the repair.", "Mr. [name] declined the repair."),
    ("Mrs Ford picked up the car. Ran Ford FDRS.", "Mrs [name] picked up the car. Ran Ford FDRS."),
    ("Customer Maria Garcia-Lopez states range is low.", "Customer [name] states range is low."),
    ("Tech: Dana R. replaced module 24299461.", "Tech: [name] replaced module 24299461."),
    ("Approved by Priya, see RO 5512.", "Approved by [name], see RO 5512."),
    ("Email j.smith@example.com or call 555-010-1234.", "Email [email] or call [phone]."),
])
def test_names_go(note, kept):
    assert notes.clean(note).startswith(kept)


@pytest.mark.parametrize("note", [
    "Replaced contactor 24299461 and bracket 295-2000-123, VIN 1G1FY6S00N4100001.",
    "Part 1D070-5K0-A01 ordered. Code P0AA6-00 stored. Customer declined.",
    "Pack capacity per Midtronics, test by Autel. Called Tesla service.",
    "Customer States Range Is Low. Performed battery test with GM MDI 2.",
    "Replaced HV battery",
])
def test_part_numbers_cars_and_tools_stay(note):
    assert notes.clean(note) == note


def test_the_customers_own_name_goes_wherever_it_is_typed(monkeypatch):
    record = {"technicianNotes": "SMITH, JOHN reports low range. John will wait. Bolt SMITH-204 fitted, VIN 1G1FY6S00N4100001. Wu agreed.",
              "customer": {"name": "John Smith", "phone": "555"}, "coBuyer": {"firstName": "Ann", "lastName": "Wu"}, "operations": [{"opCode": "X", "description": "Ann asked for EV check"}]}
    monkeypatch.delenv("STRIP_NOTE_NAMES", raising=False)
    assert apc.strip_pii(record)["technicianNotes"] == record["technicianNotes"]  # off by default
    monkeypatch.setenv("STRIP_NOTE_NAMES", "on")
    out = apc.strip_pii(record)
    assert out["technicianNotes"] == "[name] reports low range. [name] will wait. Bolt SMITH-204 fitted, VIN 1G1FY6S00N4100001. [name] agreed."
    assert out["operations"] == [{"opCode": "X", "description": "[name] asked for EV check"}]
    assert set(out) == {"technicianNotes", "operations"}


def test_a_customer_called_ford_does_not_remove_the_car():
    assert notes.clean("Ford F-150 Lightning, Harrison Ford waiting.", ["Harrison Ford"]) == "Ford F-150 Lightning, [name] waiting."


def test_every_labelled_note_is_unchanged_so_no_reading_is_lost():
    rows = [json.loads(x) for x in NOTES.read_text().splitlines()]
    assert len(rows) == 500
    assert [r["note"] for r in rows if notes.clean(r["note"]) != r["note"]] == []


def test_a_reading_is_still_found_next_to_a_removed_name():
    note = notes.clean("Spoke with Ana Ruiz. Battery health 88% on Midtronics.")
    assert "Ana" not in note and ro_extract.extract(note)["value"] == 88
