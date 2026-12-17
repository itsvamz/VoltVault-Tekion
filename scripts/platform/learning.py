"""The daily learning pass (FULL_PLAN step 8): save predictions, then match them to outcomes.

    LEARNING_LOOP=on .venv/bin/python -m scripts.platform.learning [--dealer ID]

For every dealer: save the current prediction of each car that has none for its current
evidence, then match saved predictions to later battery tests and deals. The app does the
same when a page is opened or a reading is confirmed; this pass catches everything else.
Safe to run again. Does nothing while LEARNING_LOOP is off.
"""

import argparse
import json

from sqlalchemy.orm import Session

from apps.api.app import main as app  # noqa: F401  (the model code reads helpers from it)
from apps.api.app import predictions, switches
from apps.api.app.platform import governance
from apps.api.app.store import all_records, dealers, engine, serialize_write


def run(only=None):
    with Session(engine) as s:
        targets = [only] if only else dealers(s)
    out = {}
    for dealer in targets:
        deals = governance.dealer_rows("deals", dealer)
        saved = added = 0
        with Session(engine) as s:
            ids = [v["id"] for v in all_records(s, "vehicle", dealer)]
        for id in ids:  # a short transaction each, so the desk never waits for the whole pass
            with Session(engine) as s:
                serialize_write(s, dealer=dealer)
                v = predictions.get(s, "vehicle", id, dealer)
                if v:
                    added += predictions.match(s, dealer, id, deals)
                    saved += predictions.save_shown(s, v, dealer)
                s.commit()
        out[dealer] = {"cars": len(ids), "predictions_saved": saved, "outcomes_added": added}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dealer")
    args = parser.parse_args()
    if switches.learning():
        print(json.dumps(run(args.dealer), indent=1))
    else:
        print("LEARNING_LOOP is off: nothing was read or written")
