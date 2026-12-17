"""The standard schema every lane maps into (docs/finals/SCHEMA.md)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["lab_test", "scan_tool", "dashboard"]
Grade = Literal["A", "B", "C"]
GRADE = {"lab_test": "A", "scan_tool": "B", "dashboard": "C"}
# Noise of one reading, in health points. Dashboard is learned on real cars
# (health_model.json); the other two are assumed and labelled so wherever they are shown.
ASSUMED_NOISE = {"lab_test": 0.5, "scan_tool": 1.0}
# The names the forecast already knows (domain.ALLOWANCE).
APP_SOURCE = {"lab_test": "Independent test", "scan_tool": "OEM diagnostic tool", "dashboard": "OEM dashboard"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RepairOrder(Strict):
    dealer_id: str = Field(min_length=1, max_length=40)
    ro_id: str = Field(min_length=1, max_length=60)
    vin: str = Field(pattern=r"^[A-HJ-NPR-Z0-9]{17}$")
    open_date: str | None = None
    close_date: str
    odometer: float = Field(ge=0, le=1_000_000)
    odometer_unit: Literal["MI"] = "MI"
    op_codes: str | None = None
    has_battery_check: bool
    source: str


class Vehicle(Strict):
    vin: str
    make: str | None = None
    model: str | None = None
    model_year: int | None = None
    pack_kwh: float | None = None
    first_seen: str
    in_service: str | None = None


class BatteryReading(Strict):
    vin: str
    dealer_id: str
    measured_at: str
    health_pct: float = Field(ge=40, le=105)
    source: Source
    method: str | None = None
    tool: str | None = None
    evidence_grade: Grade
    raw_event_id: str


class LedgerEntry(Strict):
    """What other dealers can see. Extra fields are refused, so a customer or a price
    cannot be added by accident."""

    entry_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    vin_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    measured_at: str = Field(max_length=20)
    health_pct: float = Field(ge=40, le=105)
    source: Source
    evidence_grade: Grade
    contributing_dealer_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consent_version: str = Field(max_length=40)
    synthetic: int = 0


class IngestRun(Strict):
    run_id: str
    file_sha256: str | None = None
    rows_in: int = 0
    rows_clean: int = 0
    duplicates: int = 0
    unit_fixes: int = 0
    quarantined: dict[str, int] = {}
    cars_scored: int = 0
    started_at: str
    finished_at: str | None = None
    status: Literal["waiting", "running", "done", "repeat", "stopped", "failed"]
