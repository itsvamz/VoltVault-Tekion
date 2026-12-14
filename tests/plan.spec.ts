import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

// Turn 4: the Technology page mirrors docs/TECH_PLAN.md and reads the model registry.
test("technology page shows the plan with live registry status", async ({
  page,
}) => {
  await page.goto("/technology");
  await expect(
    page.getByRole("heading", { name: "The technology behind VoltVault" }),
  ).toBeVisible();
  const tabs = page.getByRole("tab");
  await expect(tabs).toHaveCount(4);
  // Model H: held-out numbers with the rule 11 label and an interval.
  const h = page.getByTestId("held-out-H");
  await expect(h).toContainText(
    "549 held-out cars from Czechia, Slovakia and Poland",
  );
  await expect(h).toContainText("95% CI");
  await expect(page.getByText("Lost the selection rule")).toBeVisible();
  // Model L has no real-data evaluation yet, and says so.
  await page.getByRole("tab", { name: /Remaining life/ }).click();
  await expect(page.getByTestId("held-out-L")).toHaveText("Not yet evaluated.");
  await expect(
    page.getByRole("heading", {
      name: "Robustness rules (apply to H, L and P)",
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Tekion data platform" }),
  ).toBeVisible();
  await expect(page.locator(".tp-build tbody tr")).toHaveCount(14);
  await expect(
    page.getByRole("heading", { name: "Not in the plan" }),
  ).toBeVisible();
  await expect(page.getByText("PINN4SOH")).toBeVisible();
});

test("sources shows model health on real tests only and N of 300 sales", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page.goto("/settings/sources");
  const card = page.getByTestId("model-health");
  await expect(page.getByTestId("model-health-headline")).toHaveText(
    "Monitoring ready: 0 of 200 real diagnostic tests",
  );
  await expect(card.locator(".warning")).toHaveCount(0);
  await expect(card.locator(".backtest-figures")).toHaveCount(0);
  const pipeline = page.getByTestId("model-health-pipeline");
  await expect(pipeline).not.toHaveAttribute("open", "");
  await expect(pipeline.locator("summary")).toHaveText(
    "Pipeline test on demo data (synthetic, not model performance)",
  );
  await expect(page.getByTestId("calibration-progress")).toContainText(
    "of 300 measured sales",
  );
  await expect(
    page.getByLabel(
      /Pack replacement cost per kWh \(BNEF pack price is a lower bound\)/,
    ),
  ).toBeVisible();
});
