import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

// Turn 5: the AI appraisal pauses for a manager, then writes the Tekion outbox.
test("AI appraisal: start, approve, sent to the Tekion outbox", async ({
  page,
}) => {
  await signIn(page, "manager");
  await page.goto("/vehicles/sf-08");
  const panel = page.getByTestId("agent-panel");
  await panel.getByRole("button", { name: "Start AI appraisal" }).click();
  await expect(panel.getByTestId("agent-step-approve")).toContainText(
    "waiting for you",
  );
  await expect(panel.getByTestId("agent-step-send")).toContainText(
    "not reached",
  );
  const draft = panel.getByTestId("agent-draft");
  await expect(draft).toContainText("Drafted offer");
  await expect(draft).toContainText(
    "The price comes from the dealer pricing rule.",
  );
  await expect(panel).not.toContainText("not shipped");

  // Nothing has reached the outbox before approval.
  const before = await (
    await page.request.get("/api/integrations/tekion")
  ).json();
  expect(
    before.outbox.some((o: { vehicle: string }) => o.vehicle === "sf-08"),
  ).toBe(false);

  // The dashboard copilot lists the waiting draft.
  await page.goto("/");
  await expect(page.getByTestId("agent-drafts")).toContainText("EV-2508");

  await page.goto("/vehicles/sf-08");
  await panel.getByRole("button", { name: "Approve" }).click();
  await expect(panel.getByTestId("agent-sent")).toContainText(
    "Sent to Tekion outbox",
  );
  await expect(panel.getByTestId("agent-step-send")).toContainText("done");
  const after = await (
    await page.request.get("/api/integrations/tekion")
  ).json();
  expect(after.outbox_count).toBe(before.outbox_count + 1);
  expect(
    after.outbox.filter((o: { vehicle: string }) => o.vehicle === "sf-08"),
  ).toHaveLength(1);
});
