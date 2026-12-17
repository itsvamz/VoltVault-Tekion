import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

// The server with the finals features on; every other test here uses the one with them off.
test.use({ baseURL: "http://127.0.0.1:5176" });

test("Learn from Tekion data: train, read the synthetic comparison, clear", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await signIn(page, "manager");
  await page.goto("/tekion-sync");
  const box = page.getByTestId("tekion-sandbox");
  const train = box.getByRole("button", { name: "Train on this Tekion data" });
  await expect(train).toBeDisabled();
  const result = box.locator(".tdi-result");
  await box.getByRole("button", { name: "Send a sample Tekion feed" }).click();
  await expect(result).toContainText("38 records sent", { timeout: 60_000 });

  await train.click();
  const card = box.getByTestId("learn-card");
  await expect(card.getByText("Synthetic", { exact: true })).toBeVisible();
  await expect(card.getByTestId("learn-decision")).toHaveText(
    /^(Promote|Keep current model)$/,
  );
  await expect(card).toContainText("Nothing here changes the live model");
  await expect(result).toContainText("The live model has not changed");
  await expect(box.getByTestId("step-7")).not.toHaveText("0");

  for (const width of [1440, 1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      ),
      `at ${width}`,
    ).toBe(0);
  }
  await page.setViewportSize({ width: 1440, height: 960 });
  // Buttons fade between states; check them at rest.
  await page.evaluate(() =>
    Promise.all(document.getAnimations().map((a) => a.finished.catch(() => 0))),
  );
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  await box.getByRole("button", { name: "Clear sandbox data" }).click();
  await expect(result).toHaveText("Sandbox data cleared.");
  await expect(card).toHaveCount(0);
  await expect(box.getByTestId("step-7")).toHaveText("0");
});
