"""Export Model P's training rows from the app database (Turn 8, step 1 of run_model_p.sh).

    DATABASE_URL=... .venv/bin/python -m scripts.ml.export_trade_ins [--out PATH] [--include-synthetic]

Reads the clean Tekion tables through governance.training_rows (pooled-training consent
only) and joins each trade-in to battery health (apps/api/app/ml/trade_ins.py). Writes
data/ml/trade_ins.json (gitignored): the rows, the skipped deals and the data-volume
gate. Synthetic sandbox rows are dropped unless --include-synthetic, which is for
exercising the pipeline only; such a file is marked synthetic and the evaluation and
training scripts refuse to write reports or app parameters from it.
"""

import argparse
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "ml" / "trade_ins.json"
DATASETS = ["tekion-trade-ins", "tekion-service-tests"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--include-synthetic", action="store_true")
    args = parser.parse_args()

    from apps.api.app.ml import hedonic, trade_ins
    from apps.api.app.platform import schema

    schema.migrate()
    rows, skipped = trade_ins.load()
    gate = hedonic.gate(rows)
    synthetic = [r for r in rows if r["synthetic"]]
    if not args.include_synthetic:
        rows = [r for r in rows if not r["synthetic"]]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "as_of": date.today().isoformat(),
        "synthetic": bool(args.include_synthetic and synthetic),
        "gate": gate,
        "rows": rows,
        "skipped": skipped,
        "dropped_synthetic": 0 if args.include_synthetic else len(synthetic),
    }, indent=1) + "\n")
    measured = sum(r["measured"] for r in rows)
    print(f"{len(rows)} trade-ins ({measured} measured), {len(skipped)} skipped, "
          f"{len(synthetic)} synthetic {'kept' if args.include_synthetic else 'dropped'}; {gate['label']}")


if __name__ == "__main__":
    main()
