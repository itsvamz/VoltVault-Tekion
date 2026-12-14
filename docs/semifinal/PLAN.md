# VoltVault semifinal plan

Presentation: 17 Dec 2026, morning IST. Code freeze: 16 Dec, 8 pm.

## Where these files go

- `CLAUDE.md` goes in the repo root. Claude Code reads it automatically.
- `PLAN.md` and the `TURN_*.md` files go in `docs/semifinal/`.

To run a turn, open Claude Code in the repo and say: `Read docs/semifinal/TURN_1_DEPLOYMENT.md and complete it.` Let it run without approving each step. When it stops, read `docs/semifinal/PROGRESS.md`, do the "Needs the team" steps, then start the next turn.

## Order

| Turn | When | What | Why first |
|---|---|---|---|
| 1. Deployment | 14 Dec night | PostgreSQL on Vercel, photos in the DB, QR/PDF links fixed, admin reset, health self-check, smoke script | Today a live capture or publish can vanish, and the QR points to localhost. Nothing else matters if the demo breaks. |
| 2. Demo fleet and truth | 15 Dec | 10–14 extra seeded EVs so circularity, measure-next, disclose and second life all show; landing numbers from the API; Technology page shipped vs roadmap; stale copy, renames, dead code | The sustainability features are invisible on the current fleet, and some claims no longer match the app. |
| 3. Verify and demo kit | 15 Dec night | Faster first load, retries, full test runs, production smoke, visual pass, demo script, checklist | Proves it works on production, and gives you a rehearsed path plus fallbacks. |
| 4. New features | 16 Dec | From your new MD file | Built on a stable, deployed base. |
| Rehearse | 16 Dec evening | Reset, full run on production, record a backup video | |

## What only the team can do

1. **GitHub:** whoever runs Claude Code needs push access to `itsvamz/VoltVault-Tekion` (Vamika can add Sneha as a collaborator). Vercel deploys `main` to production and other branches to previews.
2. **Vercel dashboard (after Turn 1):** add Neon Postgres under Storage, set the env vars listed in `docs/semifinal/DEPLOY.md`, redeploy, run the reset once.
3. **AI keys (optional):** one OpenAI-compatible key, for example OpenRouter or Groq, turns on chat and "Read with AI".
   - Put the key straight into Vercel env vars and your local `.env`, not into a chat.
   - Pick a current model that accepts images for `AI_VISION_MODEL`.
   - Without a key, everything still works: browser OCR plus the help guide.
4. **Phone checks:** scan a live QR; capture with the phone camera at 390 px.
5. **Backup video** of the final demo script.

## Already fixed by these turns (from the repo review)

- Live data not persistent (SQLite in `/tmp` per serverless instance); uploads in `/tmp`.
- QR and PDF link to `http://localhost:5173` on production.
- No PostgreSQL driver in the Vercel requirements.
- Circularity, measure-next and second life empty on the demo fleet.
- Stale claims: Geotab-prior copy, hard-coded Ioniq "55/44", "Tekion DMS connected", README backtest number.
- Technology page does not separate shipped from roadmap.
- "Battery Timeline" leftovers (PDF footer, API title, aria-label, package name, docs).
- Dead code, unused images, 6 lint findings, oversized JS chunks.

## Planned earlier but never built (candidates for Turn 4, your call)

These came from the earlier Codex and Council prompts; none of them is in the repo today.

- **VoltLens evidence overlay.** Boxes drawn on the uploaded screen: "Health" in teal, "Charge, not health" in amber, plus odometer, date and VIN, each with a "Use this value" button. A browser-only version using Tesseract.js word boxes needs no extra server. High demo value, about half a day.
- **Reused-photo detection.** A perceptual hash (dHash) flags the same diagnostic photo used on another car. Cheap, and a strong fraud story.
- **SOC-trap evaluation set.** About 300 synthetic screens and a "false health = 0" score, which gives a hard number for the jury.
- **Physics cohort context** (NREL BLAST-Lite), cluster or anomaly detectors, and a model ledger page.
- **VoltVault Council.** Five stakeholder agents debate a trade-in, with a deterministic judge. Large; only if your new MD asks for it.
- From the original research stretch list: an owner battery report after each service with a trade-in prompt, a "Request a test" button that fires only when value of information says it pays, and a Lease-End Radar (phase 2).
