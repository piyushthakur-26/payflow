import { expect, test } from "@playwright/test";

// Regenerates the images in docs/screenshots. Skipped in normal runs: `SCREENSHOTS=1 npx playwright test screenshots`.
const OUT = "../docs/screenshots";
test.skip(!process.env.SCREENSHOTS, "set SCREENSHOTS=1 to refresh docs/screenshots");

test("screenshots", async ({ page }) => {
  test.setTimeout(240_000);
  // give the dashboard something to show, and keep each sample's invoice link
  const links: Record<string, string> = {};
  for (const sample of ["clean", "overbilling", "duplicate", "wrong_gst", "injection"]) {
    await page.goto(`/process?sample=${sample}`);
    const result = page.getByTestId("result");
    await expect(result).toBeVisible({ timeout: 45_000 });
    links[sample] = (await result.getByRole("link", { name: /open invoice/i }).getAttribute("href"))!;
  }

  await page.goto("/process?sample=bank_change");
  await expect(page.getByTestId("result")).toBeVisible({ timeout: 45_000 });
  await page.screenshot({ path: `${OUT}/process.png`, fullPage: true });
  const href = await page
    .getByTestId("result")
    .getByRole("link", { name: /open invoice/i })
    .getAttribute("href");

  await page.goto("/");
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/landing.png`, fullPage: true });

  await page.goto(href!);
  await expect(page.getByText(/page 1 of 1/i)).toBeVisible();
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/invoice-detail.png` });

  await page.goto(links.overbilling);
  await page.getByRole("tab", { name: "3-way match" }).click();
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/three-way-match.png` });

  await page.goto("/approvals");
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/approvals.png` });

  await page.goto("/dashboard");
  await expect(page.getByText("Decisions per day")).toBeVisible();
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/dashboard.png`, fullPage: true });

  await page.goto("/evals");
  await page.waitForTimeout(1000);
  await page.screenshot({ path: `${OUT}/evals.png`, fullPage: true });

  await page.getByRole("button", { name: /switch to light theme/i }).click();
  await page.goto("/dashboard");
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/dashboard-light.png`, fullPage: true });
});
