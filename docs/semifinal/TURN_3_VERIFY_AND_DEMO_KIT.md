# Turn 3: harden, speed up, verify on production, demo kit (P1)

Read `CLAUDE.md`. Turns 1 and 2 must be on `semifinal`.

## Why

The jury will open the production URL, probably on a laptop, and scan a QR code on a phone. The first load ships several chunks over 500 kB (charts, transformers.js, the main bundle). Serverless cold starts add delay. The Playwright suite has not been run since the deploy and seed changes. We also need a clean, rehearsed demo path with a fallback.

## Tasks

### 3.1 Faster first load

- Split by route with `React.lazy` and `Suspense`. Load the Landing page, Login and app shell first.
- Lazy-load the pages that need Recharts, transformers.js, Tesseract.js or ZXing: Dashboard charts, Circularity, Reports analytics, vehicle Detail charts, Capture readers, TechPlan and the Assistant panel. The Assistant FAB stays; its panel loads on first open.
- Keep `manualChunks` for recharts and icons, and check that transformers.js and tesseract.js only load on use.
- Record before and after sizes of the initial JS in PROGRESS.md (gzip, from the Vite build output). The goal is a landing page that needs no chart or AI chunk.

### 3.2 Cold start and failure behaviour

- The frontend `api()` retries once, after about 800 ms, on 502, 503 and 504 for GET requests only. POST stays single-shot; capture and decisions already handle retries with idempotency and operation ids.
- The landing page calls `/api/health` in the background, which warms the function before "Launch demo" is clicked.
- With AI not configured or failing:
  - the Assistant uses the help guide,
  - Capture shows only the in-browser reader,
  - the dashboard copilot still renders from the planner.
  Verify all three by unsetting `AI_*` locally.
- Public report URLs (`/r/:token`) for expired, revoked or unknown tokens show the friendly message and never a blank page.

### 3.3 Full verification

- pytest on SQLite, plus PostgreSQL if available. Ruff, typecheck, build and format check.
- Playwright Chromium: the full suite, including the axe scans. Update selectors and text that changed in Turn 2 without weakening assertions.
- Add one journey, `tests/semifinal.spec.ts`:
  - The manager dashboard shows 3 "Test these next" items.
  - The Circularity page lists a second-life pack.
  - A technician captures a reading on the top measure-next vehicle, and the queue updates.
  - The manager publishes a report; the public page loads, and the PDF link contains the base URL.
- WebKit: `PLAYWRIGHT_BROWSER=webkit npm run test:e2e -- tests/mobile-browser.spec.ts`
- Set the test count in `apps/web/src/facts.ts` from the actual pytest and Playwright results.
- Push to `origin semifinal`. Run `scripts/smoke_deploy.py <preview-url> --write --reset` if the preview is reachable; if Deployment Protection blocks it, note that for the team.
- Write in PROGRESS.md the exact merge step for the team: merge `semifinal` into `main`, wait for the production deploy, run `smoke_deploy.py https://volt-vault-tekion.vercel.app --write --reset`.

### 3.3a Visual pass

Run the app against the Turn 2 seed and screenshot every page at 1440, 768 and 390 px:

- Landing, Login, three dashboards, Vehicles, a second-life vehicle, Capture, Reports, Report preview, Public report, Circularity, Sources, Technology.

Fix overflow, clipped labels, empty cards and contrast issues. Save the final set in `docs/semifinal/screens/` and list any issue you chose not to fix.

### 3.4 Demo kit

Rewrite `docs/demo-script.md` for the semifinal: 4 minutes, with exact stock numbers from the Turn 2 seed.

1. **0:00 Landing (20 s).** The problem: same EV, same age, different battery. Launch demo.
2. **0:20 Technician (60 s).** Open the dashboard copilot and take the top "Test these next" pack.
   - Scan the VIN from a photo, upload `data/seed/sample-charge.png`, read it in the browser, and show it rejected as charge, not health.
   - Upload `sample-health.png`, review, confirm. The queue drops that pack.
3. **1:20 Manager (90 s).** Open the vehicle.
   - Show the health range, then the Bayesian forecast ("Age and mileage alone predicted X"), then the remaining life.
   - Show the battery adjustment with "How?", accept, then Send to Tekion and point to the outbox.
4. **2:50 Buyer (40 s).** Publish the report and scan the QR on a phone: masked VIN, no internal price, PDF.
5. **3:30 Sustainability (30 s).** On the Circularity page: second-life MWh pipeline, embodied CO₂e kept in use, "the model recommends, people decide".

Add `docs/semifinal/DEMO_DAY_CHECKLIST.md`:

- **T-60 min:** run `smoke_deploy.py` against production without `--write`, then `reset_remote.py`, then open the landing page to warm it. Check that `/api/health` shows `persistent: true` and the right commit. Charge the phone and test a QR scan.
- **Fallback A:** a local run with `./scripts/start.sh` on the laptop. Note that QR codes need `PUBLIC_BASE_URL` set to the laptop's LAN address and the phone on the same network.
- **Fallback B:** a recorded screen video of the full script, which the team records after this turn.
- **Fallback C:** the screenshots in `docs/semifinal/screens/`.
- **Pre-made answers** to likely jury questions, each one or two lines with the file that proves it:
  - Accuracy on real cars.
  - Why not a black-box model.
  - How it plugs into Tekion (exports today, APC after partner approval).
  - What stops a charge-level photo being recorded as health.
  - Privacy between roles.
  - What is roadmap vs shipped (point to the Technology page chips).

## Acceptance

- [ ] All suites pass, with real counts recorded in PROGRESS.md and `facts.ts`.
- [ ] The initial JS for the landing page is smaller, with numbers recorded.
- [ ] The screenshot set exists; issues are fixed or listed.
- [ ] The demo script and checklist are written with real stock numbers.
- [ ] Pushed to `origin semifinal`; the PROGRESS.md "Needs the team" list is up to date.

Stop after this turn and report.
