# Demo day checklist (17 Dec 2026, morning IST)

The script is `docs/demo-script.md`. Production is https://volt-vault-tekion.vercel.app.

## T-60 minutes

1. Read-only smoke test against production (no `--write`, so nothing changes):
   `.venv/bin/python scripts/smoke_deploy.py https://volt-vault-tekion.vercel.app`
   Every row must pass.
2. Reset the demo data (needs `ADMIN_TOKEN`, the same value as on Vercel):
   `ADMIN_TOKEN=... .venv/bin/python scripts/reset_remote.py https://volt-vault-tekion.vercel.app`
3. Open https://volt-vault-tekion.vercel.app/api/health and check:
   - `"persistent": true`. If it says false, readings will not survive between requests: switch to Fallback A.
   - `"commit"` is the commit you merged to `main`.
   - `"as_of": "2026-12-17"`.
4. Open the landing page and click **Launch demo** once to warm the server.
5. Rehearse the technician step on EV-2505 only if you then reset again (step 2). One rehearsal also caches the Tesseract.js engine in the browser, which **Read in browser** downloads on first use.
6. On the laptop, have the three files from `data/seed/` ready in a folder you can reach from the file picker: `demo-ev2505-vin.png`, `demo-ev2505-charge.png` and `demo-ev2505-health.png`.
7. Charge the phone. Scan the QR on a published report once (the Reports page lists six) to check the camera, the network and that the link opens.
8. Close other tabs and notifications. Set browser zoom to 100%.

## Fallback A: run it on the laptop

If production is down or slow:

```sh
./scripts/start.sh
```

First check that `.env` has `ASSESSMENT_DATE=2026-12-17`. The code default is 16 Nov 2026, and the demo script's figures are for 17 Dec. `start.sh` reads `.env`, so set it there, not on the command line. Then reset (below) so the seed uses that clock. The app is on http://localhost:5173 with the same seed and demo clock as production. QR codes point at `PUBLIC_BASE_URL`; for a phone to open them, serve on the LAN and put the phone on the same Wi-Fi:

```sh
WEB_HOST=0.0.0.0 PUBLIC_BASE_URL=http://<laptop LAN IP>:5173 ./scripts/start.sh
```

Find the LAN IP with `ipconfig getifaddr en0` (macOS). Venue Wi-Fi often blocks device-to-device traffic; a phone hotspot that both devices join usually works. If the phone still cannot reach the laptop, open the public report on the laptop instead and show the masked VIN there.

To reset a local run, stop the app and run `set -a; . ./.env; set +a; .venv/bin/python -m scripts.reset --confirm-demo-reset` (loading `.env` first, so the reset uses the 17 Dec clock).

## Fallback B: recorded video

A screen recording of the full four-minute script, recorded by the team after Turn 3 (see "Needs the team" in `PROGRESS.md`). Keep it on the laptop's disk, not only in the cloud.

## Fallback C: screenshots

`docs/semifinal/screens/` has every page at 1440, 768 and 390 px wide (`<page>-<width>.jpg`), from `scripts/visual_pass.ts` on the demo seed.

## Answers to likely jury questions

**How accurate is it on real cars?**
On 549 real used EVs held out of training, the health model's average error is 2.22 points from age and mileage alone (a fleet average gets 3.75), and 1.69 points once the car's own dashboard reading is added. The 80% range contained the true value for 81% of held-out cars. Proof: `apps/api/app/data/health_model.json` (`test_results`), the Sources page, README.

**Why not a black-box model?**
We tried gradient boosting. It did not beat the linear model by 5% on both error and range width on held-out cars, so the simpler, monotonic model ships, and every number can be explained with a "How?" button. Proof: `selection_reason` in `health_model.json`; `scripts/train_health_model.py`.

**How does it plug into Tekion?**
Today: Tekion report exports come in as CSV, and accepted appraisals go to an outbox in Tekion's format. Live posting to Tekion APC needs partner credentials, which we do not have. We do not claim any Tekion endorsement. Proof: `apps/api/app/adapters/tekion.py`, `apps/api/tests/test_market_and_tekion.py`, Sources page Tekion card.

**What stops a charge-level photo being recorded as health?**
Readers (Tesseract.js in the browser, or a vision model) only transcribe. A rule accepts a health value only when the text says battery health, state of health or SOH; anything else is "could not confirm this is battery health". The server also refuses to save any reading whose type is not health. Proof: `apps/api/app/adapters/extraction.py` (`candidates`), `apps/api/app/main.py` (confirm returns "Charge percentage cannot be used as health"), `tests/workflow.spec.ts` (SOC guard).

**Who sees what?**
Sales never receives internal prices, override reasons or attachments; the server leaves them out, the screen does not just hide them. Buyer reports are fixed snapshots built from an allow-list with a masked VIN. Public endpoints return no internal IDs, prices or VINs. Proof: `apps/api/tests/test_workflow.py` (`test_full_workflow_and_privacy`), `apps/api/tests/test_ai.py` (`test_chat_never_shows_sales_the_internal_offer`), `apps/api/tests/test_demo_fleet.py` (public highlights allow-list).

**What is built and what is roadmap?**
The Technology page marks every piece **Shipped** (runs in the app today) or **Roadmap** (planned, not built), for example the nonlinear health model, per-model health, health from charging data and live vehicle data are roadmap. Proof: `apps/web/src/TechPlan.tsx`.

**Is the data real?**
The health model and the error figures come from real used-EV tests (2,742 cars, Czechia, Slovakia and Poland, published on Zenodo). The dealership, its 38 vehicles and VINs are synthetic, so no customer data is exposed. Proof: Sources page, "Demo dealership" card.

**Will it scale beyond one dealer?**
The pilot is one database, one API and one worker. Each scale tool is a configuration change we have run locally: Kafka or Redpanda for the queue, an Iceberg lakehouse, dbt (it rebuilt the clean tables identically to our Python worker on all 5 tables), Airflow, MLflow and an ONNX model service. Appraisal pages answered in p95 88 ms under load on PostgreSQL, against a 2 s target. Proof: `docs/scale.md`, `docs/semifinal/PLAN_COMPLETION.md`.

**Is it secure?**
Dependency scans are clean after this week's upgrades, static analysis found no high-severity issue after one fix, and an authenticated API fuzz found no crash or bypass. Every staff read of VIN-level data is logged, and webhooks are signed. An external pen test has not been done yet, and we say so. Proof: `docs/security/README.md`, `docs/security/pen-test-scope.md`.
