import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

// Turn 6: the manager's Tekion sync page. Connect to the sandbox, process, change mode.
test("Tekion sync: connect, process now, shadow mode, accessible", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page
    .getByRole("navigation", { name: "Main navigation" })
    .getByRole("link", { name: "Tekion sync" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Tekion sync" }),
  ).toBeVisible();
  const connect = page.getByRole("button", { name: "Connect to the sandbox" });
  if (await connect.isVisible()) await connect.click();
  const sync = page.getByTestId("tekion-sync");
  await expect(
    sync.getByRole("heading", { name: "Sync health" }),
  ).toBeVisible();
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

test("Tekion sync is not in a technician's navigation", async ({ page }) => {
  await signIn(page, "technician");
  await expect(
    page
      .getByRole("navigation", { name: "Main navigation" })
      .getByRole("link", { name: "Tekion sync" }),
  ).toHaveCount(0);
});
