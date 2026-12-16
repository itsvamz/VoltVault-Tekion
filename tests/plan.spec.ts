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
  // Each tab opens with a picture, using the registry's own figures.
  await expect(page.getByTestId("visual-H")).toContainText("81 in 100");
  await page.getByRole("tab", { name: /trade-in/ }).click();
  await expect(page.getByTestId("visual-P")).toContainText("$70");
  await expect(
    page.getByText("7.4% median price error", { exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: /agent/ }).click();
  await expect(page.getByTestId("visual-agent").locator("li")).toHaveCount(8);
  await page.getByRole("tab", { name: /Remaining life/ }).click();
  await expect(page.getByTestId("visual-L")).toContainText("4 of 9 cars");
  await page.getByRole("tab", { name: /Battery health/ }).click();
  // Model H: held-out numbers with the rule 11 label and an interval.
  const h = page.getByTestId("held-out-H");
  await expect(h).toContainText(
    "549 held-out cars from Czechia, Slovakia and Poland",
  );
  await expect(h).toContainText("95% CI");
  await expect(page.getByText("Tested, not used", { exact: true })).toHaveCount(
    8,
  );
  // Turn 7: Model L is tested on labelled fleet cars; the in-use line and the Kalman
  // challenger both show those held-out numbers, and the knee track says why it did not run.
  await page.getByRole("tab", { name: /Remaining life/ }).click();
  await expect(page.getByTestId("held-out-L")).toContainText(
    "fleet vehicles in Germany with dynamometer capacity tests",
  );
  await expect(page.getByTestId("held-out-L-kalman")).toContainText("95% CI");
  // Small sample: coverage as counts with Wilson intervals, the sample next to them,
  // and the watch item instead of a model change.
  await expect(page.getByTestId("held-out-L")).toContainText(
    "4 of 9 hidden tests inside the 80% range (95% Wilson interval 18.9–73.3%)",
  );
  await expect(page.getByTestId("held-out-L-kalman")).toContainText(
    "7 of 9 hidden tests inside the 80% range (95% Wilson interval 45.3–93.7%)",
  );
  await expect(page.getByTestId("sample-L")).toHaveText(
    "9 cars, 2014 to 2016 European fleet",
  );
  await expect(page.getByTestId("life-sample")).toHaveText(
    "9 cars, 2014 to 2016 European fleet",
  );
  await expect(page.getByTestId("life-watch")).toContainText(
    "200 real diagnostic tests",
  );
  // Every tested model is listed, also the ones that lost (TECH_PLAN rule 12).
  await expect(page.getByTestId("held-out-L-v2")).toContainText(
    "7 of 9 hidden tests inside the 80% range",
  );
  await expect(page.getByTestId("held-out-L-knee")).toContainText(
    "licence is not cleared",
  );
  await expect(page.getByTestId("life-results-label")).toContainText(
    "Noise learned from 9 labelled vehicles",
  );
  await expect(
    page.getByRole("heading", { name: "Where remaining life stands" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Robustness rules (apply to H, L and P)",
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Tekion data platform" }),
  ).toBeVisible();
  await expect(page.locator(".tp-build li")).toHaveCount(14);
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
    "Monitoring ready: 0 of 200 real battery tests",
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
  // Turn 8: Model P's training-data progress and last run on the Tekion card.
  await expect(page.getByTestId("model-p-progress")).toContainText(
    /Model P: \d+ of 300 measured trade-ins/,
  );
  await expect(page.getByTestId("model-p-report")).toContainText("Last run");
  // Turn 9: locked US test progress; results keep the European label until it fills.
  await expect(page.getByTestId("us-validation")).toContainText(
    /US validation: \d+ of 200 tests\. Until it is full, results are quoted on the European development test/,
  );
  await expect(
    page.getByLabel(
      /Pack replacement cost per kWh \(BNEF pack price is a lower bound\)/,
    ),
  ).toBeVisible();
});

test("the appraisal desk says which pricing applied and why", async ({
  page,
}) => {
  await signIn(page, "manager");
  // Other journeys change some cars (for example "battery included"), so pick one that
  // is battery-priced right now.
  let id = "";
  for (let i = 1; i <= 38 && !id; i++) {
    const v = await (await page.request.get(`/api/vehicles/${i}`)).json();
    if (v.recommendation?.pricing?.price_model) id = String(i);
  }
  expect(id).not.toBe("");
  await page.goto(`/vehicles/${id}`);
  await page.getByText("Why this recommendation?").click();
  await expect(page.getByTestId("price-model")).toContainText(
    /Priced with the pricing rule: Model P: \d+ of 300 measured trade-ins/,
  );
  await page.goto("/technology");
  await page.getByRole("tab", { name: /trade-in/i }).click();
  await expect(page.getByTestId("held-out-P-hedonic")).toContainText(
    "of 300 measured trade-ins",
  );
  await page
    .getByRole("tab", { name: /health/i })
    .first()
    .click();
  await expect(page.getByTestId("tp-us-validation")).toContainText(
    /US validation: \d+ of 200 tests\./,
  );
  await expect(
    page.getByText(/LightGBM \(tested, not used\)/).first(),
  ).toBeVisible();
  // Turn 10: the scale profile and production checks, with the pen test still open.
  const scale = page.getByTestId("tp-scale");
  await expect(scale).toContainText(
    "identical to the Python worker on all 5 tables",
  );
  await expect(scale).toContainText("p95 88 ms");
  await expect(scale).toContainText("The external pen test is not done yet.");
});

test("technology page keeps the site bar for visitors and the sidebar for staff", async ({
  page,
}) => {
  await page.goto("/technology");
  const bar = page.getByRole("navigation", { name: "Site" });
  await expect(bar.getByRole("link", { name: "Technology" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(page.getByRole("contentinfo")).toContainText(
    "not affiliated with or endorsed by Tekion",
  );
  await bar.getByRole("link", { name: "Roles" }).click();
  await expect(page.locator("#roles")).toBeInViewport();
  await signIn(page, "manager");
  const side = page
    .getByRole("navigation", { name: "Main navigation" })
    .first();
  await side.getByRole("link", { name: "Technology" }).click();
  await expect(
    page.getByRole("heading", { name: "The technology behind VoltVault" }),
  ).toBeVisible();
  await expect(side.getByRole("link", { name: "Dashboard" })).toBeVisible();
});
