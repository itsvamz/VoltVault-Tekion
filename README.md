# VoltVault · EV trade-in battery health estimator

Built for Tekion's Tek-Qubit hackathon, Theme 4 (Sustainability – Green Tech for Automotive Retail), problem statement **EV Trade-In Battery Health Estimator**: *a tool that estimates a trade-in EV's battery health and remaining life from available diagnostic and service history data, to support fairer trade-in valuation and resale pricing.* An independent concept: no Tekion endorsement or certification. It connects to a Tekion DMS through report exports today, and to Tekion's Automotive Partner Cloud once a dealer has partner credentials (APC requires approval; see `docs/integration-boundaries.md`).

The working loop: service capture → pack-aware evidence history → health range and forecast → battery-aware offer → dealer-issued buyer report → next-life plan for the pack. All 38 demo vehicles are synthetic.

## How the brief is answered

| The brief asks for | VoltVault | Where |
|---|---|---|
| Battery health | A health model trained on 2,742 real used EVs estimates health from age, mileage and pack size, with no reading needed. Confirmed readings then sharpen it; dashboard readings are corrected for the bias learned from real cars. Always an 80% range. Charge level is rejected as health. | `health_model.py`, `domain.py` |
| Remaining life | A Bayesian forecast that starts from this car's own expected ageing rate (health model: years plus mileage) and updates with each reading, projecting when the pack reaches 80% and 70%. Geotab's fleet rate is the fallback. | `forecast.py` |
| Fair trade-in pricing | The starting market value already assumes a typical battery for the car's age, so the adjustment prices only the difference: this pack's forecast health in 3 years minus a typical pack's, times the value of one point of capacity (pack kWh × $/kWh, BNEF 2025 average $108/kWh by default). Thin evidence widens the offer range; the cap and reserve are dealer settings. | `pricing.py` |
| Sustainability | The circularity planner gives each pack's probability of retail, retail with disclosure, or a second-life route, says which battery is worth testing next, and forecasts second-life supply (MWh) and embodied manufacturing CO₂e kept in use. | `circularity.py` |

## Is the forecast accurate?

**The health model.** `scripts/train_health_model.py` (pure Python, about 5 seconds) trains on 2,742 used battery-electric cars tested at resale in Czechia, Slovakia and Poland. Each has an independent Aviloo battery test, which is the target, plus the car's own BMS reading. The split is 60% train, 20% calibration and 20% test (549 cars never seen in training).

- **Benchmarked, simplest kept:** quantile gradient boosting, age-group percentiles, a linear model and the Geotab fleet prior were scored on the same test cars. Boosting did not beat the linear model by the pre-set 5% margin on both error and range width, so the linear model ships: 0.80 points a year plus 0.69 per 10,000 miles.
- **Calibrated range:** the 80% range uses Mondrian (per age group) conformal prediction. A single band covered only 31% of 1–2 year old cars, so the promise is now made per age group.
- **Learned reading model:** the bias and noise of the car's own BMS reading are fitted the way an Optimized Kalman Filter fits its noise (minimising the fused estimate's error, Greenberg et al. 2023). Dashboards read 0.7 points low with ±2.6 noise.

| On 549 held-out cars | Average error | 80% range width | Inside range |
|---|---|---|---|
| Fleet prior, no reading (previous) | 3.75 pts | 14.6 pts | 90% |
| **Health model, no reading** | **2.22 pts** | **7.1 pts** | 81% |
| Fleet prior + reading (previous) | 2.10 pts | 6.3 pts | 79% (57% for 5–7 yr cars) |
| **Health model + learned reading** | **1.69 pts** | **4.8 pts** | 77% (71–88% by age group) |

**Challengers (Turn 9), all on the same 549 cars plus 5×3 grouped cross-validation, judged by rule 9:** `./scripts/ml/run_h_challengers.sh` runs them. None passed, so the models above stay in use.

| Challenger | Cross-validated error (in use) | Range width | Coverage (in use) | Why it lost |
|---|---|---|---|---|
| Quantile LightGBM, no reading | 2.05 (2.17) | 6.8 | 80.8% (81.2%) | Coverage lower overall and in 4 age groups |
| Quantile LightGBM + reading | 1.30 (1.59) | 4.2 | 80.2% (80.4%) | Coverage lower overall and in 3 age groups |
| Hierarchical Bayesian (PyMC), no reading | 2.13 (2.17) | 8.5 | 87.0% | Under 5% better; range wider |
| Hierarchical Bayesian + reading | 1.53 (1.59) | 6.0 | 90.0% | Under 5% better; range wider; 7+ yrs lower |
| Reading correction per pack band | 1.51 (1.59) | 4.8 | 80.6% | Coverage lower at 3–5 yrs |
| Reading correction per age group | 1.46 (1.59) | 4.5 | 80.1% | Coverage lower overall and at 3–5 yrs |

The data has no make or model, so the Bayesian hierarchy is fleet, powertrain (BEV/PHEV), pack band. The 0–4 year with-reading gap (71–73% on the 549 cars) is not closed. In cross-validation over all 2,742 cars the model in use covers those groups at 79.9% and 81.0%, so the gap mostly belongs to that split (`docs/ml/reports/h_challengers.json`). **US validation: 0 of 200 tests.** The locked US test fills from the first 200 consented US diagnostic tests and opens once per release (`python -m scripts.ml.locked_test`).

Limits: the cars are European and anonymised (no make or model), mostly under 8 years and 160,000 km. Estimates outside that range are flagged. The model describes a typical EV of a given age and mileage, not a specific model.

Data: Zuvala, Bucsuhazy, Kadula & Dedek (2026), *State of Health of used EVs in Czechia, Slovakia and Poland: Aviloo test and BMS values*, Zenodo, [doi:10.5281/zenodo.22643868](https://doi.org/10.5281/zenodo.22643868), CC BY 4.0. The processed subset (age, odometer, both health values) is in `apps/api/app/data/used_ev_soh_cz_sk_pl.csv`.

**On the demo fleet.** `GET /api/forecast/backtest` (shown on the Sources page) hides each pack's latest reading, refits on earlier readings only, and checks whether the hidden reading falls inside the 80% range. On the synthetic demo fleet (27 packs with three or more reading dates, run on 14 Dec 2026 with the demo clock at both 16 Nov and 17 Dec 2026): 85% coverage (target 80%) and a 1.9-point average error. The four misses are the three seeded "conflicting reading" cases the evidence engine flags and the heavy DC fast-charging Kia EV6, whose latest reading fell faster than its history predicted. This is a method check, not field validation.

## Market-calibrated pricing

The default value of a health point is a policy (pack kWh × $/kWh). Once a dealer imports at least 300 closed EV deals with a recorded battery health (50 per model for a model's own offset), `calibration.py` fits sale price on age, mileage, model and battery health by least squares and reads off the value of one health point with an 80% range. Appraisals switch to that market rate only when the range excludes zero; otherwise the policy rate stays and the Sources page says why. A manager can return to the policy rate at any time. Endpoints: `GET /api/pricing/calibration`, `POST /api/integrations/tekion/deals`, `POST /api/pricing/calibration/clear`.

Each per-model replacement cost the dealer enters stores its source, such as a dealer service quote, and the appraisal shows it.

**Model P (hedonic trade-in value, Turn 8).** The target is what the dealer paid: log ACV at trade-in, from Tekion deals joined to the VoltVault reading at trade-in time (Model H's estimate, with its range, when there is no reading). It fits age, mileage, model, region, month and health with statsmodels:
- propensity weighting, because measured cars are not typical;
- an errors-in-variables correction for estimated health;
- a LightGBM challenger;
- a 90% offer range from conformal residuals.

`./scripts/ml/run_model_p.sh` runs export, evaluation (latest 3 months held out), training and the registry in one command. **Today: Model P: 0 of 300 measured trade-ins**, so it is not fitted and the pricing rule stays in use. The appraisal desk, the AI appraisal and the Tekion card say which one applied and why. Synthetic sandbox deals exercise the pipeline in tests but never count.

## Tekion connection

`adapters/tekion.py`, next to the local DMS adapter, works in two modes:

- **DMS exports (works today).** On the Sources page a manager imports an inventory report (new VINs become vehicles with an open inspection; known VINs get the new mileage and ACV) and a closed-deals report (feeds market calibration). Column names are matched loosely ("Stock #", "Stock Number"). Synthetic samples: `apps/web/public/samples/`.
- **Tekion APC (after partner approval).** "Send to Tekion" on the appraisal desk builds a versioned `voltvault.battery-appraisal.v1` payload (health range, 3-year forecast, adjustment, value per point, policy version). Without credentials it is kept in an outbox. With `TEKION_APC_BASE_URL`, `TEKION_APC_CLIENT_ID` and `TEKION_APC_CLIENT_SECRET` set, the outbox worker posts it, retrying with backoff and one idempotency key per appraisal version. The dealer ID and paths are optional overrides from Tekion's partner documentation; none are guessed.
- **Pilot data platform (Turn 6).** Signed APC webhooks land in a raw events table. A worker maps them into clean tables (EV only, no customer contact data, dealer-isolated), and managers watch it all on the "Tekion sync" page. Until partner access, it runs against a local APC sandbox with synthetic data (`./scripts/platform/run_local.sh`). See `docs/data-platform.md` and `docs/runbook.md`.

## Models used (all optional; numbers never come from an LLM)

- In-house, pure Python: Bayesian degradation forecast, value-of-information test queue, circularity planner, forecast-based pricing.
- Open-source: Qwen3-VL via Ollama for diagnostic-screen reading and the grounded assistant (`AI_BASE_URL`, `AI_VISION_MODEL`, optional `AI_CHAT_MODEL`); Tesseract.js OCR and ZXing VIN scanning in the browser; Whisper (tiny.en) voice input and MiniLM help search in the browser via transformers.js.
- Public data: NHTSA vPIC (VIN decode), NHTSA recalls, EPA fuel economy records; the open used-EV battery test dataset above for validation.

Without an AI endpoint the app still runs end to end: capture, assessment, forecast, pricing, circularity and reports are deterministic.

## Remaining usable life

The appraisal and buyer report also project how long the pack is expected to stay above **80% (retail confidence)** and **70% (warranty floor reference)**, with a mileage range from the observed annual mileage. The times come from the Bayesian forecast, which weighs the pack's confirmed readings against what its age and mileage predict. The pack's own slope appears only as an "observed trend" line, once its readings span at least 2 years with no conflicts. Without a current reading it says "insufficient evidence". A dealer-only 90% pricing reference appears solely in the manager appraisal, never in the buyer report or PDF. It is an illustrative estimate, not a failure prediction or warranty determination.

**Tested on real repeat capacity tests (Turn 7).** The only open labelled trajectories are 9 fleet cars in Germany with chassis-dynamometer capacity tests, 2014 to 2016 (RWTH Aachen, CC BY 4.0). Each car's last test was hidden and predicted from its earlier tests, leaving that car out of all fitting. On those 9 cars (9 cars, 2014 to 2016 European fleet; coverage as a count with its 95% Wilson interval):

| Method | Average error | Hidden tests inside the 80% range | Range width |
|---|---|---|---|
| Bayesian line (in use) | 4.38 pts | 4 of 9 (18.9–73.3%) | 5.9 pts |
| Kalman filter, noise learned with OKF (challenger) | 5.43 pts | 7 of 9 (45.3–93.7%) | 17.3 pts |
| Fleet-average slope | 4.96 pts | 7 of 9 (45.3–93.7%) | 14.2 pts |
| Per-car straight line | 7.33 pts | 7 of 9 (45.3–93.7%) | 23.1 pts |

The Kalman filter did not pass the selection rule, so the Bayesian line stays in use. Nine cars cannot support a model change (rule 9 and the small-group rule), so the forecast is unchanged. **Watch item:** its ranges may be too narrow on real repeat tests; this is re-checked when the drift monitor has 200 real diagnostic tests, and widening them needs a plan change. No car fell below 80%, so years-to-80% could not be checked. Details: `docs/ml/reports/model_l.json`; trajectories and the label rule: `docs/ml/trajectories.md`.

## Setup and start

Python 3.13 and Node 22 are the tested versions.

```sh
python3 -m venv .venv
.venv/bin/pip install -r apps/api/requirements.lock
npm ci
./scripts/start.sh
```

Open **http://localhost:5173** and choose a seeded manager, technician or sales session. The backend validates the selected role. API documentation: http://localhost:8000/docs.

SQLite records persist in `data/battery.db`. Uploaded photos are normalised to JPEG (at most 1600 px) and stored in the database, so they survive serverless deployments; files left in `data/uploads` by older versions are still served. Set `DATABASE_URL` for PostgreSQL; Vercel setup is in [docs/semifinal/DEPLOY.md](docs/semifinal/DEPLOY.md). Migrations preserve existing records. The 38-vehicle synthetic inventory is deterministic: 24 base vehicles, two additive warranty examples and 12 additive semifinal examples (`store.SEMIFINAL_EXAMPLES`) that show every circularity route. No destructive reset occurs on startup.

Configuration is read from environment variables. To load the shell-compatible example:

```sh
cp .env.example .env
set -a
. ./.env
set +a
./scripts/start.sh
```

The demo clock defaults to Nov 16, 2026 (the browser tests use it). Production and the demo script use `ASSESSMENT_DATE=2026-12-17`. Change `ASSESSMENT_DATE` before creating fresh demo records. Normal mode uses the actual date. `DEMO_MODE=false` disables the local demo login; production authentication is outside this hackathon build.

## Photo capture

Manual entry always works. To enable real local OCR on macOS:

```sh
./scripts/build-ocr.sh
```

This compiles the included Apple Vision adapter using the installed Swift toolchain. On other systems, install Tesseract and set `TESSERACT_BIN=/absolute/path/to/tesseract`. No API key is required. The browser explicitly requests extraction and a human must confirm the result. Unsupported/unavailable OCR preserves the image for manual review.

Labeled synthetic examples: `data/seed/sample-health.png` and `data/seed/sample-charge.png`. These are sample diagnostic screens, not OEM certificates. The health example extracts 92%; the charge example stays ambiguous. Actual macOS OCR execution and both cases were verified in browser tests.

## Verification

```sh
.venv/bin/pip install -r apps/api/requirements-dev.txt
.venv/bin/ruff check apps/api scripts
npm run format:check
npm run typecheck
.venv/bin/python -m pytest apps/api/tests -q
npm run build
npx playwright install chromium
npm run test:e2e
```

Last full run (15 Dec 2026, after Turn 10): 316 backend tests passed on SQLite, with 3 skipped: the row-level security test (PostgreSQL only) and the ONNX parity and Redpanda tests (scale environment only). On PostgreSQL 16, 317 passed and 2 skipped (ONNX, Redpanda); both passed in the scale environment. 18 browser journeys passed in Chromium and 1 was skipped (the photo OCR journey, which needs a local OCR provider); the WebKit mobile journey passed. On 16 Dec 2026, after the Technology page rework: 315 backend tests passed on SQLite with 4 skipped (the same three, plus the Zenodo check, whose raw file was not on that machine), and 20 browser tests passed, including photo OCR. The landing page counts 335: 316 backend and the 19 browser tests that run without a local OCR provider.

Landing-page product screenshots come from the real app: `node --experimental-strip-types scripts/capture_screenshots.ts [vehicle-id]` starts the e2e server, captures the dashboard and a vehicle appraisal at 1440 px, and prints the pin positions for `PREVIEWS` in `main.tsx`.

Browser tests start their own backend and frontend on ports 8001/5175 with a disposable database. They do not mutate the working demo. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` only to use an existing Chromium binary. The OCR test requires one configured local OCR provider. Screenshots and a sample PDF are saved in `docs/`. The suite includes axe WCAG A/AA checks at desktop/mobile widths; automated scans do not establish full accessibility conformance. See `docs/accessibility-results.json` for violations and checks requiring manual inspection.

On macOS, after browser tests:

```sh
.venv/bin/python scripts/verify_pdf.py
```

This renders every PDF page, compares displayed values with the captured public snapshot, and decodes the exact-version QR. Generated QA QR URLs use the disposable test server; create a report in the working app for an ongoing demonstration.

Explicit development reset (stop the working backend first):

```sh
.venv/bin/python -m scripts.reset --confirm-demo-reset
```

This deletes demo records/tokens (including photos stored in the database) and reseeds the 38 demo vehicles. Legacy files in `data/uploads` are kept.

## Public data and reports

`DATA_MODE=fixture` makes no external calls and is labeled explicitly. `DATA_MODE=live` enables server-side vPIC identity, model-level recall and EPA variant lookups from each vehicle's Sources tab. Timeouts, bounded retries, persistent cache fallback, response validation and retrieval timestamps are implemented. Live reads now pass for all three providers. The smoke check found eight EPA variants, checked a full record against its menu, and verified cache fallback using a simulated outage against the real retrieved payloads. The vPIC documentation example is partial and explicitly requires review; synthetic inventory VINs are not verified. Run `.venv/bin/python -m scripts.smoke_public` to repeat in a temporary database; results are saved in `docs/public-smoke.json`.

Managers explicitly resolve identity or select an EPA trim/drive/battery option. Original EPA-rated range never changes health. Active warranty rules cover **US 2023 Ford Mustang Mach-E and Chevrolet Bolt EV/EUV**. The reviewed Hyundai Ioniq 5 document remains provisional because capacity/transfer language needs clarification. Unsupported years remain unknown. See [source review](docs/warranty-source-review.md).

`PUBLIC_BASE_URL` determines QR links. A localhost URL works only on the host computer, not another phone. LAN/reverse-proxy access requires deliberate binding/origin configuration. No external deployment or messaging is performed.

Reports use immutable sanitized snapshots, opaque tokens, expiry and revocation. Sales responses exclude internal offer data and private evidence. Report snapshots exclude customer records, technician identities, notes, attachments and internal pricing. New readings do not rewrite accepted offers or published versions.

## Optional PostgreSQL

Both SQLite and PostgreSQL were exercised against the API/domain/concurrency suite. Optional local service:

```sh
.venv/bin/pip install -r apps/api/requirements-postgres.txt
docker compose up -d db
DATABASE_URL='postgresql+psycopg://battery:local-demo-only@localhost:5432/battery_timeline' ./scripts/start.sh
```

PostgreSQL mutation transactions use an application advisory lock; SQLite uses BEGIN IMMEDIATE. Idempotency, decision versions and multiprocess public counters are tested on both. The database suite creates a unique schema and drops only that test schema:

```sh
TEST_DATABASE_URL='postgresql+psycopg://battery:local-demo-only@localhost:5432/battery_timeline' .venv/bin/python -m pytest apps/api/tests -q
```

The database role needs CREATE SCHEMA permission. Tests never use the working DATABASE_URL implicitly. Verification here used an isolated PostgreSQL 18.6 binary because Docker was unavailable; the supplied PostgreSQL 17 Compose image has not been started here.

## Scale profile, security and operations (Turn 10)

- **Scale profile:** Kafka or Redpanda queue, Apache Iceberg lakehouse, dbt, Airflow,
  MLflow and an ONNX Runtime model service, each switched on by configuration while the
  pilot stays the default. `docker-compose.scale.yml` starts it in stages; `docs/scale.md`
  says when and how to flip each part. dbt rebuilt the clean tables identically to the
  Python worker on all 5 tables (28 dbt tests).
- **Security:** `docs/security/README.md` has the scan results (pip-audit, npm audit,
  bandit, semgrep, schemathesis) and the fixes, including the FastAPI 0.168 / Starlette
  1.x upgrade. Secrets and rotation: `docs/security/secrets.md`. The external pen test
  and SOC 2 are not done (`pen-test-scope.md`, `soc2-readiness.md`).
- **Operations:** JSON logs with request IDs, `/api/metrics` (Prometheus, needs
  `METRICS_TOKEN`), alert rules in `deploy/monitoring/alerts.yml`, `docs/runbook.md`.
  `scripts/perf/appraisal_load.py` measured appraisal pages at p95 88 ms on PostgreSQL against the 2 s
  target.
- **Plan status:** `docs/semifinal/PLAN_COMPLETION.md` lists every TECH_PLAN item with
  status, evidence and the real metric.

## Handoff

See [build status](docs/build-status.md), [acceptance follow-up](docs/remaining-5-percent.md), [four-minute demo](docs/demo-script.md), [methodology](docs/methodology.md), and [integration boundaries](docs/integration-boundaries.md). Persistence uses explicitly migrated SQLAlchemy JSON aggregates plus typed contracts and indexed token/rate-limit tables; it is not a fully normalized relational domain model. The interface uses scoped CSS rather than Tailwind. The build is a hackathon concept, not a production certification claim.

## Additional acceptance checks

A clean dependency install can be reproduced without touching working records:

```sh
.venv/bin/python scripts/verify_clean_install.py
```

This copies source into a temporary directory, creates a new Python environment, installs both lockfiles, runs backend tests/lint and builds the frontend. It needs download access. The completed same-machine result is in `docs/clean-install.json`; it is not a second-machine test.

The touch capture-to-report journey also runs in WebKit:

```sh
npx playwright install webkit
PLAYWRIGHT_BROWSER=webkit npm run test:e2e -- tests/mobile-browser.spec.ts
```

This is mobile browser emulation, not a physical phone/keyboard test.

For an actual phone on the same trusted LAN, stop the local preview first and replace the placeholder with the computer's LAN address:

```sh
WEB_HOST=0.0.0.0 PUBLIC_BASE_URL=http://YOUR_LAN_IP:5173 ./scripts/start.sh
```

The API remains on loopback and Vite proxies its requests. Open the same URL on the phone; publish a new report so its QR uses the reachable base URL. This exposes the explicitly labeled demo role login to that LAN. Defaults remain loopback-only. Do not reuse test-server QR artifacts for the demonstration.
