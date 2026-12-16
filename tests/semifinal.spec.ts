import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

// The semifinal demo path on the Turn 2 seed (store.SEMIFINAL_EXAMPLES).
const BASE = "http://127.0.0.1:5175"; // PUBLIC_BASE_URL of scripts/e2e_server.py

test("semifinal demo: test next, second life, capture, publish", async ({
  page,
}) => {
  await signIn(page, "manager");
  const queue = page
    .locator(".ai-tile")
    .filter({ hasText: "Test these next" })
    .locator(".ai-queue > li");
  await expect(queue).toHaveCount(3);
  const plan = await (await page.request.get("/api/circularity")).json();
  const top: string = plan.measure_next[0];
  const topStock: string = plan.items.find((i: any) => i.id === top).stock;
  // docs/demo-script.md and data/seed/demo-ev2505-*.png are written for this pack.
  expect(topStock).toBe("EV-2505");
  await expect(queue.first()).toContainText(topStock);

  await page.goto("/circularity");
  const secondLife = page
    .locator(".circ-table tbody tr")
    .filter({ hasText: "Plan a second-life route" });
  await expect(secondLife.first()).toBeVisible();

  // Every "How?" popover on the staff pages opens whole: no box around it cuts it off.
  const cut: string[] = [];
  for (const path of [
    "/circularity",
    "/",
    "/vehicles/2",
    "/settings/sources",
  ]) {
    await page.goto(path);
    const how = page.locator(".how-btn");
    await expect(how.first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    for (let i = 0; i < (await how.count()); i++) {
      if (!(await how.nth(i).isVisible())) continue;
      await how.nth(i).click();
      const clippedBy = await page.locator(".how-pop").evaluate((pop) => {
        const r = pop.getBoundingClientRect();
        for (let el = pop.parentElement; el; el = el.parentElement) {
          if (el === document.body) break;
          const o = getComputedStyle(el);
          const b = el.getBoundingClientRect();
          const hides = (v: string) => v === "hidden" || v === "clip";
          if (
            (hides(o.overflowY) && (r.bottom > b.bottom || r.top < b.top)) ||
            (hides(o.overflowX) && (r.right > b.right || r.left < b.left))
          )
            return el.className || el.tagName;
        }
        return null;
      });
      const label = await how.nth(i).getAttribute("aria-label");
      if (clippedBy) cut.push(`${path}: ${label} (${clippedBy})`);
      await page.keyboard.press("Escape");
    }
  }
  expect(cut).toEqual([]);

  // A technician measures the top pack; the queue drops it.
  await page.context().clearCookies();
  await signIn(page, "technician");
  const vehicle = await (await page.request.get("/api/vehicles/" + top)).json();
  await page.goto(`/service/${top}/capture`);
  // The demo VIN label scans as this car.
  await page
    .getByLabel("VIN barcode photo")
    .setInputFiles("data/seed/demo-ev2505-vin.png");
  await expect(page.locator(".vin-result")).toContainText(
    "Matches this vehicle",
  );
  // The values on data/seed/demo-ev2505-health.png.
  expect(vehicle.miles).toBeLessThan(48820);
  await page.getByLabel("Measurement type").selectOption("health");
  await page.getByLabel("Reading (%)").fill("84");
  await page.getByLabel("Odometer", { exact: true }).fill("48820");
  await page
    .getByRole("button", { name: "Confirm and add to Timeline" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Reading added to the Timeline" }),
  ).toBeVisible();
  const after = await (await page.request.get("/api/circularity")).json();
  expect(after.measure_next).not.toContain(top);
  await page.goto("/");
  await expect(
    page.locator(".ai-tile").filter({ hasText: "Test these next" }),
  ).not.toContainText(topStock);

  // The manager publishes a report; the public page and PDF use the base URL.
  await page.context().clearCookies();
  await signIn(page, "manager");
  await page.goto("/vehicles/" + top);
  await page
    .getByLabel("Review / override reason")
    .fill("Fresh diagnostic reading reviewed for the semifinal demo.");
  await page
    .getByRole("button", { name: "Accept appraisal", exact: true })
    .click();
  await expect(page.getByRole("status")).toContainText("Appraisal saved");
  await page.getByRole("button", { name: "Preview battery report" }).click();
  await page
    .getByRole("button", { name: "Publish report", exact: true })
    .click();
  await page
    .getByRole("link", { name: "Open public report", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Battery Health Report" }),
  ).toBeVisible();
  const token = page.url().split("/r/")[1];
  await expect(page.locator("body")).not.toContainText(vehicle.vin);
  const pdf = await page.request.get(`/api/public/reports/${token}/pdf`);
  expect(pdf.ok()).toBeTruthy();
  expect((await pdf.body()).toString("latin1")).toContain(`${BASE}/r/${token}`);
});

test("a GET that hits a cold start is retried once", async ({ page }) => {
  await signIn(page, "manager");
  let calls = 0;
  await page.route(/\/api\/vehicles(\?.*)?$/, async (route) => {
    calls += 1;
    if (calls === 1) await route.fulfill({ status: 503, body: "cold" });
    else await route.continue();
  });
  await page.goto("/vehicles");
  await expect(page.getByText("38 vehicles in inventory")).toBeVisible();
  expect(calls).toBe(2);
});

test("unknown public report shows a friendly message", async ({ page }) => {
  await page.goto("/r/not-a-real-token");
  await expect(
    page.getByRole("heading", { name: "Report unavailable" }),
  ).toBeVisible();
  await expect(page.locator(".public-unavailable")).toContainText(
    "Report not found",
  );
  await expect(page.locator(".public-unavailable")).not.toContainText("(404)");
});
