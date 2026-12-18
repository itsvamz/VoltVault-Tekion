# Semifinal demo: four minutes

Production: https://volt-vault-tekion.vercel.app. Reset it first (see `docs/semifinal/DEMO_DAY_CHECKLIST.md`). All inventory is synthetic. The demo clock is 17 Dec 2026 (`ASSESSMENT_DATE` in production, DEPLOY.md). Running locally, set `ASSESSMENT_DATE=2026-12-17` in `.env` (the code default is 16 Nov) and reset.

Every figure below was read from the app on the reset seed with the 17 Dec 2026 clock, on 17 Dec 2026 (`docs/semifinal/FINAL_FIGURES.md`). If the screen shows something different, the demo was not reset: say what the screen says, not what this page says.

Files to have open on the laptop (all in `data/seed/`):

- `demo-ev2505-vin.png`: a QR label with EV-2505's synthetic demo VIN.
- `demo-ev2505-charge.png`: a charge-level screen ("Battery: 80%").
- `demo-ev2505-health.png`: a health screen (84%, 16 Nov 2026, 48,820 mi).

Reading a photo in the browser downloads the Tesseract.js engine the first time, so the laptop needs internet. Run it once during the T-60 check so it is cached.

## 0:00 Landing (20 s)

- "Two used EVs, same model, same year, same mileage, can have very different batteries, and a trade-in desk usually cannot tell them apart. VoltVault estimates battery health from the service history a dealer already has, with an honest range, and turns it into a fairer offer."
- Point at the live route table and the test count on the landing page. Click **Launch demo**.

## 0:20 Technician (60 s)

1. Sign in as **Service technician**. On the dashboard, the **Test these next** tile lists three packs. The top one is **EV-2505, 2020 Leaf** ("+14 pts confidence, 33% may reroute"). Say: "The model ranks which car is worth a 10-minute diagnostic, by how much one reading would firm up where this pack goes next." Click its arrow.
2. **Verify the VIN:** **Scan from photo**, pick `demo-ev2505-vin.png`. It shows **Matches this vehicle**. The check-digit line says the demo VIN is not a standard VIN, which is true: demo VINs are synthetic on purpose.
3. **Upload photo**, pick `demo-ev2505-charge.png`, **Read in browser**. It says **We could not confirm this is battery health**. Say: "80% here is how full the battery is, not how healthy it is. The reader only transcribes; our rules decide what counts as health, so a charge screen never becomes a health reading."
4. Upload `demo-ev2505-health.png`, **Read in browser**. It fills **Battery health 84%**, 16 Nov 2026, 48,820 mi. Point at the image next to the fields: "The technician checks it against the original." **Confirm and add to Timeline**.
5. Back on the dashboard, **Test these next** now starts with **EV-2507** and **EV-2506**. EV-2505 drops to the bottom (+5 pts confidence, 17% may reroute): one reading answered most of the question.

## 1:20 Manager (90 s)

1. Sign out, sign in as **Used-car manager**, open **EV-2505** (Vehicles, or `/vehicles/sf-05`).
2. **Battery health from readings:** **81–87%** of reference capacity, moderate evidence, 2 reading dates over 389 days. "A range, not a fake-precise number."
3. **Battery forecast:** **85%, likely 82–88%**. "Age and mileage alone predicted 90.6% (86–95%)": that is the health model trained on 2,742 real used EVs. "This car's own readings now carry 77% of the weight; before the new reading it was 47%." **Reaches 80%** in about **2.5 years** (1.1–4.3). The **Projected usable life** card uses the same forecast: above 80% for **1.1 – 4.3 yrs** (9k – 33k mi). Its observed-trend line says the pack's own slope needs readings spanning at least 2 years: "Two readings 13 months apart are noise, not a trend, so the life comes from the forecast, which weighs them against what this car's age and mileage predict."
4. **Appraisal desk:** starting appraisal $11,200, **battery adjustment -$473 to -$194**, suggested **$10,727 – $11,006**. Click **How?** on the battery adjustment: two parts, each against a typical car of the same age and mileage: the capacity it will lose in three years, priced per health point, and the chance it needs a new pack without warranty cover ($0 for this car). The dealer's policy caps the total. Pricing uses a 90% range because money decisions care about the low tail; the health displays use 80%. Before the new reading the range was -$452 to -$31 and needed a review reason; the new reading narrowed it.
5. **Accept appraisal** (add a short reason if asked). Then **Send to Tekion**. Open **Sources**, scroll to the Tekion DMS card: the appraisal is in the outbox. "Exports work today; live posting to Tekion APC waits for partner credentials."

Optional if time allows: **EV-2501** (2019 Leaf) shows a worn pack routed to **Plan a second-life route** with 69–75% health. Its offer is one figure, **$8,300**, because the adjustment reaches the $1,500 policy cap.

## 2:50 Buyer (40 s)

1. On EV-2505, **Preview battery report**, then **Publish**.
2. Scan the QR with a phone. The buyer sees the health range and history, the VIN masked to the last six characters, and no internal price, override reason or attachment. Tap **Download PDF**.
3. "Each published version is fixed. A new reading means a new version, and the old link keeps showing what the buyer was given."

## 3:30 Sustainability (30 s)

Open **Circularity**.

- **3 packs** are routed to second life now (EV-2501, EV-2502 and EV-2512, all 2019 Leafs). The fleet keeps **2–2.26 MWh** of battery capacity on the road and **134–262 t CO₂e** of manufacturing footprint in use.
- The second-life supply forecast reaches **about 1.20 MWh (1.02–1.38)** by 2036: "a dealer group can line up storage and recycling partners before the packs arrive."
- Close: "The model recommends; people decide. Every number has a How? button and a source."

## Other stock numbers worth knowing

| Stock | Car | What it shows |
|---|---|---|
| EV-2501, EV-2502, EV-2512 | 2019 Nissan Leaf | Worn packs, second-life route |
| EV-2503 | 2020 Nissan Leaf | Retail with battery disclosure |
| EV-2504 | 2019 Chevrolet Bolt EV | Older Bolt, healthy |
| EV-2505, EV-2506, EV-2507 | 2020 Leaf, 2020 Leaf, 2021 Bolt EV | Thin evidence, test next |
| EV-2508 | 2021 Chevrolet Bolt EV | Borderline |
| EV-2509 | 2022 Kia EV6 | Heavy DC fast charging, published report |
| EV-2510 | 2021 Chevrolet Bolt EV | Intake baseline only |
| EV-2511 | 2021 Hyundai Kona Electric | Imported from a Tekion export, no reading yet |
| EV-2425, EV-2426 | 2023 Ford Mustang Mach-E | Warranty headroom; missing warranty eligibility |

## Other verified paths

- Sales sign-in sees summaries and reports only. Private prices, override reasons and attachments are refused by the server, not only hidden.
- Manager, Sources, Appraisal policy: save a new policy version. Accepted decisions keep the version they were made under.
- An evidence record, **Correct this reading**: the original stays, marked superseded. Publish a new report version to include the change.
- Running locally, the QR points at `PUBLIC_BASE_URL`. A phone can only open it if that is the laptop's LAN address (see the checklist).
