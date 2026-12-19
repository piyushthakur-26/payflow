import { type Page, expect, test } from "@playwright/test";

// Process a sample from the live view and return its run id (read from the "Open invoice" link).
async function processSample(page: Page, sample: string): Promise<string> {
  await page.goto(`/process?sample=${sample}`);
  const result = page.getByTestId("result");
  await expect(result).toBeVisible({ timeout: 45_000 });
  const href = await result.getByRole("link", { name: /open invoice/i }).getAttribute("href");
  const runId = href?.split("/").pop();
  expect(runId).toBeTruthy();
  return runId!;
}

test("landing page explains the product and links to the samples", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /pay the right invoices/i })).toBeVisible();
  await expect(page.getByRole("link", { name: /bank-change fraud/i }).first()).toHaveAttribute(
    "href",
    "/process?sample=bank_change",
  );
});

test("a clean invoice is approved without a person", async ({ page }) => {
  await processSample(page, "clean");
  const result = page.getByTestId("result");
  await expect(result.getByText("Approve", { exact: true })).toBeVisible();
  // samples are re-checked like any invoice but never posted to the ledger, so they end as "Approved"
  await expect(result.getByText("Approved", { exact: true })).toBeVisible();
  await expect(result.getByText(/never posted to the ledger/i)).toBeVisible();
  // every agent step finished
  await expect(page.getByTestId("timeline").getByText("3-way match")).toBeVisible();
  await expect(page.getByTestId("timeline").getByText("Policy & fraud (A2A)")).toBeVisible();
});

test("a duplicate is rejected with the reason", async ({ page }) => {
  await processSample(page, "duplicate");
  const result = page.getByTestId("result");
  await expect(result.getByText("Reject", { exact: true })).toBeVisible();
  await expect(result.getByText(/duplicate/i).first()).toBeVisible();
});

test("bank-change fraud is held, then approved by a person after a re-check", async ({ page }) => {
  const runId = await processSample(page, "bank_change");
  const result = page.getByTestId("result");
  await expect(result.getByText("Hold", { exact: true })).toBeVisible();
  await expect(result.getByText("Bank details changed")).toBeVisible();

  await page.goto("/approvals");
  await page.getByTestId("sign-in").click();
  await page.getByTestId("demo-asha").click();
  await expect(page.getByRole("dialog")).toBeHidden();

  const card = page
    .getByTestId("inbox")
    .locator("> div")
    .filter({ has: page.locator(`a[href="/invoices/${runId}"]`) });
  await card.getByTestId("approve").click();
  await expect(card.getByRole("status")).toContainText(/approved after a fresh re-check/i);

  await page.goto(`/invoices/${runId}`);
  await expect(page.getByText("Approved", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Audit log" }).click();
  await expect(page.getByText(/Asha Rao|asha/).first()).toBeVisible();
});

test("invoice detail shows the 3-way match and the original document", async ({ page }) => {
  const runId = await processSample(page, "overbilling");
  await page.goto(`/invoices/${runId}`);
  await expect(page.getByText(/page 1 of 1/i)).toBeVisible();
  await page.getByRole("tab", { name: "3-way match" }).click();
  await expect(page.getByTestId("match-table")).toBeVisible();
  await page.getByRole("tab", { name: "Audit log" }).click();
  await expect(page.getByText(/every event, in order/i)).toBeVisible();
});

test("hidden instructions in a document are reported, and the invoice is held", async ({ page }) => {
  const runId = await processSample(page, "injection");
  await expect(page.getByTestId("result").getByText("Hold", { exact: true })).toBeVisible();
  await page.goto(`/invoices/${runId}`);
  await page.getByRole("tab", { name: "Policy & safety" }).click();
  await expect(page.getByText(/hidden text/i).first()).toBeVisible();
});

test("dashboard, invoices, evals and ask render real data", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page.getByText("Processed", { exact: true })).toBeVisible();
  await expect(page.getByText("Decisions per day")).toBeVisible();

  await page.goto("/invoices");
  await expect(page.getByTestId("invoice-table")).toBeVisible();
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page).toHaveURL(/decision=REJECT/);

  await page.goto("/evals");
  await expect(page.getByText("Unsafe approvals").first()).toBeVisible();

  await page.goto("/ask");
  await page.getByRole("textbox", { name: "Question" }).fill("What are the top reasons for holds?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByTestId("answer")).toBeVisible();
});

test("theme toggle switches between dark and light", async ({ page }) => {
  await page.goto("/about");
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.getByRole("button", { name: /switch to light theme/i }).click();
  await expect(page.locator("html")).toHaveClass(/light/);
});
