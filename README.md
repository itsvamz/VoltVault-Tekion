# VoltVault

## 1. What VoltVault is

**Know the battery before you price the car.** VoltVault estimates a trade-in EV's battery health and remaining life from the service history a dealer already has. It turns that into a fairer offer range that a used-car manager approves, and a battery report the next buyer can trust.

**[Open the live site](https://volt-vault-tekion.vercel.app)** · [How the technology works](https://volt-vault-tekion.vercel.app/technology) · [Local demo guide](docs/finals/LOCAL_DEMO.md)

The live site runs the main flow. History import and the learn step need a separate service, so we show them from a local demo on a laptop (see [Run it locally](#9-run-it-locally)).

Team Let's Crack It! (IGDTUW): Sneha Roychowdhury and Vamika Mendiratta. Tekion Tek-Qubit: Women of Impact 2026, Theme 4 (Sustainability).

*An independent hackathon project, not affiliated with or endorsed by Tekion. The demo dealership, its 38 vehicles, its VINs and every Tekion file in this repo are synthetic.*

## 2. The problem and three answers

Two used EVs of the same model, year and mileage can have very different batteries. At the trade-in desk they look the same, so the battery is ignored or guessed. A seller with a healthy pack is underpaid, the dealer can overpay for a worn one, and the next buyer has no proof either way.

The problem statement asks us to estimate battery health and remaining life from diagnostic and service history data, for fairer trade-in valuation and resale pricing. VoltVault answers three questions for every car:

| Question | Answer | Code |
|---|---|---|
| **How healthy is the battery?** | A health range, even with no reading, from a model trained on 2,742 real used EVs. Each confirmed reading narrows it. | [`health_model.py`](apps/api/app/health_model.py), [`domain.py`](apps/api/app/domain.py) |
| **How long will it last?** | When the pack is likely to fall below 80% and 70% health, in years and miles, as a range. | [`forecast.py`](apps/api/app/forecast.py) |
| **What is a fair price?** | A battery adjustment against a typical car of the same age and mileage, and an offer range a manager accepts or overrides. | [`pricing.py`](apps/api/app/pricing.py) |

**One car.** EV-2505, a synthetic 2020 Nissan Leaf, starts with one old reading: health 74 to 94%, suggested appraisal $10,748 to $11,169. The app says the evidence is thin and offers a 1-minute scan. After the demo reading: **81 to 87%, $10,727 to $11,006**.

## 3. Where the battery data comes from, at almost no cost

Each step is needed only when the one before it is not enough.

1. **An estimate from age, miles and pack size.** Free, for every car with a year and an odometer reading.
2. **The dealer's own Tekion history.** Battery readings from past service visits, imported from Tekion. Free, because the dealer already has it.
3. **A 1-minute scan at the trade-in.** When the evidence is thin, the appraisal desk shows "Take a 1-minute scan now". A technician types or photographs the reading. A charge level is refused as health: 80% charged is not 80% healthy.
4. **A paid independent test, only when it would change the outcome.** The dashboard ranks cars by how much one reading would firm up the car's next route, so the dealer pays for tests only where they matter.
5. **Carmaker and connected-car data, later.** Not built yet; it needs agreements with carmakers or a data provider.

## 4. Architecture

```mermaid
flowchart LR
  A["Tekion live events<br/>(signed webhooks)"] --> C{"Checks: signature,<br/>duplicates, VIN,<br/>units, ranges"}
  B["Tekion history import<br/>(CSV or Parquet export)"] --> C
  S["1-minute scan<br/>(technician)"] --> C
  C -->|bad rows, with a reason| X["Held back"]
  C --> D[("App database<br/>PostgreSQL")]
  C --> Q[("Clean Parquet<br/>in a bucket")]
  D --> H["Model H<br/>battery health"]
  Q --> H
  H --> L["Model L<br/>remaining life"]
  L --> P["Pricing rule<br/>(Model P once it has data)"]
  P --> G["AI agent drafts<br/>the explanation"]
  G --> M{"Manager approves<br/>or overrides"}
  M --> O["Outbox back to Tekion"]
  M --> R["Buyer report<br/>QR and PDF"]
  T["Later battery tests"] --> N["Learn: train a challenger"]
  N --> V{"Selection rule"}
  V -->|every check passes| H
  V -->|any check fails| K["Keep current model"]
```

- **Checks** drop customer names and phone numbers, fix km and mile mix-ups, remove duplicates, and hold back bad rows with a reason. The same file never counts twice.
- **The AI agent** (LangGraph) runs the models and drafts an explanation, then stops until a manager decides. No number comes from a language model. Without an AI service it uses a template.
- **The outbox** prepares each approved appraisal as a versioned record. Posting starts when Tekion partner keys are added.
- **The selection rule** promotes a challenger only if every check passes: average error at least 5% lower, the improvement's 95% interval excludes zero, the range is no wider, and coverage is no lower overall or in any large age group. Code: [`ml/metrics.py`](apps/api/app/ml/metrics.py).

## 5. Screenshots

Taken from the local demo on the demo date, 17 Dec 2026. All data shown is synthetic, except the learning curve, which uses real held-out cars.

**Dashboard: which batteries to test next, and where each pack goes next.**

![Dashboard](docs/images/dashboard.jpg)

**Vehicle page with the appraisal desk (EV-2505 before the scan).**

![Vehicle page with the appraisal desk](docs/images/vehicle.jpg)

**Tekion data integration, after importing the synthetic 50,000-row sample export.**

![Tekion data integration: what the model found](docs/images/tekion-data.jpg)

**Buyer report, opened from a QR code. No internal prices, and the VIN is masked.**

![Buyer report](docs/images/buyer-report.jpg)

**Technology page: more real training cars, steadier estimates.**

![Learning curve on 549 real held-out cars](docs/images/learning-curve.jpg)

## 6. Pages and roles

| Role | Sees | Can do |
|---|---|---|
| **Used-car manager** | Dashboard, Vehicles, Reports, Circularity, Sources, Technology, Tekion data integration | Full appraisal desk, accept or override offers (overrides need a reason), publish and revoke buyer reports, import Tekion data |
| **Service technician** | The same pages without prices, and without Tekion data integration | Add and confirm battery readings, by hand or from a photo |
| **Sales associate** | The same pages, read only, without prices or Tekion data integration | Show published buyer reports. Never sees internal pricing, override reasons or attachments |

Privacy is enforced on the server, not only hidden in the page. Buyer reports are fixed snapshots with a masked VIN.

## 7. Models and honest accuracy

**Model H, battery health.** Trained on 2,742 real used EVs from Czechia, Slovakia and Poland, each with an independent battery test. 549 cars were kept aside and used only for scoring:

| On 549 real cars the model never saw | Average error | True health inside the 80% range |
|---|---|---|
| Fleet average, for comparison | 3.75 points | 90%, with a range twice as wide |
| **Model H, no reading** | **2.22 points** | 81% |
| **Model H plus the car's own reading** | **1.69 points** | 77% |

More real training cars help, then level off: average error goes from 2.37 points with 50 cars to 2.22 with 1,645, and is nearly flat after 500 (the learning curve above).

**Model L, remaining life.** A Bayesian forecast. Tested on only 9 real cars with repeat capacity tests (RWTH Aachen): average error 4.38 points, and 4 of 9 hidden tests fell inside the 80% range, so its ranges may be too narrow. A challenger with a lower error had a wider range and an improvement interval that includes zero, so it did not pass the selection rule.

**Model P, trade-in price.** Needs 300 measured trade-ins and has 0, so it is not fitted. Offers use the visible pricing rule instead.

**Learn step (synthetic).** On 300 synthetic Tekion trade-ins with a later battery test, a challenger cut the average error from 2.65 to 2.27 points on 93 held-out synthetic cars. Its range was wider, so the rule kept the current model. Synthetic data tests the pipeline only; it says nothing about accuracy on real cars.

Simple models stay unless a complex one proves better: gradient boosting, LightGBM, hierarchical Bayesian and hybrid models were tried and none passed. Full results, including every model that lost: [docs/models.md](docs/models.md).

**Sustainability.** On the synthetic 38-car demo fleet, 134 to 262 tonnes of CO₂e of manufacturing footprint stays in use (a footprint kept in use, not avoided emissions), and about 1.18 MWh of second-life supply is forecast by 2036.

## 8. Tech stack

| Layer | Built with |
|---|---|
| Web app | React 19, TypeScript, Vite, TanStack Query, Recharts |
| API | Python, FastAPI, SQLAlchemy |
| Models | Trained offline, shipped as JSON, run in plain Python |
| History import | DuckDB reads CSV and Parquet exports; clean rows are kept as Parquet in an S3-compatible bucket (Backblaze B2 or MinIO), or a local folder on the laptop |
| AI agent | LangGraph, with a required manager approval step |
| Photo reading | Tesseract.js and ZXing in the browser |
| Data and hosting | PostgreSQL (Neon) and Vercel; local PostgreSQL in Docker, or SQLite, for development |
| Public data | NHTSA VIN decoding and recalls, EPA vehicle records |

On the laptop, the synthetic 50,000-row export takes about 4 seconds from click to report, and one million rows about 10 to 22 seconds.

## 9. Run it locally

The stage demo runs on local PostgreSQL in Docker, with history import and the learn step on. Full steps, expected figures and what to do if something breaks: **[docs/finals/LOCAL_DEMO.md](docs/finals/LOCAL_DEMO.md)**.

```sh
./scripts/demo_local.sh setup   # once: fresh local database and sample files
./scripts/demo_local.sh start   # API and web app; open http://localhost:5173
./scripts/demo_local.sh reset   # back to the starting data, while it runs
```

To stop, press Ctrl+C in the window where `start` runs. `./scripts/demo_local.sh check` shows whether everything is up.

For development without Docker: [docs/development.md](docs/development.md). Tests: `.venv/bin/python -m pytest apps/api/tests -q` and `npm run test:e2e`. On 18 Dec 2026: 612 backend tests passed and 93 skipped on SQLite, 688 passed on PostgreSQL, and 30 browser tests passed.

## 10. Limits and what's next

**Limits today**

- Remaining life is checked on only 9 real cars, and its ranges may be too narrow.
- The health training data is European and has no make or model. US testing needs 200 independent battery tests and has 0 so far.
- The trade-in price model has no real trade-ins yet, so offers use a visible rule.
- The Tekion connection is built and tested only against our own synthetic sandbox. A live connection needs Tekion partner approval and keys.
- No outside security test yet, and production sign-in is still to come.

**Next**

1. A pilot dealer in shadow mode: VoltVault computes offers next to the dealer's own and sends nothing.
2. Tekion partner access, to replace the sandbox with live events and real posting.
3. More repeat battery tests, to check remaining life on more than 9 cars.
4. Carmaker and connected-car data as an extra source.

## More detail

| Read | For |
|---|---|
| [docs/models.md](docs/models.md) | Training data, test results and limits |
| [docs/TECH_PLAN.md](docs/TECH_PLAN.md) | The technical plan and its rules |
| [docs/finals/LOCAL_DEMO.md](docs/finals/LOCAL_DEMO.md) | Running the stage demo |
| [docs/data-platform.md](docs/data-platform.md), [docs/integration-boundaries.md](docs/integration-boundaries.md) | How Tekion data comes in and goes back |
| [docs/semifinal/DEPLOY.md](docs/semifinal/DEPLOY.md) | Vercel and Neon deployment |
| [docs/security/README.md](docs/security/README.md) | Security scans |

**Data credit:** Zuvala, Bucsuhazy, Kadula and Dedek (2026), *State of Health of used EVs in Czechia, Slovakia and Poland*, [Zenodo](https://doi.org/10.5281/zenodo.22643868), CC BY 4.0. Repeat capacity tests: RWTH Aachen, CC BY 4.0. Other sources and licences: [docs/data-licences.md](docs/data-licences.md).
