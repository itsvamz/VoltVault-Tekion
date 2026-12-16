"""Check a running deployment end to end.

Usage:
  .venv/bin/python scripts/smoke_deploy.py BASE_URL [--write] [--reset]

  BASE_URL   for example https://volt-vault-tekion.vercel.app or http://127.0.0.1:5173
  --write    also capture a reading, upload a photo and publish a report, then read each
             back repeatedly (catches storage that lives in one serverless instance)
  --reset    finish with the admin reset (needs ADMIN_TOKEN in the environment)

Optional: VERCEL_AUTOMATION_BYPASS_SECRET lets the script through Vercel Deployment
Protection on preview URLs.

Prints a pass/fail table and exits non-zero on any failure.
"""

import argparse
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "seed" / "sample-health.png"
REPEATS = 10


class Smoke:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.results = []
        headers = {}
        bypass = os.getenv("VERCEL_AUTOMATION_BYPASS_SECRET")
        if bypass:
            headers["x-vercel-protection-bypass"] = bypass
        self.headers = headers
        self.clients = {}

    def client(self, role=None):
        key = role or "public"
        if key not in self.clients:
            self.clients[key] = httpx.Client(
                base_url=self.base, headers=self.headers, timeout=60, follow_redirects=True
            )
        return self.clients[key]

    def check(self, name, fn):
        try:
            detail = fn()
            self.results.append((name, True, detail or ""))
            return True
        except Exception as error:  # every failure is reported, never raised
            self.results.append((name, False, str(error)[:200]))
            return False

    def close(self):
        for c in self.clients.values():
            c.close()


def expect(response, status=200):
    if response.status_code != status:
        hint = ""
        if response.status_code == 401 and "vercel" in response.text.lower():
            hint = " (Vercel Deployment Protection: use the production URL or set VERCEL_AUTOMATION_BYPASS_SECRET)"
        raise AssertionError(f"HTTP {response.status_code} for {response.request.url.path}{hint}: {response.text[:150]}")
    return response


def run(args):
    smoke = Smoke(args.base_url)
    state = {}
    public = smoke.client()

    # ---- Read checks ----
    def health():
        body = expect(public.get("/api/health")).json()
        state["as_of"] = date.fromisoformat(body["as_of"])
        problems = []
        if not body.get("persistent"):
            problems.append(f"not persistent ({body.get('database')} on serverless)")
        if body.get("public_base_url") != smoke.base:
            problems.append(f"public_base_url is {body.get('public_base_url')}, expected {smoke.base}")
        if problems:
            raise AssertionError("; ".join(problems))
        return (
            f"{body['database']}, commit {body.get('commit')}, as of {body['as_of']}, "
            f"data {body.get('data_mode')}, AI vision {body['ai']['vision']} chat {body['ai']['chat']}"
        )

    smoke.check("Health self-check", health)

    for role in ("manager", "technician", "sales"):

        def sign_in(role=role):
            c = smoke.client(role)
            expect(c.post("/api/session", json={"role": role}))
            got = expect(c.get("/api/session")).json()["role"]
            if got != role:
                raise AssertionError(f"session role is {got}")
            return "signed in"

        smoke.check(f"Sign in as {role}", sign_in)

    manager = smoke.client("manager")
    technician = smoke.client("technician")

    def fleet():
        body = expect(manager.get("/api/vehicles", params={"limit": 100})).json()
        if body["total"] < 26:
            raise AssertionError(f"only {body['total']} vehicles")
        state["vehicles"] = body["items"]
        return f"{body['total']} vehicles"

    smoke.check("Vehicle list", fleet)

    def circularity():
        body = expect(manager.get("/api/circularity")).json()
        return f"{len(body['items'])} packs planned"

    smoke.check("Circularity plan", circularity)

    def check_pdf(token, label):
        page = expect(public.get(f"/api/public/reports/{token}")).json()
        pdf = expect(public.get(f"/api/public/reports/{token}/pdf")).content
        if not pdf.startswith(b"%PDF"):
            raise AssertionError("PDF response is not a PDF")
        link = f"{smoke.base}/r/{token}".encode()
        if link not in pdf:
            raise AssertionError(f"PDF does not contain {link.decode()}")
        expect(public.get(f"/api/public/reports/{token}/qr"))
        return f"{label}: {page['vehicle']}, link {smoke.base}/r/{token[:8]}…"

    def seeded_report():
        reports = expect(manager.get("/api/reports")).json()
        seeded = [r for r in reports if r["status"] == "published" and r["id"].startswith("demo-")]
        if not seeded:
            raise AssertionError("no seeded published report")
        return check_pdf(seeded[0]["token"], "seeded")

    smoke.check("Seeded public report and PDF", seeded_report)

    # ---- Write checks ----
    if args.write:

        def capture():
            vehicle = next(
                v for v in state["vehicles"] if v.get("scenario") == "Stable history"
            )
            vid = vehicle["id"]
            detail = expect(technician.get(f"/api/vehicles/{vid}")).json()
            current = [
                r
                for r in detail["readings"]
                if r["pack"] == detail["pack"] and r["state"] != "superseded"
            ]
            used = {r["date"] for r in current}
            day = next(
                (
                    state["as_of"] - timedelta(days=k)
                    for k in range(1, 400)
                    if str(state["as_of"] - timedelta(days=k)) not in used
                ),
                None,
            )
            if day is None:
                raise AssertionError("no free reading date; run with --reset")
            before = [r for r in current if r["date"] < str(day)]
            after = [r for r in current if r["date"] > str(day)]
            low = max((r["miles"] for r in before), default=0)
            high = min((r["miles"] for r in after), default=None)
            odometer = round(low + 50 if high is None else (low + high) / 2, 1)
            value = max(before, key=lambda r: r["date"])["value"] if before else 92
            body = {
                "value": value,
                "measurement": "health",
                "date": str(day),
                "odometer": odometer,
                "unit": "mi",
                "source": "OEM diagnostic tool",
                "basis": "usable capacity",
                "pack": detail["pack"],
                "notes": "Deployment smoke test",
            }
            draft = expect(technician.post(f"/api/service-visits/{vid}/capture-drafts", json=body)).json()
            expect(technician.post(f"/api/capture-drafts/{draft['id']}/confirm"))
            state["capture"] = (vid, draft["id"])
            return f"vehicle {vehicle['stock']}, {day}, {value}%"

        if smoke.check("Capture and confirm a reading", capture):

            def reading_persists():
                vid, rid = state["capture"]
                for i in range(REPEATS):
                    ids = {r["id"] for r in expect(technician.get(f"/api/vehicles/{vid}")).json()["readings"]}
                    if rid not in ids:
                        raise AssertionError(f"reading missing on read {i + 1} of {REPEATS}")
                return f"present on {REPEATS} of {REPEATS} reads"

            smoke.check("Reading persists across instances", reading_persists)

        def upload():
            r = expect(
                manager.post(
                    "/api/uploads", files={"file": (SAMPLE.name, SAMPLE.read_bytes(), "image/png")}
                )
            ).json()
            state["upload"] = r["url"]
            return r["id"][:12] + "…"

        if smoke.check("Upload sample photo", upload):

            def photo_persists():
                first = None
                for i in range(REPEATS):
                    r = expect(manager.get(state["upload"]))
                    if r.headers.get("content-type") != "image/jpeg" or not r.content.startswith(b"\xff\xd8"):
                        raise AssertionError(f"read {i + 1} is not a JPEG")
                    first = first or r.content
                    if r.content != first:
                        raise AssertionError(f"read {i + 1} returned different bytes")
                return f"{len(first):,} bytes on {REPEATS} of {REPEATS} reads"

            smoke.check("Photo persists across instances", photo_persists)

        def publish():
            vid = (state.get("capture") or (state["vehicles"][0]["id"],))[0]
            report = expect(
                manager.post(
                    f"/api/vehicles/{vid}/reports", json={"operation_id": "smoke-" + uuid.uuid4().hex}
                )
            ).json()
            expect(manager.post(f"/api/reports/{report['id']}/publish"))
            return check_pdf(report["token"], "new")

        smoke.check("Create, publish and open a report", publish)

    if args.reset:

        def reset():
            token = os.getenv("ADMIN_TOKEN")
            if not token:
                raise AssertionError("ADMIN_TOKEN is not set in this shell")
            body = expect(
                public.post("/api/admin/reset-demo", headers={"X-Admin-Token": token}), 200
            ).json()
            return f"{body['vehicles']} vehicles, {body['reports']} reports"

        smoke.check("Admin reset", reset)

    smoke.close()
    return smoke.results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_url")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    results = run(args)
    width = max(len(name) for name, _, _ in results)
    print(f"\nSmoke test: {args.base_url.rstrip('/')}\n")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    failed = sum(not ok for _, ok, _ in results)
    print(f"\n{len(results) - failed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
