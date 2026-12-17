#!/usr/bin/env bash
# Model H challengers end to end (Turn 9), about an hour (the Bayesian fits dominate):
# consented Tekion service tests -> locked US test fill -> three challenger evaluations
# through the Turn 4 harness (rule 9 applied automatically) -> summary -> registry.
#
#   DATABASE_URL=... ./scripts/ml/run_h_challengers.sh
#
# Needs .venv (the app) and .venv-ml (requirements-ml.txt).
set -euo pipefail
cd "$(dirname "$0")/../.."
export OMP_NUM_THREADS=1

.venv/bin/python -m scripts.ml.locked_test --fill
.venv-ml/bin/python -m scripts.ml.pipeline tekion
.venv-ml/bin/python -m scripts.ml.pipeline check
.venv-ml/bin/python -m scripts.ml.pipeline build
.venv/bin/python -m scripts.ml.train_h_reading
.venv-ml/bin/python -m scripts.ml.train_h_lgbm
.venv-ml/bin/python -m scripts.ml.train_h_hybrid
.venv-ml/bin/python -m scripts.ml.evaluate_h_app
.venv-ml/bin/python -m scripts.ml.train_h_bayes
.venv/bin/python -m scripts.ml.h_summary
.venv/bin/python -m scripts.ml.build_registry
