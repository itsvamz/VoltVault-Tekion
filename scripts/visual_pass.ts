/**
 * Visual pass: every page at 1440, 768 and 390 px, against the Turn 2 seed.
 *
 *   node --experimental-strip-types scripts/visual_pass.ts
 *
 * Starts the e2e server (disposable database, demo clock 16 Nov 2026) with every AI_*
 * setting removed, so it also checks the no-AI fallbacks. Screenshots go to
 * docs/semifinal/screens/<page>-<width>.jpg. It prints pages that scroll sideways,
 * images that failed to load, and the fallback checks, then exits 1 if any failed.
 */
import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { chromium, type Page } from "@playwright/test";

const BASE = "http://127.0.0.1:5175";
const OUT = "docs/semifinal/screens";
const WIDTHS = [1440, 768, 390];

type Role = "manager" | "technician" | "sales" | null;
type Shot = { name: string; path: string; role: Role; wait?: string };

const ROLE_NAMES = {
  manager: "Used-car manager",
  technician: "Service technician",
  sales: "Sales associate",
};

async function waitForServer() {
  for (let i = 0; i < 120; i++) {
    try {
      if ((await fetch(BASE + "/api/health")).ok) return;
    } catch {
      // starting
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("e2e server did not start");
}

async function signIn(page: Page, role: Role) {
  await page.context().clearCookies();
  if (!role) return;
  await page.goto(BASE + "/login");
  await page
    .getByRole("button", { name: new RegExp(ROLE_NAMES[role]) })
    .click();
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .first()
    .waitFor();
}

async function settle(page: Page, wait?: string) {
  await page.waitForLoadState("networkidle");
  if (wait) await page.locator(wait).first().waitFor();
  await page.locator(".loading").waitFor({ state: "detached" });
  await page.waitForTimeout(600);
}

async function main() {
  const env = { ...process.env };
  for (const k of [
    "AI_BASE_URL",
    "AI_API_KEY",
    "AI_VISION_MODEL",
    "AI_CHAT_MODEL",
  ])
    delete env[k];
  const server = spawn(".venv/bin/python", ["-m", "scripts.e2e_server"], {
    stdio: "ignore",
    env,
  });
  const problems: string[] = [];
  const checks: string[] = [];
  try {
    await waitForServer();
    await mkdir(OUT, { recursive: true });
    const browser = await chromium.launch({
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined,
    });
    const page = await browser.newPage({ reducedMotion: "reduce" });

    await signIn(page, "manager");
    const reports = await (
      await page.request.get(BASE + "/api/reports")
    ).json();
    const published = reports.find((r: any) => r.status === "published");
    const plan = await (
      await page.request.get(BASE + "/api/circularity")
    ).json();
    const secondLife = plan.items.find(
      (i: any) => i.route === "second_life" && i.confident,
    ).id;
    const measure = plan.measure_next[0];

    const shots: Shot[] = [
      { name: "landing", path: "/", role: null, wait: ".lp-ai-routes" },
      { name: "login", path: "/login", role: null },
      {
        name: "dashboard-manager",
        path: "/",
        role: "manager",
        wait: ".ai-tile",
      },
      { name: "dashboard-technician", path: "/", role: "technician" },
      { name: "dashboard-sales", path: "/", role: "sales" },
      { name: "vehicles", path: "/vehicles", role: "manager" },
      {
        name: "vehicle-second-life",
        path: "/vehicles/" + secondLife,
        role: "manager",
        wait: "text=Evidence into an offer",
      },
      {
        name: "capture",
        path: `/service/${measure}/capture`,
        role: "technician",
      },
      { name: "reports", path: "/reports", role: "manager" },
      {
        name: "report-preview",
        path: `/reports/${published.id}/preview`,
        role: "manager",
      },
      {
        name: "public-report",
        path: "/r/" + published.token,
        role: null,
        wait: "text=Battery Health Report",
      },
      {
        name: "circularity",
        path: "/circularity",
        role: "manager",
        wait: ".circ-table",
      },
      { name: "sources", path: "/settings/sources", role: "manager" },
      { name: "technology", path: "/technology", role: null },
    ];

    let current: Role | "unset" = "unset";
    for (const shot of shots) {
      if (shot.role !== current) {
        await page.setViewportSize({ width: 1440, height: 900 });
        await signIn(page, shot.role);
        current = shot.role;
      }
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 900 });
        await page.goto(BASE + shot.path);
        await settle(page, shot.wait);
        const wide = await page.evaluate(
          () => document.documentElement.scrollWidth - innerWidth,
        );
        if (wide > 1)
          problems.push(
            `${shot.name} @${width}: scrolls sideways by ${wide}px`,
          );
        const broken = await page.evaluate(() =>
          Array.from(document.images)
            .filter((i) => i.complete && i.naturalWidth === 0 && i.src)
            .map((i) => i.getAttribute("src")),
        );
        if (broken.length)
          problems.push(
            `${shot.name} @${width}: images failed: ${broken.join(", ")}`,
          );
        await page.screenshot({
          path: `${OUT}/${shot.name}-${width}.jpg`,
          fullPage: true,
          type: "jpeg",
          quality: 80,
        });
      }
    }

    // No-AI fallbacks (AI_* removed above).
    await page.setViewportSize({ width: 1440, height: 900 });
    await signIn(page, "technician");
    await page.goto(`${BASE}/service/${measure}/capture`);
    await settle(page);
    await page
      .getByRole("button", { name: /photo/i })
      .first()
      .click()
      .catch(() => {});
    const aiButton = await page
      .getByRole("button", { name: /Read with AI/ })
      .count();
    checks.push(
      `Capture shows "Read with AI": ${aiButton > 0 ? "yes (unexpected)" : "no"}`,
    );
    if (aiButton)
      problems.push("Capture offers AI reading without AI configured");

    await signIn(page, "manager");
    await page.goto(BASE + "/");
    await settle(page, ".ai-tile");
    const queue = await page.locator(".ai-queue > li").count();
    checks.push(`Dashboard copilot test-next items without AI: ${queue}`);
    if (queue < 1) problems.push("Copilot empty without AI");

    await page.getByRole("button", { name: "Ask AI" }).last().click();
    const box = page.getByRole("textbox").last();
    await box.fill("Which battery should we test next?");
    await box.press("Enter");
    await page
      .locator(".assistant-typing")
      .waitFor({ state: "detached", timeout: 90_000 });
    const answer = page.locator(".assistant-msg.from-assistant").last();
    await answer.waitFor();
    const text = (await answer.innerText()).slice(0, 120).replace(/\s+/g, " ");
    checks.push(
      `Assistant without AI answers from the help guide: "${text}..."`,
    );
    if (!/test these next|value|reading/i.test(text))
      problems.push("Assistant fallback did not answer from the help guide");

    await browser.close();
  } finally {
    server.kill("SIGTERM");
  }
  console.log(checks.join("\n"));
  console.log(
    problems.length
      ? "PROBLEMS\n" + problems.join("\n")
      : "No layout problems found",
  );
  process.exit(problems.length ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
