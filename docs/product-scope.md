# VoltVault: implemented scope

Independent Tek-Qubit hackathon concept for Theme 4, **EV Trade-In Battery Health Estimator**: estimate a trade-in EV's battery health and remaining life from diagnostic and service history data, for fairer trade-in valuation and resale pricing. Not affiliated with or endorsed by Tekion.

The working loop: service capture → pack-aware evidence history → health range and forecast → battery-aware offer → dealer-issued buyer report → next-life plan for the pack.

## Delivered

- **Battery health.** A health model trained on real used EVs with independent battery tests (`health_model.py`, Zenodo 10.5281/zenodo.22643868) estimates health from age, mileage and pack size with an 80% Mondrian conformal range. Confirmed readings update it; dashboard (BMS) readings are corrected for the bias and noise learned from the same data. Charge level is never accepted as health.
- **Remaining life.** A closed-form Bayesian forecast (`forecast.py`) uses the health model as each car's prior, updates with every confirmed reading, and projects when the pack reaches 80% and 70%. The Geotab fleet average is the fallback for replaced packs or unknown mileage. A hold-out backtest runs on the dealer's own records.
- **Fair trade-in price.** The battery adjustment is (this pack's forecast health in 3 years minus a typical car of the same age and mileage) × the value of one point: pack kWh × $/kWh by default, or a value calibrated by OLS on the dealer's own EV sales once that fit's 80% range excludes zero. The dealer policy caps it. Managers accept or override with a reason; decisions are immutable.
- **Sustainability.** The circularity planner (`circularity.py`) gives each pack's probability of retail, retail with disclosure or a second-life route, ranks which battery to test next by the value of one more reading, forecasts second-life supply (MWh) and sizes embodied manufacturing CO₂e kept in use. It recommends; people decide.
- **Evidence capture.** Manual entry, browser OCR (Tesseract.js), optional AI screen reading (an open vision model when configured), VIN barcode scan (ZXing), acquisition baselines, corrections and exclusions with audit history.
- **Buyer reports.** Draft, published, revoked and expired states; allow-listed immutable snapshots with a masked VIN, QR code and PDF. Internal pricing, override reasons, technician identities and attachments are excluded.
- **Tekion connection.** Inventory and closed-deal imports from DMS CSV exports, and an appraisal outbox with a versioned JSON payload. Posting to Tekion's Automotive Partner Cloud runs only with partner credentials, which this demo does not have.
- **Assistant and voice.** A help assistant that quotes only figures the app computed (role-filtered), with browser-side MiniLM search and Whisper voice input. Optional chat model.
- **Deployment.** Vercel (SPA + Python function) with PostgreSQL via `DATABASE_URL`, photos stored in the database, signed-cookie sessions, an admin reset for rehearsals and a deployment smoke check. See [semifinal/DEPLOY.md](semifinal/DEPLOY.md).

## Demo data

All demo vehicles are synthetic (Northline Motors). The fleet is seeded additively: 24 base vehicles, two warranty examples, and the semifinal examples in `store.SEMIFINAL_EXAMPLES` (older Leafs, a 2019 Bolt, a Kia EV6, thin-evidence, borderline, intake-only and Tekion-imported cases) so every route, the test-next queue and the second-life pipeline show up. Pack capacities are added only with a published source (`circularity.SOURCES`).

## Limits

- The health model's data is European resale cars without make or model, mostly under 8 years and 160,000 km. Estimates outside that range are flagged.
- A dealer pilot is the only way to measure business benefit; the starting appraisal value itself is not calibrated.
- Real-phone, screen-reader and second-machine checks need people and devices.
- Live Tekion APC delivery needs partner approval.

Excluded: lease forecasts, a general pricing engine, connected-car accounts, hardware diagnostics, F&I, cross-dealer sharing, marketplaces, battery-passport claims, autonomous disposition and paid partner orders.

## Architecture

Dealer-scoped JSON aggregates with explicit migrations and typed contracts, plus dedicated token and rate-limit tables. SQLite locally, PostgreSQL in production; mutations serialize through one advisory lock. All engines are pure Python with no numeric dependencies. React 19 + Vite frontend with scoped CSS. No private Tekion design system, font, endpoint or certification is claimed.
