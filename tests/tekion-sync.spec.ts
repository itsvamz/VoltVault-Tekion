import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

// Turn 6: the manager's Tekion data integration page. Connect to the sandbox, process, change mode.
test("Tekion data integration: connect, process now, shadow mode, accessible", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name: "Tekion data integration" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Tekion data integration" }),
  ).toBeVisible();
  const connect = page.getByRole("button", { name: "Connect to the sandbox" });
  const sync = page.getByTestId("tekion-sync");
  const health = sync.getByRole("heading", { name: "Sync health" });
  // isVisible does not wait, so first let the page load its connection state.
  await expect(connect.or(health)).toBeVisible();
  if (await connect.isVisible()) await connect.click();
  await expect(health).toBeVisible();
  await expect(sync.getByTestId("event-delay")).toHaveText("0 s");
  await sync.getByRole("button", { name: "Process now" }).click();
  await expect(sync.getByText(/Processed \d+ events/)).toBeVisible();
  await sync.getByLabel("Rollout mode").selectOption("shadow");
  await expect(
    sync.getByText("Shadow: computes and compares, posts nothing"),
  ).toBeVisible();
  await expect(
    sync.getByRole("heading", { name: "Shadow comparison" }),
  ).toBeVisible();
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);
  await sync.getByLabel("Rollout mode").selectOption("sandbox");
});

test("Tekion data integration is not in a technician's navigation", async ({
  page,
}) => {
  await signIn(page, "technician");
  await expect(
    page
      .getByRole("navigation", { name: "Main navigation" })
      .getByRole("link", { name: "Tekion data integration" }),
  ).toHaveCount(0);
});

const SCREENS = [1440, 1280, 390];

test("Tekion data integration: send a feed, confirm a note, upload a CSV, clear", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await signIn(page, "manager");
  const cars = async () =>
    (await (await page.request.get("/api/vehicles?limit=100")).json()).total;
  const demoCars = await cars();
  await page.goto("/tekion-sync");
  const box = page.getByTestId("tekion-sandbox");
  await expect(box.getByText("Synthetic sandbox data")).toBeVisible();

  await box.getByLabel("Include a duplicate and a bad record").check();
  await box.getByRole("button", { name: "Send a sample Tekion feed" }).click();
  const result = box.locator(".tdi-result");
  await expect(result).toContainText("41 records sent", { timeout: 60_000 });
  await expect(result).toContainText("1 rejected");
  for (let i = 1; i <= 6; i++)
    expect(
      Number(await box.getByTestId(`step-${i}`).innerText()),
    ).toBeGreaterThan(0);
  await expect(box.getByTestId("step-rejected")).toHaveText("1 rejected");
  const back = page.getByTestId("back-to-tekion");
  await expect(
    back
      .getByText("Prepared. Posting starts when Tekion partner keys are added.")
      .first(),
  ).toBeVisible();
  await expect(
    back
      .getByRole("region", { name: "Sample feed appraisals" })
      .locator("tbody tr"),
  ).toHaveCount(5);
  await box
    .getByText("See the cars, readings, notes and rejected records")
    .click();
  const part = (name: string) => box.getByRole("region", { name });
  await expect(
    part("Battery readings").getByText("BMS estimate", { exact: true }).first(),
  ).toBeVisible();
  await expect(part("Rejected records and why")).toContainText("odometer");

  for (const width of SCREENS) {
    await page.setViewportSize({ width, height: 900 });
    const over = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth - innerWidth,
      parts: [...document.querySelectorAll(".page *")]
        // On a phone the table header is hidden and each value has its own label.
        .filter((e) => innerWidth > 720 || !e.closest("thead"))
        .filter((e) => {
          const r = e.getBoundingClientRect();
          const cut =
            /^(TD|P|SMALL|STRONG|BUTTON|SECTION)$/.test(e.tagName) &&
            e.scrollWidth > e.clientWidth + 1 &&
            getComputedStyle(e).display !== "inline";
          return r.width > 1 && (r.right > innerWidth + 1 || cut);
        })
        .map((e) => e.className || e.tagName),
    }));
    expect(over, `at ${width}`).toEqual({ page: 0, parts: [] });
  }
  await page.setViewportSize({ width: 1440, height: 960 });
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  const readings = part("Battery readings").locator("tbody tr");
  const before = await readings.count();
  await part("Readings found in technician notes")
    .getByRole("button", { name: /^Confirm/ })
    .first()
    .click();
  await expect(result).toContainText("Reading confirmed");
  await expect(readings).toHaveCount(before + 1);

  const download = page.waitForEvent("download");
  await box.getByRole("link", { name: "Download sample CSV" }).click();
  const file = await (await download).path();
  await box.locator("input[type=file]").setInputFiles(file);
  await expect(result).toContainText("4 rows uploaded, 3 new cars, 1 rejected");
  await expect(
    part("Cars received from Tekion").getByText("CSV export").first(),
  ).toBeVisible();

  await box.getByRole("button", { name: "Clear sandbox data" }).click();
  await expect(result).toHaveText("Sandbox data cleared.");
  for (let i = 1; i <= 6; i++)
    await expect(box.getByTestId(`step-${i}`)).toHaveText("0");
  expect(await cars()).toBe(demoCars);
});
