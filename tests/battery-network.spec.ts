import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";
import { signIn } from "./helpers";

// The second test server: same app, Battery Network flags on, small synthetic samples.
test.use({ baseURL: "http://127.0.0.1:5176" });

async function accessible(page: Page) {
  // Buttons fade between states; check them at rest.
  await page.evaluate(() =>
    Promise.all(document.getAnimations().map((a) => a.finished.catch(() => 0))),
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

test("Data Drop: sample export to run report, same file twice, renamed columns", async ({
  page,
}) => {
  await signIn(page, "manager");
  await nav(page).getByRole("link", { name: "Data Drop" }).click();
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
  await accessible(page);

  await page.getByRole("button", { name: "Use sample Tekion export" }).click();
  await expect(
    report.getByRole("heading", { name: /already loaded/ }),
  ).toBeVisible({ timeout: 30000 });

  await page
    .getByRole("button", { name: "Export with renamed columns" })
    .click();
  await expect(
    report.getByRole("heading", { name: /Nothing was loaded/ }),
  ).toBeVisible({ timeout: 30000 });
  await expect(report.getByRole("cell", { name: "mileageIn" })).toBeVisible();
});

test("Data Drop: a file from this computer", async ({ page }) => {
  await signIn(page, "manager");
  await page.goto("/data-drop");
  await page
    .getByLabel("Export file")
    .setInputFiles("tests/fixtures/network/network_50k.drift.csv");
  await expect(
    page.getByRole("heading", { name: /Nothing was loaded/ }),
  ).toBeVisible({ timeout: 30000 });
});

test("Ledger: opt in, then another rooftop's readings show and the offer stays", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page.goto("/vehicles/sf-05");
  const ledger = page.getByTestId("shared-ledger");
  await expect(
    ledger.getByText("Sharing is off for this dealer."),
  ).toBeVisible();
  await expect(page.getByTestId("network-estimate")).toContainText(
    "It does not change the offer",
  );
  const offer = page.locator("#appraisal-decision");
  const before = await offer.innerText();
  await ledger.getByRole("link", { name: "Turn it on" }).click();
  await page.getByRole("button", { name: "Start sharing" }).click();
  await expect(
    page.getByRole("button", { name: "Stop sharing" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: /More cars, steadier/ }),
  ).toBeVisible();
  await accessible(page);
  await page.goto("/vehicles/sf-05");
  await expect(
    ledger.getByText("Another rooftop in your dealer group (consented)"),
  ).toHaveCount(2);
  await expect(page.getByTestId("network-estimate")).toContainText(
    "2 from other rooftops",
  );
  expect(await offer.innerText()).toBe(before);
  await page.goto("/battery-network");
  await page.getByRole("button", { name: "Stop sharing" }).click();
  await expect(
    page.getByRole("button", { name: "Start sharing" }),
  ).toBeVisible();
});

test("With the flags off there is no trace of it", async ({ browser }) => {
  const page = await browser.newPage({ baseURL: "http://127.0.0.1:5175" });
  await signIn(page, "manager");
  await expect(nav(page).getByRole("link", { name: "Data Drop" })).toHaveCount(
    0,
  );
  await page.goto("/data-drop");
  await expect(page).toHaveURL(/work-queue/);
  await page.goto("/vehicles/sf-05");
  await expect(page.locator("#appraisal-decision")).toBeVisible();
  await expect(page.getByTestId("network-estimate")).toHaveCount(0);
  await expect(page.getByTestId("shared-ledger")).toHaveCount(0);
  await page.close();
});

test("On a phone both pages are reachable and nothing spills over", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "manager");
  for (const name of ["Data Drop", "Network"]) {
    await nav(page).getByRole("link", { name, exact: true }).click();
    await expect(page.locator("h1")).toBeVisible();
    await page.waitForLoadState("networkidle");
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      ),
    ).toBeLessThanOrEqual(0);
  }
});
