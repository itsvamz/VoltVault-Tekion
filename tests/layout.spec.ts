import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test("the Ask AI button never covers the last button on a car's page", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page.goto("/vehicles/sf-05");
  const preview = page.getByText("Preview battery report");
  await expect(preview).toBeVisible();
  await page.evaluate(() =>
    window.scrollTo(0, document.documentElement.scrollHeight),
  );
  const ask = page.getByRole("button", { name: "Ask AI" });
  await expect
    .poll(async () => {
      const last = (await preview.boundingBox())!;
      const button = (await ask.boundingBox())!;
      return last.y + last.height < button.y;
    })
    .toBe(true);
});

test("table headings line up with their numbers", async ({ page }) => {
  await signIn(page, "manager");
  const table = page.locator(".dash-table-section table").first();
  await expect(table).toBeVisible();
  const align = (selector: string) =>
    table
      .locator(selector)
      .first()
      .evaluate((e) => getComputedStyle(e).textAlign);
  expect(await align("th.num")).toBe(await align("td.num"));
});
