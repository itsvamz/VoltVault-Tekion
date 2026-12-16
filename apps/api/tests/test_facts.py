"""The landing page's model figures (apps/web/src/facts.ts) match health_model.json."""

import json
import re
from pathlib import Path

from apps.api.app import circularity, forecast
from apps.api.app.domain import POLICY

ROOT = Path(__file__).resolve().parents[3]
FACTS = (ROOT / "apps/web/src/facts.ts").read_text()
MODEL = json.loads((ROOT / "apps/api/app/data/health_model.json").read_text())


def fact(name):
    m = re.search(rf"export const {name} =\s*([^;]+);", FACTS)
    assert m, name
    raw = m.group(1).strip()
    if raw.startswith('"'):
        return raw.strip('"')
    if raw.startswith("["):
        return [float(x) for x in re.findall(r"[\d.]+", raw)]
    return float(raw)


def test_model_figures_match_the_trained_model():
    split = MODEL["split"]
    tests = MODEL["test_results"]
    assert fact("MODEL_CARS") == split["train"] + split["calibration"] + split["test"]
    assert fact("HELD_OUT_CARS") == split["test"]
    assert fact("HELD_OUT_COVERAGE_PCT") == round(tests["no_reading"]["linear"]["coverage"] * 100)
    assert fact("ERROR_NO_READING") == tests["no_reading"]["linear"]["mean_abs_error"]
    assert (
        fact("ERROR_WITH_READING")
        == tests["with_reading"]["model_plus_learned_reading"]["mean_abs_error"]
    )
    assert MODEL["chosen"] == "linear"


def test_published_figures_match_the_engines():
    assert fact("GEOTAB_LOSS_PER_YEAR") == -forecast.PRIOR["slope"]
    assert "22,700" in forecast.PRIOR["source"] and fact("GEOTAB_EVS") == "22,700"
    assert f"{fact('AC_LOSS_PER_YEAR')}%/yr for mostly-AC" in forecast.PRIOR["source"]
    assert f"{fact('DC_LOSS_PER_YEAR')}%/yr for heavy DC" in forecast.PRIOR["source"]
    assert fact("PACK_COST_PER_KWH") == POLICY["pack_cost_per_kwh"]
    assert fact("EXAMPLE_PACK_KWH") == circularity.CAPACITY[("Chevrolet", "Bolt EV")][0]
    assert fact("EMBODIED_KG_PER_KWH") == list(circularity.EMBODIED)
    assert fact("SECOND_LIFE_WINDOW") == [circularity.SECOND_LIFE_LEVEL, circularity.RETAIL_LEVEL]


def test_test_count_is_a_whole_number():
    # The value itself comes from a real pytest run (see the comment in facts.ts).
    assert fact("TESTS_PASSING") == int(fact("TESTS_PASSING")) > 0


def test_held_out_label_and_intervals_match_the_registry():
    from apps.api.app.registry import registry

    models = {m["id"]: m for m in registry()["models"]}
    assert fact("HELD_OUT_LABEL") == models["H"]["held_out"]["label"]
    assert fact("ERROR_NO_READING_CI") == [round(x, 2) for x in models["H"]["held_out"]["mean_abs_error_ci"]]
    assert fact("ERROR_WITH_READING_CI") == [round(x, 2) for x in models["reading_correction"]["held_out"]["mean_abs_error_ci"]]


def test_test_counts_add_up():
    assert fact("BACKEND_TESTS") + fact("BROWSER_TESTS") == fact("TESTS_PASSING")
