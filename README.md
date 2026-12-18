# VoltVault

**Know the battery before you price the car.** VoltVault turns a trade-in EV's service history into a battery health range, a remaining-life forecast and a fairer offer that a manager approves.

**[Open the live demo](https://volt-vault-tekion.vercel.app)** · [How the technology works](https://volt-vault-tekion.vercel.app/technology) · [Four-minute demo script](docs/demo-script.md)

Team Let's Crack It! (IGDTUW): Sneha Roychowdhury and Vamika Mendiratta. Tekion Tek-Qubit: Women of Impact 2026, Theme 4 (Sustainability: Green Tech for Automotive Retail).

![VoltVault dashboard: which batteries to test next, and where every pack goes next](docs/images/dashboard.jpg)

*An independent hackathon project, not affiliated with or endorsed by Tekion. The demo dealership, its 38 vehicles and its VINs are synthetic.*

## The problem

Two used EVs of the same model, year and mileage can have very different batteries. At the trade-in desk they often look identical, so the battery is ignored, guessed, or judged from one number on a dashboard.

- **The seller** with a healthy battery is underpaid.
- **The dealer** can overpay for a worn one.
- **The next buyer** has no proof either way.

The evidence often passes through the dealership already, during service visits. It just never reaches the appraisal.

## The brief, and our answer

> A tool that estimates a trade-in EV's battery health and remaining life from available diagnostic and service history data, to support fairer trade-in valuation and resale pricing.

| The brief asks for | What VoltVault gives the dealer | Code |
|---|---|---|
| **Battery health** | A health range, even with no reading, from a model trained on real used EVs. Each confirmed reading from the car sharpens it. | [`health_model.py`](apps/api/app/health_model.py), [`domain.py`](apps/api/app/domain.py) |
| **Remaining life** | When the pack is likely to reach 80% and 70% health, in years and miles, as a range. | [`forecast.py`](apps/api/app/forecast.py) |
| **Diagnostic and service history data** | Typed readings, photos of diagnostic screens and DMS exports, each dated, sourced and tied to the right battery pack. | [`adapters/`](apps/api/app/adapters) |
| **Fairer trade-in valuation** | A dollar adjustment for this battery compared with a typical one of the same age and mileage, and an offer range. | [`pricing.py`](apps/api/app/pricing.py) |
| **Resale pricing** | A battery report the next buyer opens from a QR code, with no internal prices in it. | [`main.py`](apps/api/app/main.py) |
| **Sustainability (Theme 4)** | The best next life for every pack: retail, retail with disclosure, or second life. | [`circularity.py`](apps/api/app/circularity.py) |

## How it works in a dealership

| Step | Who | What happens |
|---|---|---|
| 1. Capture | Service technician | Photographs or types the battery reading during a service visit, then confirms it. A charge level is refused as health: 80% charged is not 80% healthy. |
| 2. Appraise | Used-car manager | Sees health, forecast and the battery adjustment, then accepts or overrides the offer. Overrides need a reason. |
| 3. Sell | Sales and buyer | Share a fixed battery report by QR code or PDF. Sales and buyers never see internal pricing. |
| 4. Plan | Used-car manager | Sees which battery to test next and which packs are heading for second life. |

### One car, start to finish

EV-2501 is a synthetic 2019 Nissan Leaf with 75,200 miles and four readings. These are the app's figures on the demo date, 17 Dec 2026.

| Question | Answer |
|---|---|
| How healthy is it? | **69 to 75%** from its own readings. Combined with the health model: 73.3%, likely 71 to 76% |
| How long will it last? | Already below 80%. Reaches 70% in about **1 year** (4 to 22 months) |
| How does it compare? | Forecast at 63.3% in 3 years, against 83.7% for a typical car of its age and mileage |
| What is that worth? | **-$1,500**, the dealer's cap. Without the cap it would be about -$3,350: lost capacity at $43 a point, plus a near-certain drop below 70% with no verified warranty |
| What should we offer? | **$8,300**, from a $9,800 starting appraisal |
| What happens to the pack? | Plan a second-life route |

![One vehicle: health from readings on the left, the offer on the right](docs/images/vehicle.jpg)

## Why the numbers can be trusted

The health model is built on 2,742 real used EVs from Czechia, Slovakia and Poland, each with an independent battery test. We kept 549 of them aside and scored the model only on those:

| On 549 cars the model never saw | Average error | True health inside the 80% range |
|---|---|---|
| Fleet average, for comparison | 3.75 points | 90%, with a range twice as wide |
| **Health model, no reading** | **2.22 points** | 81% |
| **Health model plus the car's own reading** | **1.69 points** | 77% |

- **Simple models win unless a complex one proves better.** Gradient boosting, LightGBM, hierarchical Bayesian and hybrid models were tested against a [rule set in advance](docs/TECH_PLAN.md). None passed, so the simpler model stays.
- **No number comes from a language model.** The AI appraisal agent (LangGraph) runs the models, drafts an explanation, then stops until a manager decides. If no AI service is connected, it uses a template.
- **Every calculated figure explains itself.** "How?" buttons show the meaning, the method, the data and the limits.

**What we don't know yet**

- Remaining life has been tested on only 9 real cars with repeat tests. Average error was 4.38 points and 4 of 9 results fell inside the 80% range, so its ranges may be too narrow. A newer model had a higher error (5.43), so we did not switch.
- The training data is European and has no make or model. US testing needs 200 independent or measured battery tests and has 0 so far. The car's own BMS value does not count.
- The trade-in price model needs 300 measured trade-ins and has 0, so offers use the visible pricing rule above.

Full results, including every model that lost: [docs/models.md](docs/models.md).

## Where it fits with Tekion

VoltVault is designed to sit between the service lane and the appraisal desk, so a reading taken in service is ready when the car is traded in.

| Connection | Status |
|---|---|
| Import inventory and closed-deal reports exported from the DMS | **Works today** (CSV) |
| Build each approved appraisal as a versioned record, ready to send | **Works today**; it waits in an outbox |
| Receive signed events and send appraisals with safe retries | **Built, and tested on our own synthetic sandbox** |
| Live connection to Tekion's Automotive Partner Cloud | **Needs partner approval and credentials** |

Each dealer's data stays separate, customer contact details are dropped on the way in, and a manager can switch the connection off at any time. No Tekion endpoint or private format has been guessed. Details: [docs/data-platform.md](docs/data-platform.md) and [docs/integration-boundaries.md](docs/integration-boundaries.md).

## Sustainability

Making a battery has a large carbon cost, so the greenest pack is often the one already built. VoltVault helps a dealer keep good packs on the road and plan early for worn ones.

On the synthetic 38-car demo fleet:

- **3 packs** are routed to second life now.
- **134 to 262 tonnes of CO₂e** of manufacturing footprint stays in use. This is a footprint kept in use, not a claim of avoided emissions.
- **About 1.18 MWh** of second-life supply is forecast by 2036, so a dealer can line up storage and recycling partners early.

![Circularity planner: next-life routes and second-life supply](docs/images/circularity.jpg)

## Architecture

```mermaid
flowchart LR
  A[Technician: photo or typed reading] --> C[Confirmed readings, tied to one pack]
  B[DMS exports] --> C
  C --> H[Battery health range]
  H --> L[Remaining-life forecast]
  L --> P[Battery adjustment and offer range]
  L --> S[Next-life plan]
  P --> M{Manager decides}
  M --> R[Buyer report: QR and PDF]
  M --> T[Tekion outbox]
```

| Layer | Built with |
|---|---|
| Web app | React 19, TypeScript, Vite, TanStack Query, Recharts |
| API | Python, FastAPI, SQLAlchemy |
| Models | Trained offline, shipped as JSON and run in plain Python |
| Agent | LangGraph, with a required human approval step |
| Photo reading | Tesseract.js and ZXing in the browser; optional Qwen3-VL |
| Data and hosting | PostgreSQL (Neon) and Vercel; SQLite for local use |
| Public data | NHTSA VIN decoding and recalls, EPA vehicle records |

**Privacy:** the server removes internal prices, override reasons and attachments before sales sees a record. Buyer reports are fixed snapshots with a masked VIN.

**Quality:** 580 backend and 28 browser tests passed on 17 Dec 2026, including automated accessibility checks. Another 93 backend tests were skipped on that machine because they need PostgreSQL or other services; GitHub Actions runs the PostgreSQL ones. Security scans are in [docs/security](docs/security/README.md); an outside penetration test has not been done.

## Run it locally

Python 3.13 and Node 22 are the tested versions.

```sh
python3 -m venv .venv
.venv/bin/pip install -r apps/api/requirements.lock
npm ci
./scripts/start.sh
```

Open **http://localhost:5173** and sign in as a technician, manager or sales person. No API key is needed.

To run the tests:

```sh
.venv/bin/pip install -r apps/api/requirements-dev.txt
npx playwright install chromium
.venv/bin/python -m pytest apps/api/tests -q
npm run test:e2e
```

## What comes next

1. **More repeat battery tests**, so the remaining-life forecast can be checked on more than 9 cars.
2. **A pilot dealer running in shadow mode:** VoltVault computes offers and compares them with the dealer's own, and sends nothing.
3. **Tekion partner access**, to replace file exports with a live connection.
4. **Production sign-in and an outside security test** before any real customer data.

## More detail

| Read | For |
|---|---|
| [docs/models.md](docs/models.md) | Training data, test results and limits |
| [docs/TECH_PLAN.md](docs/TECH_PLAN.md) | The full technical plan and its rules |
| [docs/development.md](docs/development.md) | Configuration, testing, PostgreSQL and phone setup |
| [docs/semifinal/DEPLOY.md](docs/semifinal/DEPLOY.md) | Vercel and Neon deployment |
| [docs/scale.md](docs/scale.md) | Growing beyond one dealer |

**Data credit:** Zuvala, Bucsuhazy, Kadula and Dedek (2026), *State of Health of used EVs in Czechia, Slovakia and Poland*, [Zenodo](https://doi.org/10.5281/zenodo.22643868), CC BY 4.0. Other sources and licences: [docs/data-licences.md](docs/data-licences.md).
