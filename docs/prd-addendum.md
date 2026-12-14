# PRD addendum: changes since PRD v1.0 (Nov 17, 2026)

PRD v1.0 used the earlier working name Battery Timeline. The product is VoltVault.

The PRD PDF in the repository root describes the build at commit `2ab252f`. This addendum records what has changed since, so the PDF and the running app can be read together. Where the two disagree, this file and the README describe the current app.

## Name and positioning

The product is now **VoltVault**. It answers Theme 4's **EV Trade-In Battery Health Estimator** problem statement ("a tool that estimates a trade-in EV's battery health and remaining life from available diagnostic and service history data, to support fairer trade-in valuation and resale pricing"). Positioning is unchanged: an independent Tek-Qubit hackathon concept with no Tekion endorsement and no Tekion wordmark. Tekion integration is through DMS report exports, with an APC connector that activates only with partner credentials.

## Changed decisions

| PRD v1.0 said | Now | Why |
|---|---|---|
| The app opens on the EV work queue, "not an executive dashboard or chatbot" (§02, §11) | Staff land on a role dashboard. It opens with the fleet recommendations (which battery to test next, circularity, second-life supply), followed by the queue-style vehicle table. An assistant button sits bottom right. | Recommendations that change what a technician does next belong on the first screen. The queue is one click away and unchanged. |
| Voice, assistant and independent-test tasks deferred (§09) | Assistant and voice input are implemented. The assistant may only quote figures the app passes it (role-filtered), and it is optional: without a model endpoint, everything else still works. | Built as a stretch, with the PRD's rule kept: no number comes from a language model. |
| Battery adjustment: flat dollars per point against a 90% reference (§27) | Default policy `demo-v2` prices the difference between this pack's forecast health in 3 years and a typical car of the same age and mileage, at pack kWh × $/kWh (BNEF 2025 average $108/kWh). Dealer policies saved earlier keep the flat formula until a pack cost is set. | A starting appraisal already assumes a typical battery for the car's age, so only the deviation should move the offer. It is also scaled by pack size, rather than being the same for a 65 kWh and a 91 kWh pack. |
| Remaining life from the gated observed trend only (§20–23) | Kept, and joined by a Bayesian forecast with an 80% range. Its prior is the health model trained on real used EVs (Geotab fleet average as the fallback), updated by confirmed readings. The forecast drives pricing and circularity. | It gives an honest answer with few readings: the model's estimate with a wide range rather than "insufficient evidence". |

## Added

- **Circularity planner** (`/circularity`): route probabilities per pack, a value-of-information queue for which battery to test next, a second-life supply forecast and embodied manufacturing CO₂e (IVL 2019, 61–106 kg/kWh), stated as footprint kept in use, not as avoided emissions.
- **Forecast backtest** (Sources page, `GET /api/forecast/backtest`): a hold-out check of how often the 80% range contains a reading the model was not shown. On the synthetic fleet (38 vehicles, 27 packs with three or more reading dates, 14 Dec 2026 run): 85% coverage, 1.9-point mean error. This is a method check, not field validation.
- **Health model** (`health_model.py`, trained by `scripts/train_health_model.py`): estimates health from age, mileage and pack size, trained on 2,742 real used EVs (Zenodo 10.5281/zenodo.22643868, CC BY 4.0) with 549 held out. On those cars: 2.22-point error without a reading (fleet prior 3.75) and 1.69 with the car's BMS reading (previous 2.10). Linear beat gradient boosting under a pre-set selection rule. Mondrian conformal ranges, plus a learned BMS bias and noise (Optimized Kalman Filter objective). It is the forecast's per-car prior; Geotab is the fallback.
- **Market calibration**: the value of a health point fitted from the dealer's own closed EV deals (at least 30, 80% range excluding zero); otherwise the policy rate stays.
- **Tekion connection**: inventory and closed-deal imports from DMS exports, a "Send to Tekion" appraisal outbox, and an APC push that runs only when all `TEKION_APC_*` settings are present.
- **Reports analytics**: live-report coverage of inventory, out-of-date and expiring reports, coverage by make, evidence quality, a filterable register and CSV export.
- **Semifinal demo fleet**: 12 additive synthetic vehicles (`sf-` ids) so the fleet shows every route, the test-next queue, a borderline pack, an intake-only baseline and a Tekion-imported car. Landing-page route figures are read live from `GET /api/public/demo-highlights`.
- **Browser-side open-source models**: Tesseract.js OCR, ZXing VIN barcodes, Whisper voice input, MiniLM help search. An optional local Qwen3-VL reads diagnostic screens.

## Verification now

- 138 backend tests (14 Dec 2026 run), now also covering the demo fleet outcomes, the public demo highlights and the landing-page figures in `facts.ts`.
- 9 browser journeys passing and 1 skipped (photo OCR needs a local OCR provider), including axe WCAG A/AA scans at desktop and mobile widths.
- Production build and typecheck passing.

## Still open

- Calibration of the starting value itself (the battery-point value can now be calibrated from dealer sales); a dealer pilot is still the only way to measure business benefit (PRD §10 unchanged).
- The real-world check uses European cars without make or model; a US, per-model dataset would tighten it.
- Real-phone, screen-reader and second-machine checks (`docs/remaining-5-percent.md`).
- Live Tekion APC delivery requires partner approval and a signed API agreement. The connector is built; endpoint paths and credentials come from Tekion's partner documentation and are not assumed.
