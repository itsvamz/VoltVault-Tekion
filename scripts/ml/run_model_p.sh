#!/usr/bin/env bash
# Model P end to end (Turn 8): load consented trade-ins -> evaluate -> train -> registry.
#
#   DATABASE_URL=... ./scripts/ml/run_model_p.sh             # real trade-ins: writes the report,
#                                                            # model_p.json and the registry
#   DATABASE_URL=... ./scripts/ml/run_model_p.sh --synthetic # pipeline check on sandbox data:
#                                                            # everything goes to data/ml/synthetic/,
#                                                            # nothing is reported as performance
#
# Needs .venv (the app) and .venv-ml (requirements-ml.txt).
set -euo pipefail
cd "$(dirname "$0")/../.."
export OMP_NUM_THREADS=1

if [[ "${1:-}" == "--synthetic" ]]; then
  dir=data/ml/synthetic
  mkdir -p "$dir"
  echo "SYNTHETIC pipeline check: not model performance (CLAUDE.md rule 10)"
  .venv/bin/python -m scripts.ml.export_trade_ins --include-synthetic --out "$dir/trade_ins.json"
  .venv-ml/bin/python -m scripts.ml.evaluate_model_p --data "$dir/trade_ins.json" --out "$dir/model_p_report.json"
  .venv-ml/bin/python -m scripts.ml.train_model_p --data "$dir/trade_ins.json" --report "$dir/model_p_report.json" --out "$dir/model_p.json"
  exit 0
fi

.venv-ml/bin/python -m scripts.ml.pipeline tekion
.venv-ml/bin/python -m scripts.ml.pipeline check
.venv-ml/bin/python -m scripts.ml.pipeline build
.venv-ml/bin/python -m scripts.ml.evaluate_model_p
.venv-ml/bin/python -m scripts.ml.train_model_p
.venv/bin/python -m scripts.ml.build_registry
