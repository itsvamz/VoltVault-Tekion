"""What the model found in one import: the spread of health, the cars most worth a test, and how many
have no reading yet. Built from the scores the import has just saved, and kept in its run report."""

from heapq import nlargest

LOWEST, STEP = 60, 5  # health bars: below 60%, then every 5 points
WORTH_SHOWING = 5


def car(c, score, worth):
    gain, flips = worth
    return {
        "car": " ".join(str(c[k]) for k in ("year", "make", "model") if c.get(k)), "vin": c["vin"],
        "health": score["health"], "low": score["low"], "high": score["high"], "readings": score["readings"], "gain": gain, "flips": flips,
    }


def summary(cars):
    """None when no car could be scored. VINs are cut to their last six characters."""
    if not cars:
        return None
    bars = [{"from": f, "to": f + STEP, "cars": 0} for f in range(LOWEST - STEP, 100, STEP)]
    bars[0]["from"] = 0
    for c in cars:
        bars[max(0, min(len(bars) - 1, int((c["health"] - LOWEST) // STEP) + 1))]["cars"] += 1
    best = nlargest(WORTH_SHOWING, cars, key=lambda c: (c["gain"], c["vin"]))
    return {
        "cars": len(cars),
        "without_reading": sum(not c["readings"] for c in cars),
        "health": bars,
        "test_first": [
            {"car": c["car"], "vin_end": c["vin"][-6:], "health": c["health"], "range": [c["low"], c["high"]], "readings": c["readings"],
             "confidence_gain": round(100 * c["gain"]), "route_change_chance": round(c["flips"], 2)}
            for c in best if c["gain"] >= 0.005  # below that it shows as +0 points
        ],
    }
