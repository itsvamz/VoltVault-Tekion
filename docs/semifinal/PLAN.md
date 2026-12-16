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
| 4. Foundations | 15 Dec | Rule updates, data licences, evaluation harness, Zenodo data check, plan-required rule changes, model registry, drift monitoring, Technology page | `docs/TECH_PLAN.md` is now the source of truth; Turns 4 to 10 implement all of it. |
| 5. Appraisal agent | | LangGraph + LangChain agent with human approval | TECH_PLAN build order task 6 |
| 6. Data platform | | Pilot platform, APC sandbox, repair-order extraction, dealer status view | Tasks 8, 9 (sandbox), 11 |
| 7. Model L | | Field datasets and the state-space remaining-life model | Tasks 4, 5 |
| 8. Model P | | Hedonic trade-in value model | Task 13 |
| 9. Model H challengers | | Quantile LightGBM, hierarchical Bayesian, per-make reading correction | Task 12 (challengers) |
| 10. Scale, security, release | | Scale profile, security, observability, production checklist | Task 14 |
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

## Turn 4 onwards

The earlier "Turn 4: new features" idea and its candidate list are replaced by `docs/TECH_PLAN.md` and the turn files `TURN_4_FOUNDATIONS.md` to `TURN_10_SCALE_SECURITY_RELEASE.md`.
