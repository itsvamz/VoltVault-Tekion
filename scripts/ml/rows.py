"""The two training row types. Every source returns these, so open data and Tekion data are
checked by the same rules (TECH_PLAN rule 1) before they reach the training database."""

import hashlib
import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Health = Field(gt=0, le=130, allow_inf_nan=False)


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    source: str
    source_ref: str = Field(min_length=1)  # names the row inside its source, never a VIN
    source_row: int  # the source's own order, which the model's split depends on
    car_key: str = Field(min_length=1)
    country: str | None = Field(default=None, pattern="^[A-Z]{2}$")
    synthetic: bool
    extra: dict = Field(default_factory=dict)

    def content_sha(self):
        body = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(body.encode()).hexdigest()


class HealthTest(Row):
    """One real battery test. A BMS value fills bms_health only: measured_method has no name
    for it, so it cannot become a label."""

    test_date: date
    age_years: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    odometer_km: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    make: str | None = None
    model: str | None = None
    powertrain: Literal["BEV", "PHEV"]
    pack_kwh: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    pack_band: str | None = None
    registration_year: int | None = Field(default=None, ge=1990, le=2100)
    measured_health: float = Health
    measured_method: Literal["independent_test", "measured_capacity"]
    # What 100% means. Rows with a different basis are never mixed in one dataset.
    health_basis: Literal["rated_capacity", "best_tested_pack"]
    bms_health: float | None = Field(default=None, gt=0, le=130, allow_inf_nan=False)

    @model_validator(mode="after")
    def not_in_the_future(self):
        if self.test_date > date.today():
            raise ValueError("test_date is in the future")
        return self


class PriceExample(Row):
    observed_on: date
    price: float = Field(gt=0, lt=1e10, allow_inf_nan=False)
    currency: str = Field(pattern="^[A-Z]{3}$")
    price_type: Literal["asking", "trade_in", "wholesale", "retail"]
    make: str = Field(min_length=1)
    model: str = Field(min_length=1)
    year: int = Field(ge=1990, le=2100)
    odometer_km: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    power_kw: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    range_km: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    pack_kwh: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    health: float | None = Field(default=None, gt=0, le=130, allow_inf_nan=False)
    health_method: Literal["independent_test", "measured_capacity", "bms_estimate", "unknown", "model_estimate"] | None = None

    @model_validator(mode="after")
    def complete(self):
        if self.observed_on > date.today():
            raise ValueError("observed_on is in the future")
        if (self.health is None) != (self.health_method is None):
            raise ValueError("health needs its method")
        return self


TABLES = {"health_test": HealthTest, "price_example": PriceExample}
