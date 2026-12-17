import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";
import { signIn } from "./helpers";

// The second test server: same app, every finals flag on, small synthetic samples.
test.use({ baseURL: "http://127.0.0.1:5176" });

async function accessible(page: Page) {
  // Buttons fade between states; check them at rest.
  await page.waitForFunction(() =>
    document.getAnimations().every((a) => a.playState !== "running"),
  );
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    axe.violations.map((v) => [v.id, v.nodes.map((x) => x.target)]),
  ).toEqual([]);
}
const nav = (page: Page) =>
  page.getByRole("navigation", { name: "Main navigation" });

test("History import: sample export, run report, what the model found, same file twice, renamed columns", async ({
  page,
}) => {
  await signIn(page, "manager");
  await nav(page)
    .getByRole("link", { name: "Tekion data integration" })
    .click();
  await expect(page.locator(".tdi-part > h2")).toHaveText([
    "Live events",
    "History import",
    "What the model found",
    "Learn",
    "Back to Tekion",
  ]);
  await page.getByRole("button", { name: "Use sample Tekion export" }).click();
  const report = page.getByTestId("run-report");
  await expect(report.getByRole("heading", { name: /Run report/ })).toBeVisible(
    { timeout: 30000 },
  );
  await expect(report.getByText("3,000", { exact: true })).toBeVisible();
  await expect(
    report.getByRole("heading", { name: /Fault check/ }),
  ).toBeVisible();
  const held = report.locator("details").first();
  await held.locator("summary").click();
  await expect(held.getByRole("row").nth(1)).toBeVisible();
  await expect(page.getByText("Sample Customer")).toHaveCount(0);

  // What the model found: every scored car is in one bar, and five cars to test.
  const found = page.getByTestId("findings");
  await expect(found.getByText("Synthetic data")).toBeVisible();
  const bars = await found.locator(".net-bars li strong").allInnerTexts();
  const scored = await report
    .locator(".net-stats div", { hasText: "cars scored" })
    .locator("strong")
    .innerText();
  const number = (t: string) => Number(t.replace(/[^\d]/g, ""));
  expect(bars.map(number).reduce((a, b) => a + b, 0)).toBe(number(scored));
  await expect(found.locator(".net-first li")).toHaveCount(5);
  await expect(found.locator(".net-first li").first()).toContainText(
    /VIN ending \w{6}, no reading/,
  );
  await page.reload();
  await expect(found.locator(".net-first li")).toHaveCount(5);
  await page.getByRole("button", { name: "Use sample Tekion export" }).click();
  await expect(
    report.getByRole("heading", { name: /already loaded/ }),
  ).toBeVisible({ timeout: 30000 });
  await accessible(page);

  await page
    .getByRole("button", { name: "Export with renamed columns" })
    .click();
  await expect(
    report.getByRole("heading", { name: /Nothing was loaded/ }),
  ).toBeVisible({ timeout: 30000 });
  await expect(report.getByRole("cell", { name: "mileageIn" })).toBeVisible();
});

test("History import: a file from this computer", async ({ page }) => {
  await signIn(page, "manager");
  await page.goto("/data-drop"); // the old address still leads here
  await expect(page).toHaveURL(/tekion-sync/);
  await page
    .getByLabel("Export file")
    .setInputFiles("tests/fixtures/network/network_50k.drift.csv");
  await expect(
    page.getByRole("heading", { name: /Nothing was loaded/ }),
  ).toBeVisible({ timeout: 30000 });
});

test("Dealer sharing is out of the product, even with its flags on", async ({
  page,
}) => {
  await signIn(page, "manager");
  for (const name of ["Data Drop", "Network"])
    await expect(
      nav(page).getByRole("link", { name, exact: true }),
    ).toHaveCount(0);
  await page.goto("/battery-network");
  await expect(page).toHaveURL(/work-queue/);
  await page.goto("/vehicles/sf-05");
  await expect(page.locator("#appraisal-decision")).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/other rooftops|Network estimate/)).toHaveCount(
    0,
  );
});

test("With the flags off, history import says where it runs", async ({
  browser,
}) => {
  const context = await browser.newContext({
    baseURL: "http://127.0.0.1:5175",
  });
  const page = await context.newPage();
  await signIn(page, "manager");
  await page.goto("/tekion-sync");
  await expect(page.getByTestId("import-elsewhere")).toHaveText(
    "History import runs as a separate service; shown from the local demo.",
  );
  await expect(page.locator(".tdi-part > h2")).toHaveText([
    "Live events",
    "History import",
    "Back to Tekion",
  ]);
  await expect(page.getByTestId("history-import")).toHaveCount(0);
  await accessible(page);
  await context.close();
});

test("The learning curve is on the Technology page", async ({ page }) => {
  await page.goto("/technology");
  const curve = page.getByRole("img", {
    name: /Average error by number of training cars: 50 cars 2\.37.*1645 cars 2\.22/,
  });
  await curve.scrollIntoViewIfNeeded();
  await expect(curve).toBeVisible();
  await expect(page.getByText("Real cars", { exact: true })).toBeVisible();
});

test("On a phone nothing on the merged page spills over", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "manager");
  await page.goto("/tekion-sync");
  await expect(page.getByTestId("history-import")).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    ),
  ).toBeLessThanOrEqual(0);
});
