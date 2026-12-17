# The Battery Network

> **Since 18 Dec 2026 dealer sharing is not part of the product.** After Vamika's review the Network page, its menu item and the two cards on the appraisal desk were taken out. `FEATURE_BATTERY_LEDGER` and `FEATURE_COHORT_MODEL` stay off, and turning them on shows nothing in the app. The code, tables and tests are kept. Data Drop is now "History import" on the Tekion data integration page. The real-cars learning curve is on the Technology page. To bring the page back, add a route to `network/BatteryNetwork.tsx` and put `VehicleNetwork` back in `staff.tsx`.

A battery reading taken at one rooftop helps the next rooftop in the dealer group that sees the car.

It has three parts. Each has its own switch, and all three are off by default.

| Part | What it does | Flag |
| --- | --- | --- |
| Bulk connector | Loads a dealer's whole Tekion service export and checks every row | `FEATURE_BULK_CONNECTOR` |
| Shared ledger | Readings follow a car to other rooftops in the dealer group (consented) | `FEATURE_BATTERY_LEDGER` |
| Cohort model | Learns how each make, model, year and pack fades | `FEATURE_COHORT_MODEL` |

```mermaid
flowchart LR
  E[Tekion export<br/>CSV or Parquet] -->|signed upload| B[(Bucket)]
  B --> F[Ingest function<br/>DuckDB checks]
  F -->|clean and rejected rows| B
  F -->|car state, new readings| P[(PostgreSQL<br/>per dealer)]
  F -->|readings of sharing rooftops<br/>hashed VIN| L[(Shared ledger)]
  L --> C[Cohort model<br/>trained offline]
  C -->|JSON file| A[Main API]
  P --> A
  L --> A
  A --> D[Appraisal desk<br/>Network estimate, other rooftops' readings]
```

## What the judges asked

| Question | Answer |
| --- | --- |
| EVs rarely come in for service | In the synthetic network 60.6% of a dealer's EVs have a reading there and 66.1% have one at any sharing rooftop. With no reading at all, the estimate starts from similar cars |
| Dashboards show charge, not health | A charge value is held when its label says so, or when it climbs within a day. Charge typed as health with no other clue is missed: 160 of 1,100 in the test file |
| How Tekion data gets in | One export file for the history. Live events use the existing Tekion data integration |
| Big data | 1,000,000 rows in 17.6 to 27.0 s on a laptop, see [SCALE.md](SCALE.md) |
| Dealer time | One file, no typing |
| Cold start | Similar cars first, then the make, then the model trained on real cars |
| Garbage in | Every row is checked. Bad rows are held with a reason, and a dealer whose rows are mostly bad is held whole |
| Fade is not a straight line | We tested a square-root curve on real cars. It did not pass our rule, so the line stays |
| Is it accurate? | Real cars: 2.22 points average error on 549 cars kept out of training. More cars than about 500 barely lower it |

## What the real data does and does not show

Details and intervals are in [PROOFS.md](PROOFS.md).

- **More cars make the estimate steadier, not much sharper.** Error goes from 2.37 points with 50 training cars to 2.22 with 1,645. The worst of 20 draws goes from 2.85 to 2.29 at 500 cars.
- **Pooling is promising, not proven.** On nine real fleet cars, pooling has an error of 5.59 against 7.45 for each car's own line. The interval includes zero, and simply assuming no change did better (4.91).
- **The benefit of sharing between rooftops is shown on synthetic data only.** No public data set follows cars between dealers.

## Decisions

| Chosen | Instead of | Why |
| --- | --- | --- |
| DuckDB in its own function | pandas, Spark | One file fits one small machine, and SQL checks are easy to read. Keeps the main function small |
| Upload straight to a bucket | Upload through the API | Vercel refuses request bodies over 4.5 MB |
| Hold bad rows with a reason | Fix or drop them quietly | A person can check. Only clear unit mix-ups are fixed |
| Stop on renamed columns | Guess the new name | A wrong guess would poison every car in the file |
| Salted hash of the VIN | Plain VIN | The ledger holds no VIN, customer, price or dealer name |
| Sharing off until a manager turns it on | On by default | It is the dealer's data. Turning it off deletes what was shared |
| Partial pooling | One model for each car, or one for all | A car with no readings uses its group. A car with many uses its own |
| 30 cars before a group counts | Any group size | Small groups follow a few odd cars |
| Cohorts keep Model H's distance effect | Age only | Without it, cars with no reading came out worse than Model H in the synthetic check |
| Hold the visit that disagrees with the most others | Hold the visit after a jump | One wrong odometer used to get the good visits after it held |
| Let a surprisingly low health value through | Hold it | It may be charge, but it may be a pack that is really failing |
| Straight line | Square root of age | Failed rule 9 on real cars |
| Shown beside the estimate in use | Replacing it | It has not passed the selection rule on real cars |

## Limits

- The ledger shares between every dealer in the same database that agreed. It does not check that two dealers belong to the same group. Until it does, only put one dealer group in a database with the ledger on.
- The cohort model file was trained on synthetic dealers with made-up makes. Real cars have no group yet, so they use Model H, and the page says so.
- Agreeing to share in the ledger is not agreeing to model training. The trainer refuses real dealers' readings until that consent is collected through the existing training consent.
- Noise of a diagnostic tool (1.0 point) and a lab test (0.5) is assumed. Dashboard noise is learned from real cars.
- A hashed VIN is not anonymous to someone who has both the salt and the VIN. The salt stays in the server settings.
- The export's column names are our reading of a typical repair order export. The real ones need Tekion partner access.
- The ingest service is not hosted. It cannot share the website's Vercel project (`DEPLOY_CHECKLIST.md`), so Data Drop runs on a laptop.
- In demo mode an uploaded file may be 25 MB (our own samples may be larger), a dealer may send 60 files a day, and one address may start 10 loads a minute. Anyone can pick a role in the demo, and the bucket's free space is fixed.
- A bulk reading never becomes a tool report in the app, so it cannot move an offer.

## Turn it on locally

```
export FEATURE_BULK_CONNECTOR=on FEATURE_BATTERY_LEDGER=on FEATURE_COHORT_MODEL=on
export LEDGER_SALT=$(openssl rand -hex 32)
.venv-ml/bin/python -m scripts.synth.tekion_network --size 50k
.venv/bin/python -m scripts.synth.load_local --place data/synthetic/network_50k.csv.gz data/synthetic/network_50k.drift.csv
./scripts/start.sh
```

Sign in as the manager. History import is part 2 of the Tekion data integration page. Without bucket settings a local folder is used.

For production, see [DEPLOY_CHECKLIST.md](DEPLOY_CHECKLIST.md).
