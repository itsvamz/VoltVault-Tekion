"""Row checks for the clean tables. A mapped row that breaks one is not stored; the reason
goes to the dealer's error list, where staff can see it.

These are limits no real record crosses (a health of 140%, a negative odometer). Judgement
about unusual but possible values stays with the app's evidence rules.
"""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..measurement import is_label

Km = Annotated[float, Field(ge=0, le=3_000_000, allow_inf_nan=False)]
Money = Annotated[float, Field(ge=0, le=10_000_000, allow_inf_nan=False)]
Percent = Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]
Vin = Annotated[str, Field(min_length=11, max_length=17)]


class Row(BaseModel):
    model_config = ConfigDict(extra="allow")


class Vehicle(Row):
    vin: Vin
    year: int = Field(ge=1990, le=2100)
    make: str = Field(min_length=1)
    model: str = Field(min_length=1)
    odometer_km: Km | None = None
    acv: Money | None = None
    pack_kwh: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)


class OdometerEvent(Row):
    vin: Vin
    date: date
    km: Km


class ServiceVisit(Row):
    ro_id: str = Field(min_length=1)
    vin: Vin
    date: date
    odometer_km: Km | None = None
    pack_replaced: Literal[0, 1] = 0


class BatteryReading(Row):
    vin: Vin
    date: date
    value: Percent
    unit: Literal["%"]
    kind: Literal["diagnostic_test", "ro_note", "staff_test"]
    measurement: Literal["health"]
    state: Literal["confirmed", "candidate", "matched_tool_report"]
    method: Literal["independent_test", "measured_capacity", "bms_estimate", "unknown"]
    pack: Literal["original", "replacement", "unknown"] = "unknown"

    @model_validator(mode="after")
    def notes_are_never_labels(self):
        if self.kind == "ro_note" and is_label(self.method):
            raise ValueError("A technician note cannot be a measured test")
        return self


class Deal(Row):
    deal_id: str = Field(min_length=1)
    date: date
    deal_type: Literal["retail", "wholesale", "trade_in"]
    trade_acv: Money | None = None
    trade_allowance: Money | None = None
    recon_cost: Money | None = None
    sale_price: Money | None = None
    trade_odometer_km: Km | None = None


CONTRACTS = {
    "vehicles": Vehicle,
    "odometer_events": OdometerEvent,
    "service_visits": ServiceVisit,
    "battery_readings": BatteryReading,
    "deals": Deal,
}


def problem(table, row):
    """None when the row is fine, else one plain sentence. The value is left out: the error
    list is not the place for a record's contents."""
    try:
        CONTRACTS[table].model_validate(row)
    except ValidationError as e:
        first = e.errors()[0]
        field = ".".join(str(x) for x in first["loc"]) or "record"
        return f"{table}: {field}: {first['msg']}"
    return None
