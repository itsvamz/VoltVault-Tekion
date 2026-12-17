# Local demo

The app on this laptop, with history import and the learn step on. It only ever uses the local database. Run everything from the project folder.

## 1. Once, before the day

```sh
open -a Docker                      # wait until Docker says it is running
./scripts/demo_local.sh setup       # fresh database, migration 004, seed, sample files
```

It ends with "Ready". If it says a sample file is missing, make the files first:

```sh
.venv-ml/bin/python -m scripts.synth.tekion_network --size 50k
.venv-ml/bin/python -m scripts.synth.tekion_network --size 1m
```

## 2. Start

```sh
caffeinate -i ./scripts/demo_local.sh start
```

Open <http://localhost:5173>. Leave this window alone: Ctrl+C stops the app. In a second window:

```sh
./scripts/demo_local.sh check
```

You want "accepting connections", `"as_of":"2026-12-17"`, `"database":"postgresql"` and "Web: up".

## 3. Reset between rehearsals

```sh
./scripts/demo_local.sh reset
```

It takes about a second and must say 38 vehicles and 6 reports. It also clears the Tekion sandbox data. Then reload the browser. Reset **right before going on stage**: a file already loaded in History import says "already loaded" the second time.

## 4. What you should see

| Step | Expect |
| --- | --- |
| EV-2505 before the reading | $10,748 to $11,169 |
| EV-2505 after the reading | 81 to 87%, $10,727 to $11,006 |
| Send a sample Tekion feed | 38 sent, 37 stored, 1 not electric, 5 appraisals prepared. 2 seconds |
| Train on this Tekion data (synthetic) | Error 2.65 to 2.27 points, range coverage 69% to 84%, "Keep current model" because the range is wider. 1 second |
| Circularity | 2 to 2.26 MWh kept, 134 to 262 t. By 2036: 1.18 MWh fresh, 1.20 MWh after the EV-2505 reading |
| History import, sample export | 50,000 rows, 322 of 330 planted faults caught. 4 seconds |
| What the model found, after the sample export | 1,148 cars scored, 455 need a reading, five cars to test first |
| History import, renamed columns | "Nothing was loaded", with the new names |
| History import, one million rows | About 22 seconds. Talk while it runs |
| Service technician | Add reading, no prices, no appraisal desk |
| Sales associate | No prices, drafts or Add reading |

- The files for the EV-2505 photos are in `data/seed/` (`demo-ev2505-*.png`).
- **Read in browser** may fetch its reader from the internet the first time. Do one full rehearsal in the browser you will use.
- Recalls and EPA range are live lookups. Offline they say "Public service unavailable" and nothing else changes. The EPA site was down on 17 December, so skip that button.
- AI models are off on purpose: a local one takes most of a minute on the sample feed and leaves notes waiting. Sign-in stays fast meanwhile (0.6 s at worst in rehearsal). The chat answers from the help guide.
- For a phone to open the QR code: `WEB_HOST=0.0.0.0 DEMO_PUBLIC_URL=http://<laptop IP>:5173 ./scripts/demo_local.sh start`.

## If something breaks (60 seconds)

1. **Page odd or stuck:** reload. Still odd: sign out and in. (5 s)
2. **"Could not reach VoltVault":** in the app window press Ctrl+C, then `start` again. (10 s)
3. **"Port is in use":** run the `kill` line it prints, then `start`.
4. **Database down:** open Docker, wait for it, then `start`. Data is kept. (30 s)
5. **Wrong figures:** `reset`, reload. Still wrong: stop, `setup`, `start`. (20 s)
6. **Not back after 60 seconds:** open <https://volt-vault-tekion.vercel.app>. The main script works there. History import and the learn step do not: skip them, or show `docs/finals/PROOFS.md`.

The API log is `data/demo-api.log`.
