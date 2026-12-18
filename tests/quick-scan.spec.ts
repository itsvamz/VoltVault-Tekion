import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

test("Thin evidence: the appraisal desk opens the Add reading flow", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page.goto("/vehicles/sf-05");
  const desk = page.locator("#appraisal-decision");
  await desk.getByRole("link", { name: "Take a 1-minute scan now" }).click();
  await expect(page).toHaveURL(/\/service\/sf-05\/capture/);
  await expect(page.getByLabel("VIN barcode photo")).toBeAttached();

  // Strong evidence: no nudge.
  await page.goto("/vehicles/sf-03");
  await expect(desk).toBeVisible();
  await expect(page.getByTestId("quick-scan")).toHaveCount(0);
});
