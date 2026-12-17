# Final figures: demo script against the release (17 Dec 2026)

Read from the running app on branch `release/final` after a demo reset, with `DEMO_MODE=true`, `ASSESSMENT_DATE=2026-12-17`, `DATA_MODE=live` and a local PostgreSQL database. "Old value" is what `docs/demo-script.md` says. All inventory is synthetic.

**Result: every figure on the EV-2505 path still holds.** Four things to change in what you say:

1. **2036 supply:** say **about 1.18 MWh (1.00 to 1.35)**. The script's 1.16 (0.99 to 1.34) is the value before the new reading. You open Circularity after it.
2. **Battery adjustment, How?:** the explanation now has two parts. Use the new wording below.
3. **EV-2501, optional step:** its price is now one figure, **$8,300**, not a range. Do not say "a range, not a fake-precise number" on this car.
4. **Test count:** the landing page says **446 tests passing**. That count is from before PR #3. Today's is in `DECK_FACTS.md`.

## Line by line

| Script line | Old value | Value now | Status |
| --- | --- | --- | --- |
| 0:00 Live route table | 2019 Leaf, 2020 Leaf, 2023 Bolt EV | Second life, Disclose, Retail | Same |
| 0:00 Test count on the landing page | No figure given | 446 tests passing | **Out of date** |
| 0:20 Top of Test these next | EV-2505, +14 pts, 33% may reroute | EV-2505, +14 pts, 33% may reroute | Same |
| 0:20 Next two | EV-2507, EV-2506 | EV-2507 (+13 pts, 29%), EV-2506 (+10 pts, 25%) | Same |
| 0:20 VIN photo | Matches this vehicle | Matches this vehicle. Not a standard 17-character VIN format | Same |
| 0:20 Charge photo | We could not confirm this is battery health | The same | Same |
| 0:20 Health photo | 84%, 16 Nov 2026, 48,820 mi | 84%, 16 Nov 2026, 48,820 mi | Same |
| 0:20 Queue after the reading | EV-2507, EV-2506, then EV-2505 (+5 pts, 17%) | The same | Same |
| 1:20 Battery health from readings | 81–87%, moderate, 2 dates over 389 days | 81–87%, moderate, 2 dates over 389 days | Same |
| 1:20 Battery forecast | 85%, likely 82–88% | 85%, likely 82–88% | Same |
| 1:20 Age and mileage alone | 90.6% (86–95%) | 90.6% (86–95%) | Same |
| 1:20 Weight of the car's own readings | 77%, was 47% | 77%, was 47% | Same |
| 1:20 Reaches 80% | 2.5 years (1.1–4.3) | ~2.5 yrs (1.1–4.3) | Same |
| 1:20 Projected usable life | 1.1–4.3 yrs, 9k–33k mi | 1.1–4.3 yrs, 9k–33k mi | Same |
| 1:20 Starting appraisal | $11,200 | $11,200 | Same |
| 1:20 Battery adjustment | -$473 to -$194 | -$473 to -$194 | Same |
| 1:20 Suggested appraisal | $10,727 – $11,006 | $10,727 – $11,006 | Same |
| 1:20 Adjustment before the reading | -$452 to -$30 | -$452 to **-$31** | **Changed by $1** |
| 1:20 What How? says | Health gap × value of one point, capped | Capacity lost in 3 years × value of one point, **plus the chance of an uncovered pack replacement**, capped | **Changed** |
| 1:20 Tekion outbox | EV-2505 in the outbox | EV-2505, In outbox | Same |
| 1:20 Optional, EV-2501 | Second-life route, 69–75% health | Second-life route, 69–75% health | Same |
| 1:20 Optional, EV-2501 price | Not in the script | -$1,500 exactly, offer $8,300 (was -$989 to -$765, $8,811 – $9,035) | **Changed** |
| 2:50 Buyer report | Masked VIN, no price, PDF | VIN shows only 000005, no price, PDF downloads | Same |
| 3:30 Second-life packs | 3: EV-2501, EV-2502, EV-2512 | 3: EV-2501, EV-2502, EV-2512 | Same |
| 3:30 Battery capacity in use | 2–2.25 MWh | 2–2.25 MWh | Same |
| 3:30 Manufacturing CO₂e in use | 134–262 t | 134.4–261.5 t (dashboard: 134–262 t) | Same |
| 3:30 Second-life supply by 2036 | 1.16 MWh (0.99–1.34) | **1.18 MWh (1.00–1.35)**, about 18.1 of 38 packs | **Changed after the reading** |

The route table of "Other stock numbers" also still holds for all 14 cars.

### New wording for the How? step

"Two parts, each against a typical car of the same age and mileage: the capacity it will lose in three years, priced per health point, and the chance it needs a new pack without warranty cover. The dealer's policy caps the total." For EV-2505 the second part is $0.

### New on the EV-2505 screen, not in the script

- **Chance above 80% in 3 years: 34%** (4% in 5 years; above 70% then: 96%).
- The life card now says "Tested on only 9 cars with real repeat tests". If asked: 4 of the 9 fell inside the 80% range. The Technology page says so too.

## Prices that change when this goes live

The same 38 cars on the code live today (`origin/main`) and on the release: 27 keep their price, 11 change. The cause is price rule v3, already on `semifinal`. Health, life, routes and every circularity figure are the same.

| Stock | Adjustment today | Adjustment in the release | Offer in the release |
| --- | --- | --- | --- |
| EV-2501 | -$989 to -$765 | -$1,500 | $8,300 |
| EV-2502 | -$972 to -$744 | -$1,500 | $7,400 |
| EV-2503 | -$1,025 to -$690 | -$1,347 to -$1,012 | $13,253 – $13,588 |
| EV-2504 | -$26 to $358 | $226 to $610 | $14,126 – $14,510 |
| EV-2508 | -$1,351 to -$980 | -$1,500 | $16,300 |
| EV-2512 | -$1,500 to -$1,146 | -$1,500 | $10,400 |
| EV-2404, EV-2412, EV-2420 | $35 to $840 | $156 to $961 | $121 higher each |
| EV-2506, EV-2507 | -$697 to -$27, -$721 to $28 | -$698 to -$28, -$724 to $25 | $1 to $3 lower |

Four worn cars hit the $1,500 policy cap, so they show one figure. The page explains it under **Why this recommendation?**: without the cap, EV-2501 would move by -$3,353.

## Issues found on screen

None of these stops the demo. Fixed here: the Sources page said "explicit DATA_MODE=live required" while live mode was on (`apps/api/app/main.py`, test in `test_sources_page.py`).

### For Vamika

| What you see | Where |
| --- | --- |
| "446 tests passing", from 426 backend tests | `apps/web/src/facts.ts:30` and `:32` |
| "All 426 backend tests and 20 browser tests pass" on the Technology page. One of the 20 is skipped, so 19 pass | `docs/TECH_PLAN.md:112`, `README.md:134` |
| "one shared list of 10 jobs": the list now has 14 | `apps/web/src/TechPlan.tsx:482` |
| "28 dbt tests passing": the last run had 32 | `apps/web/src/TechPlan.tsx:476` |
| EV-2501, EV-2502: "none of its readings is a measured capacity test", above a record marked "Independent test". The demo data gives that record the method "BMS capacity estimate" | `apps/web/src/forecast.tsx:119` (text), `apps/api/app/store.py:466` (demo data, Sneha's) |
| Activity tab: words run together, "Appraisal acceptedmanager · Dec 16, 2026" | `apps/web/src/staff.tsx:1760` |
| Sources, Live services: name and status run together | `apps/web/src/staff.tsx:3316` |
| Dashboard tables: headings do not line up with their values, and the date or range touches the next badge | `apps/web/src/staff.tsx:701`, `:913`, `:1111` |
| Technician dashboard: "Read this month" counts the last 30 days | `apps/web/src/staff.tsx:785` |
| The **Ask AI** button can cover the corner of **Accept appraisal**. Scroll a little first | `apps/web/src/Assistant.tsx:296` |
| "Not yet evaluated" on Technology: the lab-cell life model, and the price rule and hedonic price model. Correct, because none has been tested | `apps/web/src/TechPlan.tsx:556`, `:716` |
| The checklist expects `"as_of": "2026-11-16"`. It should be `2026-12-17` | `docs/semifinal/DEMO_DAY_CHECKLIST.md:15` |

### Good to know on the day

- Dates of actions use the dealer's time zone (Chicago). Before 11:30 IST they show **Dec 16**. At 2 pm they show Dec 17.
- Evidence records can appear in a different order after a change. The live site does this too.
- The EPA website answered 503 during this check. The app said "Public service unavailable" and carried on. NHTSA recalls worked.
- Without AI keys (as tested here) the AI appraisal uses its template text.
