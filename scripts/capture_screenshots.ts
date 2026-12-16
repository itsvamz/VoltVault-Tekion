/**
 * Landing-page product screenshots from the real app.
 *
 *   node --experimental-strip-types scripts/capture_screenshots.ts [vehicle-id]
 *
 * Starts the e2e server (disposable database, demo clock 16 Nov 2026), signs in as the
 * manager, and captures the dashboard and one vehicle's appraisal page at 1440 px into
 * apps/web/public/img/. It prints where each landing-page pin should sit, as a
 * percentage of the image, for PREVIEWS[].points[].at in apps/web/src/main.tsx.
 * Full-page dashboard and Circularity captures go to docs/semifinal/ for review.
 */
import { spawn } from "node:child_process";
import { chromium, type Page } from "@playwright/test";

const BASE = "http://127.0.0.1:5175";
const VEHICLE = process.argv[2] ?? "sf-03";
const WIDTH = 1440;
const HEIGHT = 900;

async function waitForServer(timeoutMs = 60_000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const r = await fetch(BASE + "/api/health");
      if (r.ok) return;
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("e2e server did not start");
}

/** Top-left of the first match, in percent of the viewport (the pin's anchor). */
async function pin(page: Page, selector: string, text?: string) {
  let loc = page.locator(selector);
  if (text) loc = loc.filter({ hasText: text });
  const box = await loc.first().boundingBox();
  if (!box) throw new Error(`not visible: ${selector} ${text ?? ""}`);
  return [
    Math.round((box.x / WIDTH) * 1000) / 10,
    Math.round((box.y / HEIGHT) * 1000) / 10,
  ];
}

async function main() {
  const server = spawn(".venv/bin/python", ["-m", "scripts.e2e_server"], {
    stdio: "inherit",
  });
  try {
    await waitForServer();
    const browser = await chromium.launch({
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
    });
    const page = await browser.newPage({
      viewport: { width: WIDTH, height: HEIGHT },
      reducedMotion: "reduce",
    });
    await page.goto(BASE + "/login");
    await page.getByRole("button", { name: /Used-car manager/ }).click();
    await page.getByRole("navigation", { name: "Main navigation" }).waitFor();

    await page.goto(BASE + "/");
    await page.locator(".ai-tile").first().waitFor();
    await page.locator(".loading").waitFor({ state: "detached" });
    await page.waitForTimeout(800); // charts finish drawing
    await page.screenshot({
      path: "apps/web/public/img/app-dashboard.jpg",
      type: "jpeg",
      quality: 85,
    });
    const dashboard = {
      "Test these next": await pin(page, ".ai-tile h3", "Test these next"),
      Circularity: await pin(page, ".ai-tile h3", "Circularity"),
      "Second-life supply": await pin(page, ".ai-tile h3", "Second-life"),
    };

    await page.goto(`${BASE}/vehicles/${VEHICLE}`);
    await page.getByText("Evidence into an offer").waitFor();
    await page.locator(".loading").waitFor({ state: "detached" });
    await page.waitForTimeout(800);
    await page.screenshot({
      path: "apps/web/public/img/app-appraisal.jpg",
      type: "jpeg",
      quality: 85,
    });
    const appraisal = {
      "Health range": await pin(page, "text=Battery health from readings"),
      "Remaining life": await pin(page, "text=Projected usable life"),
      Offer: await pin(page, "h2", "Evidence into an offer"),
    };
    console.log(JSON.stringify({ vehicle: VEHICLE, dashboard, appraisal }));

    // Evidence for the turn's manual check: the whole dashboard and Circularity page.
    await page.goto(BASE + "/");
    await page.locator(".ai-tile").first().waitFor();
    await page.waitForTimeout(800);
    await page.screenshot({
      path: "docs/semifinal/dashboard.png",
      fullPage: true,
    });
    await page.goto(BASE + "/circularity");
    await page.locator(".loading").waitFor({ state: "detached" });
    await page.waitForTimeout(800);
    await page.screenshot({
      path: "docs/semifinal/circularity.png",
      fullPage: true,
    });
    await browser.close();
  } finally {
    server.kill("SIGTERM");
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
